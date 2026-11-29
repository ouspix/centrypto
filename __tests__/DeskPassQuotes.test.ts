// @vitest-environment node
import { beforeEach, expect, it, vi } from "vitest";
import type { DeskL2 } from "@/lib/desk/execution-types";

const venue = vi.hoisted(() => ({ batch: vi.fn(), book: vi.fn() }));
vi.mock("@/lib/hyperliquid-info", async orig => ({
    ...(await orig<typeof import("@/lib/hyperliquid-info")>()), getL2Book: venue.book,
}));
vi.mock("@/lib/desk/market", async orig => ({
    ...(await orig<typeof import("@/lib/desk/market")>()), freshPerpBooks: venue.batch,
    instrument: async (_net: boolean, id: string) => ({ id, coin: id.split(":")[2] }),
}));
import { passQuotes } from "@/lib/desk/pass-tracking";

const ids = ["A", "B", "C", "D", "E"].map(coin => "mainnet:perp:" + coin);
const spot = "mainnet:spot:232";
const depth = (bid: number, at = Date.now()): DeskL2 => ({ time: at,
    levels: [[{ px: String(bid), sz: "1" }], [{ px: String(bid + 1), sz: "1" }]] });

beforeEach(() => { venue.batch.mockReset(); venue.book.mockReset(); });

it("preserves instrument identity and falls back for a stale snapshot and a missing member of a mixed slate", async () => {
    venue.batch.mockResolvedValue(new Map([[ids[2], depth(30)], [ids[0], depth(10)], [ids[4], depth(50)],
        [ids[1], depth(999, Date.now() - 10000)]]));
    const time = Date.now();
    venue.book.mockImplementation(async (coin: string) => coin === "232" ? { time, levels: [[], []] } : depth(coin === "B" ? 20 : 40));
    const result = await passQuotes(false, [...ids, spot, ids[0]], []);
    expect(venue.batch.mock.calls[0][1]).toEqual(ids);
    expect(venue.book.mock.calls.map(([coin]) => coin).sort()).toEqual(["232", "B", "D"]);
    expect(ids.map(id => result.quotes.get(id)?.ask)).toEqual([11, 21, 31, 41, 51]);
    expect(result.quotes.has(spot)).toBe(false);
    expect(result.gaps.get(spot)).toEqual({reason: "empty_book", bookTime: time});
});

it("uses individual reads after a streaming failure and records empty, stale, one-sided and absent books distinctly", async () => {
    const time = Date.now();
    venue.batch.mockRejectedValue(new Error("offline"));
    const books = new Map<string, unknown>([["A", {time, levels:[[], []]}], ["B", depth(2, time - 11000)],
        ["C", {time, levels:[[], [{px:"3",sz:"1"}]]}], ["D", null], ["E", depth(5)]]);
    venue.book.mockImplementation(async (coin: string) => books.get(coin));
    const result = await passQuotes(false, ids, []);
    expect(ids.map(id => result.gaps.get(id)?.reason)).toEqual(["empty_book", "stale_book", "one_sided_book", "book_unavailable", undefined]);
    expect(result.quotes.get(ids[4])?.bid).toBe(5);
});

it("aborts the outer read even while the venue is unresponsive", async () => {
    const controller = new AbortController();
    venue.batch.mockImplementation(() => new Promise(() => {}));
    const reading = passQuotes(false, ids, [], controller.signal);
    controller.abort(new Error("shift cancelled"));
    await expect(reading).rejects.toThrow("shift cancelled");
    expect(venue.book).not.toHaveBeenCalled();
});
