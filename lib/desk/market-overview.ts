import type { bandLiquidity } from "./liquidity";
import type { reconcilePriceEvidence } from "./price-evidence";

type Quote = {
    time: number;
    bid: number;
    ask: number;
    spreadBps: number;
    priceEvidenceId: string;
    observation: { expiresAt: string };
    liquidity: ReturnType<typeof bandLiquidity>;
};

export function compactMarketObservation(instrumentId: string, quote: Quote, history: ReturnType<typeof reconcilePriceEvidence> | null) {
    const { bids, asks, minDepthUsd, maxSlippageBps } = quote.liquidity;
    return {
        instrumentId, priceEvidenceId: quote.priceEvidenceId,
        quoteAt: new Date(quote.time).toISOString(), validUntil: quote.observation.expiresAt,
        bid: quote.bid, ask: quote.ask, spreadBps: quote.spreadBps,
        entryDepth: {
            minDepthUsd, maxSlippageBps,
            sell: { usd: bids.observedDepthUsd, status: bids.status, coverage: bids.coverage },
            buy: { usd: asks.observedDepthUsd, status: asks.status, coverage: asks.coverage },
        },
        ...(history && {
            candleSnapshotAt: history.candleSnapshotAt, recentCloses: history.recentCompletedRelations,
            lastCompleted: history.lastCompleted, forming: history.forming,
        }),
    };
}

type Observation = ReturnType<typeof compactMarketObservation>;
type Missing = { instrumentId: string; unavailable: string };

type Delivered = Omit<Observation, "bid" | "ask" | "spreadBps" | "entryDepth"> & {
    bid: number | null; ask: number | null; spreadBps: number | null; entryDepth: Observation["entryDepth"] | null };
export function atBatchDelivery(row: Delivered | Missing, at: number) {
    if ("unavailable" in row) return { ...row, quoteStatus: "unavailable" };
    if (Date.parse(row.validUntil) > at && Date.parse(row.quoteAt) <= at + 1000 &&
        at - Date.parse(row.quoteAt) < 5000 && row.ask !== null && row.bid !== null && row.bid > 0 && row.ask >= row.bid)
        return { ...row, quoteStatus: "current_at_delivery" };
    return { ...row, quoteStatus: "expired_or_invalid", bid: null, ask: null, spreadBps: null,
        entryDepth: null, recentCloses: row.recentCloses?.map(c => ({ ...c, liveSide: null, bidVsCloseBps: null })) };
}

export function deliverOverview(result: unknown, now = Date.now()) {
    const batch = result as { observations: Array<Delivered | Missing> };
    return { ...batch, deliveredAt: new Date(now).toISOString(), observations: batch.observations.map(r => atBatchDelivery(r, now)) };
}

/** The deadline covers queued reads too. Late completions cannot mutate delivered data. */
export async function readMarketOverview(ids: string[], signal: AbortSignal, read: (id: string) => Promise<Observation>, budgetMs = 15000) {
    signal.throwIfAborted();
    const rows: Array<Observation | Missing> = ids.map(instrumentId => ({ instrumentId, unavailable: "Batch deadline reached" }));
    let next = 0, ended = false;
    const worker = async () => {
        while (!ended && next < ids.length) {
            const index = next++, instrumentId = ids[index];
            try {
                const result = await read(instrumentId);
                if (result.instrumentId !== instrumentId) throw new Error("Instrument mismatch");
                if (!ended) rows[index] = result;
            } catch (error) {
                if (!ended) rows[index] = { instrumentId, unavailable: error instanceof Error ? error.message.slice(0, 180) : "Observation unavailable" };
            }
        }
    };
    let finish!: () => void;
    const deadline = new Promise<void>(resolve => { finish = resolve; });
    const timer = setTimeout(finish, budgetMs);
    signal.addEventListener("abort", finish, { once: true });
    try {
        await Promise.race([deadline, Promise.all(Array.from({ length: Math.min(ids.length, 3) }, worker))]);
        signal.throwIfAborted();
        const at = Date.now();
        return { deliveredAt: new Date(at).toISOString(), observations: rows.map(r => atBatchDelivery(r, at)) };
    } finally {
        ended = true;
        clearTimeout(timer);
        signal.removeEventListener("abort", finish);
    }
}
