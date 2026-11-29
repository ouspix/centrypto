// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { readMarketBars } from "@/lib/desk/market-snapshots";
import { hour, intervals } from "@/lib/desk/market-features";

const { mainTransaction, testTransaction } = vi.hoisted(() => ({
    mainTransaction: vi.fn(),
    testTransaction: vi.fn(),
}));
vi.mock("@/lib/market-db", () => ({
    marketDbMain: { $transaction: mainTransaction },
    marketDbTest: { $transaction: testTransaction },
}));

const step = intervals["15m"];
const end = Date.UTC(2026, 10, 17, 22);
afterEach(() => { vi.resetAllMocks(); });

it.each([
    { count: 12, duration: 7 * 24 * hour, testnet: false },
    { count: 179, duration: 2 * hour, testnet: true },
])("covers each closed bucket exactly once for $count symbols", async ({ count, duration, testnet }) => {
    const symbols = Array.from({ length: count }, (_, i) => String(i));
    const start = end - duration;
    const observed: number[] = [];
    const transaction = testnet ? testTransaction : mainTransaction;
    transaction.mockImplementation(run => run({
        $executeRaw: vi.fn(),
        $queryRaw: (_sql: TemplateStringsArray, requested: string[], from: Date, until: Date) => {
            expect(requested).toEqual(symbols);
            expect(+from % step).toBe(0);
            expect(+until % step).toBe(0);
            // Model a dense page returned by the collector for a single symbol.
            const page = [];
            for (let at = +from; at < +until; at += step) {
                observed.push(at);
                page.push({ symbol: symbols[0], at, open: 1, high: 2, low: 1, close: 2, volume: 5 });
            }
            return page;
        },
    }));
    const bars = await readMarketBars(testnet, symbols, start, end, new AbortController().signal);
    const expected = Array.from({ length: duration / step }, (_, i) => start + i * step);
    expect(observed).toEqual(expected);
    expect(bars.map(bar => bar.at)).toEqual(expected);
    expect(transaction.mock.calls.length).toBeGreaterThan(1);
    expect(testnet ? mainTransaction : testTransaction).not.toHaveBeenCalled();
});

it("stops reading history between pages when the worker shuts down", async () => {
    const stop = new AbortController();
    mainTransaction.mockImplementationOnce(async () => {
        stop.abort(new Error("Worker closing"));
        return [];
    });
    await expect(readMarketBars(false, ["BTC"], end - 7 * 24 * hour, end, stop.signal)).rejects.toThrow("Worker closing");
    expect(mainTransaction).toHaveBeenCalledTimes(1);
});
