import { on } from "node:events";
import WebSocket from "ws";
import { TREE_NEWS_URL } from "@/lib/news/source-catalog";
import { isPublicNewsHost, normalizeNewsText } from "@/lib/news/validation";
import type { NewsCapture } from "@/types/news";

const endpoint = "wss://news.treeofalpha.com/ws";

function originalLink(value: unknown) {
    if (typeof value !== "string" || value.length > 2048) return null;
    try {
        const link = new URL(value);
        return link.protocol === "https:" && !link.username && !link.password && !link.port && isPublicNewsHost(link.hostname) ? link : null;
    } catch { return null; }
}

export function parseTreeNewsFrame(frame: string, sourceId: string, collectedAt = new Date()): NewsCapture | null {
    let item: Record<string, unknown>;
    try { item = JSON.parse(frame); } catch { return null; }
    if (typeof item?._id !== "string" || !/^[\w-]{1,128}$/.test(item._id) || typeof item.time !== "number") return null;
    if (!Number.isSafeInteger(item.time) || item.time < collectedAt.getTime() - 24 * 3600_000 || item.time > collectedAt.getTime() + 60_000) return null;

    const title = typeof item.title === "string" ? normalizeNewsText(item.title) : "";
    const body = typeof item.body === "string" ? normalizeNewsText(item.body) : "";
    const original = originalLink(item.link);
    const socialPost = original && ["x.com", "twitter.com", "www.twitter.com"].includes(original.hostname);
    const text = socialPost && body ? body : [...new Set([title, body].filter(Boolean))].join("\n");
    if (text.length < 10 || text.length > 100_000) return null;

    return {
        sourceId,
        externalId: item._id,
        canonicalUrl: original?.toString() ?? TREE_NEWS_URL,
        author: socialPost && title ? title : typeof item.source === "string" ? item.source : null,
        text,
        publishedAt: new Date(item.time).toISOString(),
        collectedAt: collectedAt.toISOString(),
        completeness: original ? "complete" : "partial",
        mediaLinks: [],
    };
}

export async function readTreeNews(
    apiKey: string,
    sourceId: string,
    signal: AbortSignal,
    onCapture: (capture: NewsCapture) => Promise<boolean>,
) {
    signal.throwIfAborted();
    const socket = new WebSocket(endpoint, { handshakeTimeout: 10_000, maxPayload: 128 * 1024, perMessageDeflate: false });
    const messages = on(socket, "message", { signal, close: ["close"], highWaterMark: 100, lowWaterMark: 20 });
    let pong = true;
    let lastHeadline = Date.now();
    socket.on("error", () => {}); // The iterator propagates errors while attached.
    socket.once("open", () => socket.send(`login ${apiKey}`));
    socket.on("pong", () => { pong = true; });
    const heartbeat = setInterval(() => {
        if (socket.readyState !== WebSocket.OPEN) return;
        if (!pong || Date.now() - lastHeadline >= 15 * 60_000) {
            socket.terminate();
            return;
        }
        pong = false;
        socket.ping();
    }, 30_000);

    try {
        for await (const [frame, binary] of messages) {
            if (binary) continue;
            const capture = parseTreeNewsFrame(frame.toString(), sourceId);
            if (!capture) continue;
            lastHeadline = Date.now();
            if (!await onCapture(capture)) return;
        }
    } catch (error) {
        if (!signal.aborted) throw error;
    } finally {
        clearInterval(heartbeat);
        socket.terminate();
    }
}
