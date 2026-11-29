import type { DeskBook, DeskWatch, Prisma, PrismaClient } from "@prisma/client";
import type { CandidateComparison } from "./candidate-comparison";
import { BookQuoteError, freshPerpBooks, instrument, publicQuote, type BookIssue } from "./market";
import type { PriceFacts } from "./portfolio-choice";
import type { DeskL2 } from "./execution-types";
import { freshBookTime } from "./execution-risk";
import { fingerprint } from "./watch-state";

type Candidate = CandidateComparison["candidates"][number];
export const observationKey = (shiftId: string, instrumentId: string) => `pass-observation:${shiftId}:${instrumentId}`;
const retryWindowMs = 60_000;
function validBook(q: PriceFacts, at: number) {
    return freshBookTime(q.time, at) && Number.isFinite(q.ask) && q.ask >= q.bid && q.bid > 0;
}

export type QuoteGap = { reason: BookIssue | "read_budget_elapsed" | "missing_entry_side"; bookTime: number | null };

/** Price the slate within one decision budget. Large perpetual batches share one
 * WebSocket connection. Individual reads cover spot and missing snapshots. */
export async function passQuotes(net: boolean, ids: string[], available: Iterable<PriceFacts>, signal?: AbortSignal) {
    signal?.throwIfAborted();
    const wanted = new Set(ids);
    const quotes = new Map<string, PriceFacts>();
    const gaps = new Map<string, QuoteGap>();
    for (const q of available) {
        if (wanted.has(q.instrumentId) && validBook(q, Date.now()) && (quotes.get(q.instrumentId)?.time ?? 0) < q.time)
            quotes.set(q.instrumentId, q);
    }
    const missing = [...wanted].filter(id => !quotes.has(id));
    if (!missing.length) return { quotes, gaps };
    // While fetching the rest of the slate, refresh cached prices near expiry.
    const refresh = [...wanted].filter(id => (quotes.get(id)?.time ?? 0) < Date.now() - 1500);
    const perps = refresh.filter(id => id.includes(":perp:"));
    const stop = AbortSignal.any([AbortSignal.timeout(4500), ...(signal ? [signal] : [])]);

    async function readOne(id: string) {
        try {
            const market = await instrument(net, id);
            if (stop.aborted) return;
            const q = await publicQuote(market, net);
            if (stop.aborted) return;
            const price = { instrumentId: id, bid: q.bid, ask: q.ask, time: q.time };
            if (validBook(price, Date.now())) quotes.set(id, price);
            else gaps.set(id, { reason: freshBookTime(q.time) ? "invalid_book" : "stale_book", bookTime: q.time });
        } catch (e) {
            if (!stop.aborted) gaps.set(id, e instanceof BookQuoteError
                ? { reason: e.reason, bookTime: e.bookTime } : { reason: "book_unavailable", bookTime: null });
        }
    }
    async function readIndividual(group: string[]) {
        let index = 0;
        async function worker() {
            while (index < group.length && !stop.aborted) await readOne(group[index++]);
        }
        await Promise.all(Array.from({ length: Math.min(group.length, 4) }, worker));
    }
    async function readPerps() {
        const snapshots = await freshPerpBooks(net, perps, stop, 2200).catch(() => new Map<string, DeskL2>());
        if (stop.aborted) return;
        const remaining: string[] = [];
        for (const id of perps) {
            const book = snapshots.get(id);
            const price = { instrumentId: id, time: book?.time ?? NaN, bid: Number(book?.levels?.[0]?.[0]?.px), ask: Number(book?.levels?.[1]?.[0]?.px) };
            if (validBook(price, Date.now())) quotes.set(id, price);
            else remaining.push(id);
        }
        await readIndividual(remaining);
    }
    let done!: () => void;
    const stopped = new Promise<void>(resolve => { done = resolve; });
    stop.addEventListener("abort", done, { once: true });
    try {
        const reads = perps.length > 4
            ? Promise.all([readPerps(), readIndividual(refresh.filter(id => !id.includes(":perp:")))])
            : readIndividual(refresh);
        await Promise.race([reads, stopped]);
        signal?.throwIfAborted();
        for (const id of refresh) {
            if (!quotes.has(id) && !gaps.has(id)) gaps.set(id, { reason: "read_budget_elapsed", bookTime: null });
        }
        return { quotes, gaps };
    } finally { stop.removeEventListener("abort", done); }
}

export type PassReference = { price: number; time: number; source: string };
export function decisionReference(candidate: Candidate, quotes: Map<string, PriceFacts>, at: Date): PassReference | null {
    const q = quotes.get(candidate.instrumentId);
    if (!q || !candidate.entrySide || !validBook(q, +at)) return null;
    return { price: candidate.entrySide === "buy" ? q.ask : q.bid, time: q.time, source: "book at pass decision" };
}

export async function saveObservation(tx: Prisma.TransactionClient, bookId: string, shiftId: string, mode: string,
    c: Candidate, at: Date, deadline: Date, reference: PassReference | null, version?: number, gap?: QuoteGap) {
    const key = observationKey(shiftId, c.instrumentId);
    const comparisonKey = "candidate-comparison:" + shiftId + ":lead";
    const subject = { id: fingerprint([comparisonKey, c.instrumentId, c.entrySide]), thesis: c.mechanism,
        sourceShiftId: shiftId, comparisonKey };
    const outcome = { decisionAt: at.toISOString(), referenceAt: reference ? new Date(reference.time).toISOString() : null,
        referenceSource: reference?.source ?? null, monitoringDisabled: true,
        ...(!reference && { entryQuoteGap: gap, retryUntil: new Date(+at + retryWindowMs).toISOString() }),
        entryLagMs: reference ? reference.time - +at : null,
        coverage: reference ? (reference.time - +at > 1000 ? "delayed_entry_observed" : "entry_observed") : "missing_entry_quote",
        ledger: { owner: "lead", version, proposalKeys: [], subjects: [subject] } };
    return tx.deskWatch.upsert({ where: { bookId_key: { bookId, key } }, update: {}, create: {
        bookId, key, mode, kind: "pass", instrumentId: c.instrumentId, side: c.entrySide, thesis: c.mechanism,
        deadline, referencePrice: reference?.price ?? null, outcomeJson: JSON.stringify(outcome),
    } });
}

/** Amend price fields only. Keep the sampling decision, its evidence and horizon fixed. */
export async function linkSampleReference(tx: Prisma.TransactionClient, bookId: string, shiftId: string, watch: DeskWatch) {
    if (!watch.referencePrice || !watch.side || !watch.instrumentId) return;
    const key = "pass-case:" + shiftId + ":" + watch.instrumentId;
    const row = await tx.deskRecord.findUnique({ where: { bookId_key: { bookId, key } } });
    if (!row) return;
    const seed = JSON.parse(row.dataJson), evidence = JSON.parse(watch.outcomeJson ?? "{}");
    const time = Date.parse(evidence.referenceAt);
    if (seed.reference != null || (seed.side && seed.side !== watch.side) || !Number.isFinite(time) || time >= Date.parse(seed.deadline)) return;
    const lag = time - Date.parse(seed.at);
    const patch = { side: watch.side, reference: watch.referencePrice, quoteAt: time, entryLagMs: lag,
        referenceSource: lag > 1000 && evidence.referenceSource === "book at pass decision" ? "subsequent same-shift pass-watch quote" : evidence.referenceSource,
        watchId: watch.id };
    const updated = await tx.deskRecord.updateMany({ where: { id: row.id, dataJson: row.dataJson }, data: { dataJson: JSON.stringify({ ...seed, ...patch }) } });
    if (updated.count) await tx.deskRecord.updateMany({ where: { bookId, key: "case-due:" + seed.deadline + ":" + key, kind: "case_pending" },
        data: { dataJson: JSON.stringify({ key, ...seed, ...patch }) } });
}

export async function retryPassReferences(db: PrismaClient, book: DeskBook, now: Date) {
    const pending = await db.deskWatch.findMany({ where: { bookId: book.id, key: { startsWith: "pass-observation:" },
        status: "open", referencePrice: null, createdAt: { gte: new Date(+now - retryWindowMs) }, deadline: { gt: now } } });
    const recent = pending.filter(w => w.instrumentId && w.side && +now - Date.parse(JSON.parse(w.outcomeJson!).decisionAt) <= retryWindowMs);
    if (!recent.length) return;
    const { quotes, gaps } = await passQuotes(book.isTestnet, recent.map(w => w.instrumentId!), []);
    for (const w of recent) {
        const q = quotes.get(w.instrumentId!), evidence = JSON.parse(w.outcomeJson!);
        const decisionAt = Date.parse(evidence.decisionAt);
        if (!q || !validBook(q, Date.now()) || q.time < decisionAt || q.time > decisionAt + retryWindowMs || q.time >= +w.deadline) {
            const gap = gaps.get(w.instrumentId!);
            if (gap && JSON.stringify(evidence.entryQuoteGap) !== JSON.stringify(gap)) {
                await db.deskWatch.updateMany({ where: { id: w.id, status: "open", referencePrice: null, outcomeJson: w.outcomeJson },
                    data: { outcomeJson: JSON.stringify({ ...evidence, entryQuoteGap: gap }) } });
            }
            continue;
        }
        await db.$transaction(async tx => {
            const update = { referencePrice: w.side === "buy" ? q.ask : q.bid, outcomeJson: JSON.stringify({ ...evidence,
                entryQuoteGap: undefined, retryUntil: undefined, referenceAt: new Date(q.time).toISOString(), entryLagMs: q.time - decisionAt, referenceSource: "first observed executable book after decision", coverage: "delayed_entry_observed" }) };
            const saved = await tx.deskWatch.updateMany({ where: { id: w.id, referencePrice: null, outcomeJson: w.outcomeJson, status: "open" }, data: update });
            if (saved.count) await linkSampleReference(tx, book.id, evidence.ledger.subjects[0].sourceShiftId, { ...w, ...update });
        });
    }
}
