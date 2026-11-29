import type { PrismaClient } from "@prisma/client";
import { decodeDeskArtifact } from "./artifacts";
import type { CandidateComparison } from "./candidate-comparison";
import type { compareEntryTiming, TimingScenario } from "./entry-timing";

type Candidate = CandidateComparison["candidates"][number];
type Timing = ReturnType<typeof compareEntryTiming>;
type Preview = { sourceId: number; instrumentId: string; priceEvidenceId: string; scenario: TimingScenario; timing: Timing };
type Db = Pick<PrismaClient, "deskRecord" | "deskArtifact">;

function samePrices(a: TimingScenario, b: TimingScenario) {
    return a.side === b.side && a.objective === b.objective && a.assumedLaterEntry === b.assumedLaterEntry &&
        (a.adverseExit ?? null) === (b.adverseExit ?? null);
}

/** Read the calculation actually returned to the model. Never reconstruct a quote from model-supplied text. */
export async function readTimingPreviews(db: Db, bookId: string, shiftId: string, rows: Candidate[], beforeId?: number) {
    const timed = rows.filter(r => r.timingScenario);
    if (!timed.length) return [];
    const scope = { bookId, shiftId, ...(beforeId && { id: { lt: beforeId } }) };
    const calls = await db.deskRecord.findMany({ where: { ...scope, kind: "tool", dataJson: { contains: '"timingScenario":' } },
        select: { key: true, dataJson: true } });
    const requests = new Map<string, { instrumentId: string; scenario: TimingScenario }>();
    for (const call of calls) {
        const { name, args } = JSON.parse(call.dataJson);
        if ((name === "order_book" || name === "market_history") && args?.timingScenario &&
            timed.some(r => r.instrumentId === args.instrumentId && samePrices(r.timingScenario!, args.timingScenario)))
            requests.set(call.key + ":result", { instrumentId: args.instrumentId, scenario: args.timingScenario });
    }
    if (!requests.size) return [];
    const receipts = await db.deskRecord.findMany({ where: { ...scope, kind: "tool_result", key: { in: [...requests.keys()] } },
        select: { id: true, key: true, dataJson: true }, orderBy: { id: "asc" } });
    const verified = receipts.flatMap(r => {
        const { artifactId, error } = JSON.parse(r.dataJson);
        return typeof artifactId === "string" && !error ? [{ ...r, artifactId: artifactId as string }] : [];
    });
    if (!verified.length) return [];
    const artifacts = await db.deskArtifact.findMany({ where: { bookId, kind: "tool_result", id: { in: verified.map(r => r.artifactId) } } });
    const byId = new Map(artifacts.map(a => [a.id, a]));
    const previews: Preview[] = [];
    for (const r of verified) {
        const a = byId.get(r.artifactId);
        if (!a) continue;
        let result;
        try { result = decodeDeskArtifact(a); } catch { continue; }
        const timing = result?.timingComparison;
        const priceEvidenceId = result?.current?.priceEvidenceId ?? result?.priceEvidenceId;
        if (typeof priceEvidenceId === "string" && timing?.quoteAt && Number.isFinite(timing.observedEntry))
            previews.push({ ...requests.get(r.key)!, sourceId: r.id, priceEvidenceId, timing });
    }
    return previews;
}

export function reconcileTiming(row: Candidate, journal: Timing, previews: Preview[]) {
    const matches = previews.filter(p => p.instrumentId === row.instrumentId && samePrices(p.scenario, row.timingScenario!) &&
        (row.timingPriceEvidenceId ? row.timingPriceEvidenceId === p.priceEvidenceId : row.evidenceIds.includes(p.priceEvidenceId)));
    const preview = matches[0];
    if (!preview || matches.some(p => p.priceEvidenceId !== preview.priceEvidenceId))
        return { status: preview ? "ambiguous_preview" : "unlinked_preview", preview: null, waitCostReversed: null };

    const a = preview.timing.moveToAssumedEntryBps, b = journal.moveToAssumedEntryBps;
    return { status: "linked", preview: { sourceId: preview.sourceId, priceEvidenceId: preview.priceEvidenceId,
        comparison: preview.timing }, waitCostReversed: a == null || b == null ? null : (a > 0 && b < 0) || (a < 0 && b > 0) };
}

export async function historicalTiming(db: Db, bookId: string, shiftId: string, comparisonId: number, data: CandidateComparison) {
    if (!Array.isArray(data.candidates)) return data;
    const rows = data.candidates as Array<Candidate & { timingComparison?: Timing; timingReconciliation?: unknown }>;
    const missing = rows.filter(r => r.timingScenario && r.timingComparison && !r.timingReconciliation);
    if (!missing.length) return data;
    const previews = await readTimingPreviews(db, bookId, shiftId, missing, comparisonId);
    return { ...data, candidates: rows.map(row => missing.includes(row)
        ? { ...row, timingReconciliation: reconcileTiming(row, row.timingComparison!, previews) } : row) };
}
