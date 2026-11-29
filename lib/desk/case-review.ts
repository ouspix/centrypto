import type { DeskBook, DeskShift, Prisma, PrismaClient } from "@prisma/client";
import { record } from "./books";
import { journalTransaction } from "./journal";
import { captureDeskPacket } from "./decision-packet";
import { codexDeskTransport, deskModelJson, type DeskTransport } from "./runtime";

export async function caseManagement(db: PrismaClient, bookId: string, seed: { instrumentId:string; openedAt?:string; positionReviewPrefix?:string }, closedAt?: string) {
    if (!seed.openedAt || !seed.positionReviewPrefix || !closedAt) return [];
    const scope = { bookId, role:"lead", createdAt:{ gte:new Date(seed.openedAt), lte:new Date(closedAt) } };
    const rows = await db.deskRecord.findMany({where:{...scope, OR:[{kind:"position_review",key:{startsWith:seed.positionReviewPrefix}},
        {kind:"portfolio_comparison",dataJson:{contains:JSON.stringify(seed.instrumentId)}}]},orderBy:[{createdAt:"asc"},{id:"asc"}]});
    const revised = new Set(rows.filter(r=>r.kind==="position_review").map(r=>r.shiftId));
    return rows.flatMap(r=>{
        const m=JSON.parse(r.dataJson);
        if (r.kind==="portfolio_comparison" && (revised.has(r.shiftId) || m.mode!=="live" || m.holdingInstrumentId!==seed.instrumentId ||
            !m.portfolio?.holdings?.some((h:{instrumentId:string;openedAt:string})=>h.instrumentId===seed.instrumentId && h.openedAt===seed.openedAt))) return [];
        return [{id:r.id,at:r.createdAt,choice:m.choice,change:m.materialChange??m.reason,objection:m.objection??m.hold?.caseAgainst}];
    });
}

const summary = { type: "string", minLength: 1, maxLength: 800 };
const fields = (names: string[]) => ({ type: "object", additionalProperties: false, required: names,
    properties: Object.fromEntries(names.map(k => [k, summary])) });

type CaseSeed = { kind: "pass" | "trade"; instrumentId: string; side?: string | null; at: string; deadline?: string };

export function overlappingPasses(a: CaseSeed, b: CaseSeed) {
    if (a.kind !== "pass" || b.kind !== "pass" || a.instrumentId !== b.instrumentId ||
        !a.side || a.side !== b.side || !a.deadline || !b.deadline) return false;
    const startA = Date.parse(a.at), startB = Date.parse(b.at);
    const endA = Date.parse(a.deadline), endB = Date.parse(b.deadline);
    const horizon = endA - startA;
    return horizon > 0 && horizon === endB - startB &&
        Math.min(endA, endB) - Math.max(startA, startB) >= horizon / 2;
}

async function queuedCase(db: PrismaClient, bookId: string, at: Date, family: string) {
    const queued = { bookId, kind: "case_review_due" };
    const batch = await db.deskRecord.findMany({ where: { ...queued, key: { startsWith: "review-due:" + family } }, orderBy: { id: "asc" }, take: 32 });
    if (!batch.length) return db.deskRecord.findFirst({ where: queued, orderBy: { id: "asc" } });
    // Keep regular FIFO slots for older cases. Recurrence uses decisions available
    // at assignment and does not inspect which direction subsequently paid.
    if (batch.length === 1 || Math.floor(+at / 14400000) % 3 === 0) return batch[0];
    const [seeds, recent] = await Promise.all([
        db.deskRecord.findMany({ where: { bookId, key: { in: batch.map(row => JSON.parse(row.dataJson).caseKey) } } }),
        db.deskRecord.findMany({ where: { bookId, kind: "candidate_comparison",
            dataJson: { contains: '"mode":"live"' }, createdAt: { gt: new Date(+at - 86400000), lte: at } }, orderBy: { id: "desc" }, take: 32 }),
    ]);
    const mentions = new Map<string, number>();
    for (const row of recent) {
        const ids = new Set<string>((JSON.parse(row.dataJson).candidates ?? []).map((c: CaseSeed) => c.instrumentId));
        for (const id of ids) mentions.set(id, (mentions.get(id) ?? 0) + 1);
    }
    const instruments = new Map(seeds.map(row => [row.key, (JSON.parse(row.dataJson) as CaseSeed).instrumentId]));
    const relevance = (row: typeof batch[number]) => mentions.get(instruments.get(JSON.parse(row.dataJson).caseKey) ?? "") ?? 0;
    return batch.reduce((chosen, row) => relevance(row) > relevance(chosen) ? row : chosen);
}

async function passPeers(db: PrismaClient, bookId: string, caseKey: string, seed: CaseSeed) {
    if (seed.kind !== "pass" || !seed.deadline || !seed.side) return [];
    const start = Date.parse(seed.at), end = Date.parse(seed.deadline);
    if (!(end > start)) return [];
    const nearby = await db.deskRecord.findMany({ where: { bookId, kind: "case_seed", key: { startsWith: "pass-case:" },
        createdAt: { gte: new Date(start - (end - start) / 2), lte: new Date(start + (end - start) / 2 + 5000) },
        dataJson: { contains: JSON.stringify(seed.instrumentId) } }, orderBy: { id: "asc" } });
    const keys = nearby.filter(row => row.key !== caseKey && overlappingPasses(seed, JSON.parse(row.dataJson))).map(row => row.key);
    if (!keys.length) return [];
    const outcomes = await db.deskRecord.findMany({ where: { bookId, key: { in: keys.map(key => "outcome:" + key) } } });
    const observed = new Set(outcomes.filter(row => JSON.parse(row.dataJson).outcome?.coverage === "observed").map(row => row.key));
    return keys.filter(key => observed.has("outcome:" + key));
}

/** One existing research slot reviews a case. Entry quality is committed before
 * any outcome is delivered. A retry reuses the committed phase and assignment. */
export async function reviewLearningCase(db: PrismaClient, book: DeskBook, shift: DeskShift, signal: AbortSignal, transport: DeskTransport = codexDeskTransport) {
    if (shift.mode !== "research") return false;
    const triggers = JSON.parse(shift.briefJson).triggers ?? [];
    if (triggers.length !== 1 || triggers[0].kind !== "hypothesis_research" || Math.floor(+shift.createdAt / 7200000) % 2) return false;
    const payload = triggers[0].payload;
    if (payload?.sourceShiftId || payload?.question || payload?.instrumentId) return false;
    const find = (key: string) => db.deskRecord.findUnique({ where: { bookId_key: { bookId: book.id, key } } });
    let assignment = await find("case-assignment:" + shift.id);
    if (!assignment) {
        const family = Math.floor(+shift.createdAt / 14400000) % 2 ? "trade-case:" : "pass-case:";
        const next = await queuedCase(db, book.id, shift.createdAt, family);
        if (!next) return false;
        assignment = await journalTransaction(db, book, shift, signal, tx =>
            record(tx, book.id, shift.id, "case-assignment:" + shift.id, "case_assignment", "host", JSON.parse(next.dataJson)));
    }
    const { caseKey } = JSON.parse(assignment.dataJson);
    const seed = await find(caseKey);
    if (!seed) throw new Error("Case seed missing");
    const c = JSON.parse(seed.dataJson);
    const old = await find("lesson:" + caseKey + ":1");
    if (old) return true;
    const realized = await find("outcome:" + caseKey);
    if (!realized) throw new Error("Case outcome missing");
    const outcome = JSON.parse(realized.dataJson);
    const peers = outcome.outcome?.coverage === "observed" ? await passPeers(db, book.id, caseKey, c) : [];
    const markOverlap = (tx: Prisma.TransactionClient, key: string, representativeCaseKey: string) =>
        tx.deskRecord.updateMany({ where: { bookId: book.id, key: "review-due:" + key, kind: "case_review_due" },
            data: { kind: "case_reviewed", dataJson: JSON.stringify({ caseKey: key, representativeCaseKey, reason: "overlapping_price_window" }) } });
    const prior = peers.length ? await db.deskRecord.findFirst({ where: { bookId: book.id,
        key: { in: peers.map(key => "lesson:" + key + ":1") } }, orderBy: { id: "asc" } }) : null;
    if (prior) {
        await journalTransaction(db, book, shift, signal, tx => markOverlap(tx, caseKey, JSON.parse(prior.dataJson).caseKey));
        return true;
    }
    const ask = async (instructions: string, input: unknown, names: string[]) => {
        const raw = await transport({ role: "lead", shiftId: shift.id, signal, effort: "medium", tools: [], meter: { kind: "role", bookId: book.id },
            instructions, input: deskModelJson(input), schema: fields(names), capture: p => captureDeskPacket(db, book.id, shift.id, p) });
        const result = JSON.parse(raw);
        if (names.some(k => typeof result[k] !== "string" || !result[k].trim() || result[k].length > 800)) throw new Error("Incomplete case review");
        return Object.fromEntries(names.map(k => [k, result[k]]));
    };
    let quality = await find("case-quality:" + caseKey);
    if (!quality) {
        const before = new Date(c.at);
        const source = c.decisionId && await db.deskRecord.findFirst({ where: { bookId: book.id, id: c.decisionId, createdAt: { lte: before } } });
        const decision = source && JSON.parse(source.dataJson);
        const records = c.sourceShiftId ? await db.deskRecord.findMany({ where: { bookId: book.id, shiftId: c.sourceShiftId, createdAt: { lte: before },
            kind: { in: ["consult", "note", "model_packet", "decision_size"] } }, orderBy: { id: "desc" }, take: 48 }) : [];
        const views = records.filter(r => r.kind === "consult" || (r.kind === "note" && r.role !== "lead")).slice(0, 6)
            .map(r => ({ id: r.id, at: r.createdAt, view: JSON.parse(r.dataJson) }));
        const sizes = records.filter(r => r.kind === "decision_size" && JSON.parse(r.dataJson).instrumentId === c.instrumentId)
            .slice(0, 2).map(r => ({ id: r.id, ...JSON.parse(r.dataJson) }));
        const packetIds = records.filter(r => r.kind === "model_packet").map(r => r.id);
        const result = await ask("Review this decision using only the dated evidence supplied. Assess factual support, the countercase, horizon, advice, cost assumptions and comparison with cash. State what is unverifiable. Keep financial outcomes unknown.",
            { seed: c, atDecision: decision?.decisionPlan ?? decision?.candidates?.find((x: {instrumentId:string}) => x.instrumentId === c.instrumentId),
                specialistViews: views, sizing: sizes, packetIds }, ["review", "decisiveEvidence", "unresolved"]);
        quality = await journalTransaction(db, book, shift, signal, tx => record(tx, book.id, shift.id, "case-quality:" + caseKey, "case_quality", "lead", result));
    }
    const qualityId = quality.id;
    const changes = await caseManagement(db, book.id, c, outcome.outcome.closedAt);
    const result = await ask("Keep the frozen process review and financial results separate. Assess timing, expression, costs and management changes against the original horizon. Allow sound losses, weak wins and unresolved attribution. Identify a bounded lesson, its applicability, a counterexample and proportionate next action. A single observation cannot establish an edge.",
        { seed: c, quality: JSON.parse(quality.dataJson), management: changes.length <= 12 ? changes : [...changes.slice(0, 6), ...changes.slice(-6)],
            omittedUpdates: Math.max(0, changes.length - 12), outcome: outcome.outcome }, ["attribution", "lesson", "applicability", "counterexample"]);
    await journalTransaction(db, book, shift, signal, async tx => {
        await record(tx, book.id, shift.id, "lesson:" + caseKey + ":1", "case_lesson", "lead", { ...result, caseKey, instrumentId: c.instrumentId,
            qualityId, outcomeId: outcome.sourceId, seedId: seed.id, managementIds: changes.map(r=>r.id), revision: 1,
            mechanism: c.mechanism ?? c.thesis, horizonHours: c.evaluationHours, evidenceIds: c.evidenceIds });
        await tx.deskRecord.updateMany({ where: { bookId: book.id, key: "review-due:" + caseKey }, data: { kind: "case_reviewed" } });
        for (const key of peers) await markOverlap(tx, key, caseKey);
    });
    return true;
}
