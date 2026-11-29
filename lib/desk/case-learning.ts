import { createHash } from "node:crypto";
import type { Prisma, PrismaClient, DeskBook } from "@prisma/client";
import type { CandidateComparison } from "./candidate-comparison";
import { summarizeAllocations } from "./allocation-context";
import { record } from "./books";
import { decisionReference, retryPassReferences, saveObservation, type QuoteGap } from "./pass-tracking";
import type { PriceFacts } from "./portfolio-choice";
import { positionKey } from "./position-thesis";
import { instrument, publicQuote } from "./market";

const hash = (s: string) => createHash("sha256").update(s).digest("hex");
export const passSample = (shift: string, instrumentId: string) => parseInt(hash(shift + "/" + instrumentId).slice(0, 8), 16) % 4 === 0;

/** Commit one outcome-only watch per lead pass in the comparison transaction.
 * Samples share its executable side, entry observation and fixed deadline. */
export async function registerPassCases(tx: Prisma.TransactionClient, bookId: string, shiftId: string, comparison: CandidateComparison,
    decisionId: number, prices: Map<string, PriceFacts>, at: Date, mode = "live", version?: number, gaps?: Map<string, QuoteGap>) {
    const watches = [];
    for (const c of comparison.candidates.filter(c => c.disposition === "pass")) {
        const hours = c.evaluationHours ?? 2;
        const deadline = new Date(+at + hours * 3600000);
        const reference = decisionReference(c, prices, at);
        const gap: QuoteGap | undefined = !c.entrySide ? { reason: "missing_entry_side", bookTime: null }
            : gaps?.get(c.instrumentId) ?? (prices.has(c.instrumentId) ? { reason: "stale_book", bookTime: prices.get(c.instrumentId)!.time } : undefined);
        const watch = await saveObservation(tx, bookId, shiftId, mode, c, at, deadline, reference, version, gap);
        const evidence = JSON.parse(watch.outcomeJson!);
        watches.push({ instrumentId: c.instrumentId, watchId: watch.id, deadline: watch.deadline.toISOString(),
            side: watch.side, reference: watch.referencePrice, referenceAt: evidence.referenceAt, coverage: evidence.coverage,
            ...(!watch.referencePrice && { entryQuoteGap: evidence.entryQuoteGap, retryUntil: evidence.retryUntil }) });
        if (mode !== "live" || !passSample(shiftId, c.instrumentId)) continue;
        const key = "pass-case:" + shiftId + ":" + c.instrumentId;
        const seed = { instrumentId: c.instrumentId, mode, sourceShiftId: shiftId, decisionId, kind: "pass",
            thesis: c.mechanism, objection: c.objection, basis: c.unsizedPassReason ?? comparison.relativeReason, evidenceIds: c.evidenceIds,
            at: at.toISOString(), evaluationHours: hours, deadline: deadline.toISOString(), side: watch.side,
            quoteAt: evidence.referenceAt ? Date.parse(evidence.referenceAt) : null, reference: watch.referencePrice,
            referenceSource: evidence.referenceSource, watchId: watch.id, selection: "sha256(shift/instrument) mod 4 = 0" };
        await record(tx, bookId, shiftId, key, "case_seed", "host", seed);
        await record(tx, bookId, shiftId, "case-due:" + seed.deadline + ":" + key, "case_pending", "host", { key, ...seed });
    }
    return watches;
}

export function evaluateCashBenchmark(b: { quantity:number; exitVwap:number; feeRate:number; deadline:string; quoteAt:string }, committed: Date, closedAt: string,
    flows: Array<{occurredAt:Date; kind:string; quantity:number; price:number; feeUsd:number; pnlUsd:number}>) {
    const end = Date.parse(closedAt);
    const later = flows.filter(f=>+f.occurredAt > +committed && +f.occurredAt <= end);
    if (end > Date.parse(b.deadline) || +committed - Date.parse(b.quoteAt) >= 5000 || +committed >= end ||
        later.some(f=>b.quantity*f.quantity>0) || Math.abs(b.quantity + later.reduce((n,f)=>n+f.quantity,0)) > 1e-9)
        return { status:"incomparable", actualMinusExitNowUsd:null };
    const actual = later.reduce((n,f)=>n + (f.kind==="funding" ? f.pnlUsd : -f.quantity*f.price-f.feeUsd),0);
    const modeled = b.quantity*b.exitVwap - Math.abs(b.quantity)*b.exitVwap*b.feeRate;
    return { status:"priced_counterfactual", actualMinusExitNowUsd: actual-modeled, quoteAt:b.quoteAt, deadline:b.deadline,
        limitation:"Walked displayed depth and observed fee schedule. A hypothetical immediate fill is not guaranteed." };
}

async function recordCaseOutcome(tx: Prisma.TransactionClient, bookId: string, key: string, instrumentId: string, outcome: Record<string, unknown>) {
    const value = { caseKey: key, instrumentId, outcome };
    const revision = await record(tx, bookId, null, "outcome:" + key + ":" + hash(JSON.stringify(outcome)), "case_outcome", "host", value);
    const pointer = { bookId, key: "outcome:" + key };
    const dataJson = JSON.stringify({ ...value, sourceId: revision.id });
    await tx.deskRecord.upsert({ where: { bookId_key: pointer }, create: { ...pointer, dataJson, kind: "case_outcome_latest", role: "host" }, update: { dataJson } });
}

async function measurePasses(db: PrismaClient, book: DeskBook, now: Date) {
    const pending = await db.deskRecord.findMany({ where: { bookId: book.id, kind: "case_pending",
        key: { lt: "case-due:" + now.toISOString() + ":~" } }, orderBy: { key: "asc" }, take: 8 });
    for (const row of pending) {
        const seed = JSON.parse(row.dataJson);
        let price = null, quoteAt = null;
        const watch = seed.watchId ? await db.deskWatch.findUnique({ where: { id: seed.watchId } }) : null;
        if (watch && +watch.deadline === Date.parse(seed.deadline) && watch.side === seed.side) {
            if (watch.status === "open" && (seed.reference || +now - +watch.deadline <= 60000)) continue;
            const evidence = JSON.parse(watch.outcomeJson ?? "{}");
            if (Number.isFinite(evidence.exitPrice) && evidence.exitPrice > 0 && evidence.observedAt >= +watch.deadline &&
                evidence.observedAt <= +watch.deadline + 60000) {
                price = evidence.exitPrice;
                quoteAt = evidence.observedAt;
            }
        } else if (seed.reference && seed.side && +now - Date.parse(seed.deadline) <= 60000) {
            const q = await instrument(book.isTestnet, seed.instrumentId).then(i => publicQuote(i, book.isTestnet)).catch(() => null);
            if (q && q.time >= Date.parse(seed.deadline) && q.time <= Date.parse(seed.deadline) + 60000 && q.ask >= q.bid && q.bid > 0) {
                price = seed.side === "buy" ? q.bid : q.ask;
                quoteAt = q.time;
            }
        }
        await db.$transaction(async tx => {
            await recordCaseOutcome(tx, book.id, seed.key, seed.instrumentId, { scope: "executable_sides_before_fees_funding_and_impact", quoteAt, price, reference: seed.reference, horizon: seed.deadline,
                    grossBps: price && seed.reference ? (price / seed.reference - 1) * (seed.side === "buy" ? 10000 : -10000) : null,
                    coverage: price && seed.reference && seed.side ? "observed" : "missing_reference_side_or_horizon_quote" });
            await record(tx, book.id, null, "review-due:" + seed.key, "case_review_due", "host", { caseKey: seed.key });
            await tx.deskRecord.updateMany({ where: { id: row.id, kind: "case_pending" }, data: { kind: "case_measured" } });
        });
    }
}

/** Rebuild changed instruments from the immutable fill ledger, independently of
 * protection. This also recovers fills that arrive after their economic timestamp. */
export async function syncLearningCases(db: PrismaClient, book: DeskBook, now = new Date()) {
    await retryPassReferences(db, book, now);
    await measurePasses(db, book, now);
    const totals = await db.deskCashFlow.groupBy({ by: ["instrumentId"], where: { bookId: book.id }, _count: true });
    const progress = await db.deskRecord.findMany({ where: { bookId: book.id, kind: "case_cursor" } });
    const counts = new Map(progress.map(r => [r.key, Number(r.dataJson)]));
    const changed = totals.filter(g => counts.get("case-cursor:" + g.instrumentId) !== g._count).slice(0, 6);
    for (const group of changed) {
        const scope = { bookId: book.id, instrumentId: group.instrumentId };
        const [flows, intents] = await Promise.all([db.deskCashFlow.findMany({ where: scope, orderBy: [{ occurredAt: "asc" }, { id: "asc" }] }),
            db.deskIntent.findMany({ where: scope })]);
        const result = summarizeAllocations({ intents, flows, positions: [], receipts: [], from: new Date(0), now }, true);
        for (const episode of result.recentClosed) {
            const entry = intents.find(i => i.id === episode.entryIds[0])!;
            const request = JSON.parse(entry.requestJson);
            const key = "trade-case:" + entry.id;
            const shiftId = entry.intentKey.replace(/^delegated:/, "").split(":")[0];
            const shift = await db.deskShift.findFirst({ where: { id: shiftId, bookId: book.id }, select: { id: true } });
            const allocation = await db.deskRecord.findUnique({ where: { bookId_key: { bookId: book.id, key: "entry-allocation:" + entry.id } } });
            const approved = allocation && JSON.parse(allocation.dataJson);
            const source = approved ? await db.deskRecord.findUnique({ where: { bookId_key: { bookId: book.id,
                key: `proposal:${approved.bookVersion}:live:${approved.proposalKey}:revision:${approved.proposalRevision}` } } }) : null;
            const p = source && JSON.parse(source.dataJson);
            await record(db, book.id, shift?.id ?? null, key, "case_seed", "host", { kind: "trade", sourceShiftId: shift?.id ?? null,
                at: entry.createdAt.toISOString(), openedAt: episode.openedAt, instrumentId: episode.instrumentId, entryIntentId: entry.id,
                decisionId: source?.id ?? null, proposalKey: request.proposalKey, thesis: p?.thesis ?? request.thesis, basis: p?.decisionPlan?.reason,
                mechanism: p?.decisionPlan?.mechanism, objection: p?.decisionPlan?.assessment?.competingExplanation, evidenceIds: p?.evidenceIds ?? [],
                evaluationHours: request.maxHoldHours ?? null, originalStop: request.stopPrice ?? null, selection: "all owned completed round trips",
                positionReviewPrefix: positionKey(episode.instrumentId, episode.openedAt) });
            const bench = await db.deskRecord.findUnique({where:{bookId_key:{bookId:book.id,key:`cash-benchmark:${episode.instrumentId}:${episode.openedAt}`}}});
            const outcome = { scope: "owned_actual", cashAlternative: bench ? {sourceId:bench.id,...evaluateCashBenchmark(JSON.parse(bench.dataJson),bench.createdAt,episode.closedAt!,flows)} : null, closedAt: episode.closedAt, netUsd: episode.netUsd, feesUsd: episode.feesUsd,
                fundingUsd: episode.fundingUsd, executionShortfallUsd: episode.shortfallUsd, entryIds: episode.entryIds };
            await db.$transaction(tx => recordCaseOutcome(tx, book.id, key, episode.instrumentId, outcome));
            await record(db, book.id, null, "review-due:" + key, "case_review_due", "host", { caseKey: key });
        }
        const key = "case-cursor:" + group.instrumentId;
        await db.deskRecord.upsert({ where: { bookId_key: { bookId: book.id, key } }, create: { bookId: book.id, key, kind: "case_cursor", role: "host", dataJson: String(group._count) },
            update: { dataJson: String(group._count) } });
    }
}
