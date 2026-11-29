// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { assembleDeskInput } from "@/lib/desk/runtime";
import { deliverOverview, readMarketOverview } from "@/lib/desk/market-overview";
import { runRoundtable } from "@/lib/desk/roundtable";
import type { TradeProposal } from "@/lib/desk/proposals";

afterEach(() => { vi.useRealTimers(); });
const instrumentId = "mainnet:perp:W";
const ctx = { shiftId: "shift", role: "lead" as const, callId: "fixture", signal: new AbortController().signal };
const note = { summary: "Decision", thesis: "Two-hour relative repricing", invalidation: "Loss of retained range",
    dissent: "", evidenceIds: ["book@time"], followUpAt: null };
const source = { sourceId: 10, at: "2026-11-27T04:00:00Z", shiftId: "other", kind: "proposal_revision", role: "lead", mode: "research",
    relatedProposal: "closed-old-key", revision: 3, match: "instrument", status: "closed", mechanism: "Two-hour propagation",
    horizon: "Two hours", basis: "Adverse long baseline. Relative retention untested.", objection: "Finite repair", limit: "Unconditioned surge only",
    references: ["run-1"], completedResearch: true, outcome: null };

it("values an ex ante cash alternative with actual partial exits, fees and funding on either side", async () => {
    const {evaluateCashBenchmark} = await import("@/lib/desk/case-learning");
    for(const side of [-1,1]) {
        const b={quantity:2*side,exitVwap:100,feeRate:.001,quoteAt:new Date(1000).toISOString(),deadline:new Date(10000).toISOString()};
        const fills=[{quantity:-side,price:100+side*2,feeUsd:.1,pnlUsd:40,kind:"fill",occurredAt:new Date(3000)},
            {quantity:0,price:0,feeUsd:0,pnlUsd:-.3,kind:"funding",occurredAt:new Date(4000)},
            {quantity:-side,price:100+side*3,feeUsd:.1,pnlUsd:60,kind:"protection",occurredAt:new Date(5000)}];
        const measured=evaluateCashBenchmark(b,new Date(2000),new Date(5000).toISOString(),fills);
        expect(measured.actualMinusExitNowUsd).toBeCloseTo(4.7);
        expect(evaluateCashBenchmark(b,new Date(2000),new Date(11000).toISOString(),fills).status).toBe("incomparable");
        expect(evaluateCashBenchmark(b,new Date(2000),new Date(5000).toISOString(),fills.slice(1)).status).toBe("incomparable");
    }
});

it("keeps selected research and dissent visible after actual input compression", () => {
    const raw = assembleDeskInput({ openingBrief: { protection: "verified", researchBacklog: ["x".repeat(220000)] },
        candidateHistory: [{ instrumentId, sources: [source] }], consultations: [{ note: { dissent: "Exit liquidity uncertain" } }] });
    const visible = JSON.parse(raw);
    expect(raw.length).toBeLessThan(195000);
    expect(visible.candidateHistory[0].sources[0]).toEqual(source);
    expect(visible.consultations[0].note.dissent).toContain("liquidity");
    expect(visible.contextOmissions[0]).toContain("researchBacklog");
});

it("does not give an old rejection priority over dated relevant assessments", async () => {
    const { selectCaseSources } = await import("@/lib/desk/case-memory");
    const row = (id: number, kind: string, data: object) => ({ id, kind, key: String(id), shiftId: null, role: "lead",
        createdAt: new Date(id * 1000), dataJson: JSON.stringify(data) });
    const inputs = [
        row(1, "proposal_revision", { instrumentId, status: "rejected", reason: "Unproven thesis" }),
        row(2, "case_lesson", { instrumentId, lesson: "Require a sourced catalyst", horizonHours: 2 }),
        row(3, "candidate_comparison", { candidates: [{ instrumentId, disposition: "pass", evaluationHours: 2, support: "Exits thinned" }] }),
    ];
    const { sources } = selectCaseSources(inputs, { instrumentId, horizonHours: 2 }, new Date(5000), 2);
    expect(sources.map(s => [s.sourceId, s.evidenceType, s.horizonHours])).toEqual([
        [2, "reviewed_lesson", 2], [3, "historical_assessment", 2],
    ]);
});

it("allows independent initial disagreement and records why the lead accepts or rejects it", async () => {
    const proposal: TradeProposal = { status: "candidate", horizon: "2 hours", invalidation: "Release cancelled", evidenceIds: [], missingEvidence: [], economics: "Unresolved", updatedBy: "lead", sourceShiftId: "prior", key: "preferred", revision: 1, thesis: "PRIVATE_PITCH", legs: [{ instrumentId, side: "buy", quantity: null, entryPrice: null }], researchPlan: [],
        updatedAt: new Date().toISOString(), validUntil: new Date(Date.now()+60000).toISOString() };
    let consulted = false;
    await runRoundtable({ shiftId: "shift", mode: "live", brief: { triggers: [] }, tools: [], proposals: [proposal],
        memory: { risk: [{ thesis: "PRIVATE_PITCH" }] }, recordConsult: async c => { expect(c.independent).toBe(true); expect(c.note.dissent).toContain("correlated"); },
        transport: async t => {
            if (t.role === "risk") {
                expect(t.input).not.toContain("PRIVATE_PITCH"); expect(t.tools.every(x => x.access === "read")).toBe(true);
                expect(JSON.parse(t.input).openingBrief.focus).toEqual([instrumentId]);
                return JSON.stringify({ ...note, dissent: "Stress exit is correlated with incumbent risk." });
            }
            const r = await t.tools.find(t => t.name === "consult_colleague")!.run({ role: "risk", question: "How does W change joint downside?", proposalKey: "preferred", independent: true }, ctx) as any;
            consulted = true;
            return JSON.stringify({ ...note, dissent: r.note.dissent + " Retain cash because exit cost removes the marginal case." });
        }, save: async (_, n) => { expect(n.dissent).toMatch(/correlated.*exit cost/); } });
    expect(consulted).toBe(true);
});

it("finishes a stalled batch once, checks identity and expires quote comparisons again at wire delivery", async () => {
    vi.useFakeTimers(); vi.setSystemTime(0);
    let active = 0, peak = 0;
    const ids = ["fast", "stalled", "wrong", "slower"];
    const result = readMarketOverview(ids, ctx.signal, async id => {
        peak = Math.max(peak, ++active);
        if (id === "stalled") await new Promise(() => {});
        await new Promise(resolve => setTimeout(resolve, id === "slower" ? 55 : 1));
        active--;
        return { instrumentId: id === "wrong" ? "another" : id, validUntil: new Date(Date.now()+50).toISOString(),
            quoteAt: new Date().toISOString(), bid: 9, ask: 10, priceEvidenceId: id+"@quote", spreadBps: 1, entryDepth: {} as any,
            recentCloses: [{ closedAt: new Date(0).toISOString(), close: 8, liveSide: "above" as const, bidVsCloseBps: 1250 }] };
    }, 65);
    await vi.advanceTimersByTimeAsync(65);
    const batch = await result;
    expect(peak).toBe(3); expect(batch.observations.map(r=>r.instrumentId)).toEqual(ids);
    expect(batch.observations.map(r=>r.quoteStatus)).toEqual(["expired_or_invalid", "unavailable", "unavailable", "current_at_delivery"]);
    expect(batch.observations[0]).toMatchObject({ bid: null, entryDepth: null, recentCloses:[{close:8,liveSide:null}] });
    expect(deliverOverview(batch, 150).observations[3]).toMatchObject({ quoteStatus: "expired_or_invalid", ask: null });
});
