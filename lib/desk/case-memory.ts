import type { PrismaClient, Prisma } from "@prisma/client";
import type { ProposalDraft } from "./proposals";

export type CaseQuery = { instrumentId: string; mechanism?: string; horizonHours?: number; conditions?: string; family?: string };
type Row = { id: number; key: string; kind: string; role: string; shiftId: string | null; dataJson: string; createdAt: Date };
const text = (s: unknown, limit = 350) => typeof s === "string" ? s.slice(0, limit) : "";
const common = new Set(["with", "from", "after", "within", "hours", "hour", "prior", "material", "change", "price", "market", "unknown", "remaining", "evidence", "observed", "current", "trade", "could", "available"]);
const words = (s: string) => new Set((s.toLowerCase().match(/[a-z]{4,}/g) ?? []).filter(w => !common.has(w)));
const overlap = (a: Set<string>, b: string) => [...words(b)].filter(x => a.has(x)).length;

export function proposalQuery(p: Pick<ProposalDraft, "thesis" | "decisionPlan">, instrumentId: string): CaseQuery {
    return { instrumentId, mechanism: p.decisionPlan?.mechanism ?? p.thesis, horizonHours: p.decisionPlan?.horizonHours,
        family: p.decisionPlan?.allocation?.theme.family, conditions: p.decisionPlan?.allocation?.theme.driver };
}

type ResearchTask = { status?: string; result?: string; evidenceIds?: string[] };
const completedTask = (t: ResearchTask) => (t.status === "resolved" || t.status === "review") && !!t.result && !!t.evidenceIds?.length;

export function summarizeCase(row: Row, query: CaseQuery) {
    const data = JSON.parse(row.dataJson);
    const candidate = data.candidates?.find((c: CaseQuery) => c.instrumentId === query.instrumentId);
    if (row.kind === "candidate_comparison" && !candidate) return null;
    const value = candidate ?? data.note ?? data;
    const plan = value.decisionPlan;
    const task = value.researchPlan?.find(completedTask);
    const observation = row.kind === "research_observation" ? data.result?.assessment : null;
    const exact = data.experiment?.specification?.instrumentIds?.includes(query.instrumentId) || data.instrumentId === query.instrumentId || data.holdingInstrumentId === query.instrumentId ||
        !!candidate || data.legs?.some((leg: CaseQuery) => leg.instrumentId === query.instrumentId);
    const familyMatch = !!query.family && plan?.allocation?.theme.family === query.family;
    const contextMatch = overlap(words([query.mechanism, query.conditions].filter(Boolean).join(" ")), [plan?.mechanism, plan?.allocation?.theme.driver, value.thesis].join(" ")) >= 2;
    if (row.kind === "proposal_revision" && !exact && !familyMatch && !contextMatch) return null;
    const mechanism = text(data.experiment?.hypothesis ?? plan?.mechanism ?? value.mechanism ?? value.thesis ?? value.family);
    const basis = text((observation && [observation.status, observation.economics, observation.reliability].filter(Boolean).join(", ")) || task?.result || value.review || plan?.reason || value.reason || value.summary || value.support || value.lesson);
    const objection = text(observation?.limitations?.[0] || value.objection || value.dissent || plan?.assessment?.competingExplanation || value.counterexample || value.hold?.caseAgainst);
    const references = [...new Set<string>([...([data.runId, data.resultArtifactId].filter(Boolean)), ...(task?.evidenceIds ?? []), ...(data.runIds ?? []), ...(value.evidenceIds ?? [])])].slice(0, 4);
    const related = value.caseKey ?? value.proposalKey ?? data.proposalKey ?? (row.kind === "proposal_revision" ? value.key : undefined);
    const horizonHours = plan?.horizonHours ?? value.evaluationHours ?? value.horizonHours ?? null;
    const evidenceType = task || observation ? "completed_research" : row.kind === "case_outcome" ? "observed_outcome" :
        row.kind === "case_lesson" ? "reviewed_lesson" : "historical_assessment";
    return {
        sourceId: row.id, at: row.createdAt.toISOString(), shiftId: row.shiftId, kind: row.kind, role: row.role,
        mode: row.key.match(/^proposal:[^:]+:(live|research):/)?.[1] ?? value.mode ?? null,
        relatedProposal: related ?? null, revision: value.revision ?? data.proposalRevision ?? null,
        match: exact ? "instrument" : familyMatch ? "related_family" : contextMatch ? "related_context" : "linked_evidence",
        instruments: value.legs?.map((leg: CaseQuery) => leg.instrumentId) ?? data.experiment?.specification?.instrumentIds ?? (exact ? [query.instrumentId] : []),
        horizonHours, conditions: text(plan?.allocation?.theme.driver, 180),
        status: value.status ?? value.disposition ?? plan?.action ?? value.choice ?? "historical",
        mechanism, horizon: text(value.horizon, 160) || horizonHours,
        basis, objection, limit: text(observation?.limitations?.[1] || plan?.uncertainty || value.applicability || value.invalidation || value.changeCondition, 200),
        evidenceType,
        ...(candidate?.timingScenario && { timingScenario: candidate.timingScenario, timingComparison: candidate.timingComparison,
            timingReconciliation: candidate.timingReconciliation ?? { status: "journal_quote_only", instruction: "Read the case source for its cited preview." } }),
        references, completedResearch: !!task || !!observation, outcome: value.outcome ?? null,
    };
}
type Source = NonNullable<ReturnType<typeof summarizeCase>>;

export function selectCaseSources(rows: Row[], query: CaseQuery, asOf: Date, maxSources = 4) {
    const terms = words([query.mechanism, query.conditions].filter(Boolean).join(" "));
    const sources = rows.filter(r => r.createdAt <= asOf).flatMap(r => summarizeCase(r, query) ?? []);
    const rank = (s: Source) => (s.match === "instrument" ? 6 : 0) + (s.completedResearch ? 8 : 0) +
        Math.min(4, overlap(terms, s.mechanism + " " + s.basis)) + (query.horizonHours && s.horizonHours === query.horizonHours ? 2 : 0);
    sources.sort((a, b) => rank(b) - rank(a) || b.at.localeCompare(a.at) || b.sourceId - a.sourceId);
    const chosen: Source[] = [];
    const add = (s?: Source) => {
        if (s && chosen.length < maxSources && !chosen.some(p => p.sourceId === s.sourceId ||
            (s.relatedProposal && s.relatedProposal === p.relatedProposal && s.kind === p.kind && s.mode === p.mode))) chosen.push(s);
    };
    add(sources.find(s => s.completedResearch));
    add(sources.find(s => s.kind === "case_lesson") ?? sources.find(s => s.kind === "case_outcome"));
    add(sources.find(s => s.role !== "lead" && s.role !== "host" && s.objection));
    for (const s of sources) add(s);
    return { sources: chosen, omittedMatches: sources.length - chosen.length };
}

/** Separate bounded pools prevent a stream of newer unrelated journals or scans
 * from evicting a closed research revision. The source record remains accessible. */
export async function candidateHistory(db: Pick<PrismaClient, "deskRecord">, bookId: string, query: CaseQuery, asOf = new Date(), shiftId?: string) {
    const instrument = JSON.stringify(query.instrumentId);
    const scope = { bookId, createdAt: { lte: asOf }, ...(shiftId && { OR: [{ shiftId: null }, { shiftId: { not: shiftId } }] }) };
    const read = (where: Prisma.DeskRecordWhereInput) => db.deskRecord.findMany({ where: { AND: [scope, where] },
        orderBy: { id: "desc" }, take: 13 });
    const exact = { dataJson: { contains: instrument } };
    const proposal = { kind: "proposal_revision", ...exact };
    const terms = [...words([query.mechanism, query.conditions].filter(Boolean).join(" "))].slice(0, 2);
    const pools = await Promise.all([
        /* The first two pools supply instrument revisions for lineage joins below. */
        read(proposal),
        read({ ...proposal, AND: [{ dataJson: { contains: '"status":"resolved"' } }] }),
        read({ kind: { in: ["case_lesson", "case_outcome"] }, ...exact }),
        read({ kind: "candidate_comparison", ...exact }),
        query.family ? read({ kind: "proposal_revision", dataJson: { contains: '"family":' + JSON.stringify(query.family) } }) : [],
        terms.length >= 2 ? read({ kind: "proposal_revision", AND: terms.map(term => ({ dataJson: { contains: term } })) }) : [],
    ]);
    const revisions = [...pools[0], ...pools[1]];
    if (!revisions.some(r => JSON.parse(r.dataJson).researchPlan?.some(completedTask)))
        pools.push(await read({ kind: "research_observation", ...exact }));
    const keys = [...new Set(revisions.map(r => r.key.split(":revision:")[0]))].slice(0, 10);
    const shifts = [...new Set(revisions.map(r => r.shiftId).filter((v): v is string => !!v))];
    const proposalKeys = [...new Set(revisions.map(r => JSON.parse(r.dataJson).key as string))].slice(0,10);
    const [reviews, notes, directNotes, dispositions] = await Promise.all([
        keys.length ? read({ kind: "proposal_review", OR: keys.map(key => ({ key: { startsWith: key + ":review:" } })) }) : [],
        shifts.length ? read({ kind: "note", shiftId: { in: shifts } }) : [],
        read({ kind: "note", OR: [exact, { dataJson: { contains: '\"' + query.instrumentId + '@' } }] }),
        proposalKeys.length ? read({ kind: "research_disposition", OR: proposalKeys.map(key => ({dataJson:{contains:'"proposalKey":' + JSON.stringify(key)}})) }) : [],
    ]);
    pools.push(reviews, notes, directNotes, dispositions);
    const rows = [...new Map(pools.flatMap(p => p.slice(0, 12)).map(r => [r.id, r])).values()];
    return { instrumentId: query.instrumentId, asOf: asOf.toISOString(), status: "historical", applicability: "Prices, deadlines and permissions belong to their source episode. Establish the current candidate’s deadlines and invalidation independently.", cappedPools: pools.filter(p => p.length > 12).length,
        ...selectCaseSources(rows, query, asOf) };
}

export type HistoryPacket = Awaited<ReturnType<typeof candidateHistory>>;
export type HistoryLoader = (query: CaseQuery) => Promise<HistoryPacket>;
export function shiftHistory(db: Pick<PrismaClient, "deskRecord">, bookId: string, shiftId: string): HistoryLoader {
    const cache = new Map<string, Promise<HistoryPacket>>();
    return query => {
        const key = JSON.stringify(query);
        let packet = cache.get(key);
        if (!packet) {
            packet = candidateHistory(db, bookId, query, new Date(), shiftId).catch(() => ({
                instrumentId: query.instrumentId, asOf: new Date().toISOString(), status: "retrieval_failed", applicability: "Historical sources unavailable", sources: [], omittedMatches: 0, cappedPools: 0,
            }));
            cache.set(key, packet);
        }
        return packet;
    };
}
