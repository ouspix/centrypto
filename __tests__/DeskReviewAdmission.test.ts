// @vitest-environment node
import { expect, it } from "vitest";
import { decodeTriage, isOpportunityTrigger, reusableTriage, triageLimits, type TriageCandidate, type TriageCheckpoint } from "@/lib/desk/review-admission";
const candidate: TriageCandidate = { instrumentId: "mainnet:perp:GRAM", nomination: "material_change", changes: [], previous: null, eligibleSides: ["long", "short"],
    current: { observedAt: 1000, price: 1.25, return1hBps: 100, return4hBps: 200, fundingHourly: 0, oiChange1hPct: 0 } };
const checkpoint: TriageCheckpoint = { instrumentId: candidate.instrumentId, decision: "monitor", side: null, at: 1000, reviewedAt: 0,
    observed: candidate.current, reason: "No decision-sensitive change", eligibleSides: ["long", "short"] };
it("reuses a bounded triage verdict across restarts, but reopens changed price, observations and investigations", () => {
    for (const decision of ["review", "monitor"]) {
        const legacy = JSON.parse(JSON.stringify({ ...checkpoint, decision, side: undefined }));
        expect(reusableTriage(legacy, candidate, 2000)).toBe(false);
    }
    expect(reusableTriage(JSON.parse(JSON.stringify(checkpoint)), candidate, 2000)).toBe(true);
    expect(reusableTriage(checkpoint, { ...candidate, eligibleSides: ["short"] }, 2000)).toBe(false);
    expect(reusableTriage(checkpoint, candidate, 1000 + triageLimits.deferMs)).toBe(false);
    expect(reusableTriage(checkpoint, { ...candidate, current: { ...candidate.current!, price: 1.23 } }, 2000)).toBe(false);
    expect(reusableTriage(checkpoint, { ...candidate, current: { ...candidate.current!, fundingHourly: .0001 } }, 2000)).toBe(false);
    expect(reusableTriage(checkpoint, { ...candidate, previous: { observed: null, reviewedAt: 1500 } }, 2000)).toBe(false);
    expect(reusableTriage(checkpoint, { ...candidate, current: null }, 2000)).toBe(false);
    expect(reusableTriage(checkpoint, { ...candidate, previous: { observed: null, reviewedAt: 0, summaryAt: 500 } }, 2000)).toBe(false);
});
it("never assigns urgent protection, actual fills, operator work or deadline reviews to opportunity triage", () => {
    for (const kind of ["risk", "correction", "operator", "scheduled", "follow_up", "missed_fill", "news"])
        expect(isOpportunityTrigger({ id: "w", kind, payload: {} })).toBe(false);
    expect(isOpportunityTrigger({ id: "w", kind: "fill", payload: { kind: "fill" } })).toBe(false);
    expect(isOpportunityTrigger({ id: "w", kind: "watch", payload: { condition: "deadline" } })).toBe(false);
    expect(isOpportunityTrigger({ id: "w", kind: "watch", payload: { condition: "depth_recovery" } })).toBe(true);
    for (const revisitWhen of ["ask_depth", "bid_depth", "both_depth"])
        expect(isOpportunityTrigger({ id: "w", kind: "watch", payload: { condition: "depth_recovery", revisitWhen } })).toBe(false);
    expect(isOpportunityTrigger({ id: "w", kind: "market_move", priority: 10, payload: {} })).toBe(false);
});
it("accepts any number of unique picks including every candidate, and rejects malformed picks", () => {
    const pool = Array.from({ length: 120 }, (_, i) => ({ ...candidate, instrumentId: "perp:" + i }));
    const picks = pool.map(c => ({ instrumentId: c.instrumentId, side: "long", reason: "Reclaimed support" }));
    const decode = (rows: unknown[]) => decodeTriage(JSON.stringify({ candidates: rows }), pool);
    expect(decode([])).toEqual([]);
    expect(decode(picks)).toEqual(picks.map(p => ({ ...p, decision: "review" })));
    for (const rows of [[picks[0], picks[0]], [{ ...picks[0], instrumentId: "unknown" }],
        [{ ...picks[0], side: "either" }], [{ ...picks[0], side: null }], [{ ...picks[0], reason: "" }]])
        expect(() => decode(rows)).toThrow();
});
