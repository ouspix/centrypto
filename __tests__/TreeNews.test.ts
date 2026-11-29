// @vitest-environment node
import { once } from "node:events";
import { describe, expect, it, vi } from "vitest";
import { WebSocketServer } from "ws";
import { parseTreeNewsFrame, readTreeNews } from "../collector/tree-news";
import { TREE_NEWS_URL } from "../lib/news/source-catalog";
import { validateCapture, validateSource } from "../lib/news/validation";

const collectedAt = new Date("2026-11-19T20:00:00Z");
const frame = {
    _id: "1990000000000000000",
    title: "DB News (@tier10k)",
    body: "A headline that also appears in the X collector",
    link: "https://x.com/tier10k/status/1990000000000000000",
    time: collectedAt.getTime() - 5_000,
};
const source = { id: "tree", adapter: "tree-news" as const, url: TREE_NEWS_URL };
const connection = vi.hoisted(() => ({ address: "" }));

vi.mock("ws", async importOriginal => {
    const actual = await importOriginal<typeof import("ws")>();
    return {
        ...actual,
        default: class extends actual.default {
            constructor(_address: string, options: import("ws").ClientOptions) {
                super(connection.address, options);
            }
        },
    };
});

describe("Tree News evidence", () => {
    it("retains the original link, publication time, and post body for deduplication", () => {
        const capture = parseTreeNewsFrame(JSON.stringify(frame), source.id, collectedAt);
        expect(validateCapture(capture, source, collectedAt)).toMatchObject({
            canonicalUrl: frame.link,
            externalId: frame._id,
            author: frame.title,
            text: frame.body,
            publishedAt: "2026-11-19T19:59:55.000Z",
            collectedAt: collectedAt.toISOString(),
        });
        expect(() => validateCapture(capture, { ...source, adapter: "article" }, collectedAt)).toThrow("Evidence URL");
    });

    it("uses the provider homepage for headlines without a safe permalink", () => {
        const capture = parseTreeNewsFrame(JSON.stringify({ ...frame, link: "https://localhost.local/" }), source.id, collectedAt);
        expect(capture).toMatchObject({ canonicalUrl: TREE_NEWS_URL, completeness: "partial" });
    });

    it("ignores control frames and items with missing, old, or future timestamps", () => {
        for (const item of ["pong", {}, { ...frame, time: undefined }, { ...frame, time: 1 }, { ...frame, time: collectedAt.getTime() + 61_000 }]) {
            expect(parseTreeNewsFrame(JSON.stringify(item), source.id, collectedAt)).toBeNull();
        }
    });

    it("binds the stream to its fixed provider and stores it as private evidence", () => {
        const input = { ...source, name: "Tree News", priority: 1 };
        expect(validateSource(input)).toMatchObject({ isPrivate: true, priority: 1, intervalSeconds: 300 });
        expect(() => validateSource({ ...input, url: "https://example.com/" })).toThrow("official source URL");
    });

    it("authenticates and consumes a headline when the provider closes after sending it", async () => {
        const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
        await once(server, "listening");
        const address = server.address();
        if (typeof address === "string" || address === null) throw new Error("Test WebSocket has no TCP address");
        connection.address = `ws://127.0.0.1:${address.port}`;
        const onCapture = vi.fn().mockResolvedValue(true);
        const signal = AbortSignal.timeout(3_000);
        try {
            const authenticated = new Promise<string>(resolve => {
                server.once("connection", socket => {
                    socket.once("message", data => {
                        resolve(data.toString());
                        socket.send("pong");
                        socket.send(JSON.stringify({ ...frame, time: Date.now() }));
                        socket.close();
                    });
                });
            });
            await readTreeNews("fixture-key", source.id, signal, onCapture);
            expect(await authenticated).toBe("login fixture-key");
            expect(onCapture).toHaveBeenCalledOnce();
            expect(onCapture.mock.calls[0][0]).toMatchObject({ canonicalUrl: frame.link, externalId: frame._id });
        } finally {
            for (const client of server.clients) client.terminate();
            await new Promise<void>(resolve => server.close(() => resolve()));
        }
    });
});
