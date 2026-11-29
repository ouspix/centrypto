// @vitest-environment node
import Ajv from "ajv";
import { expect, it } from "vitest";
import { compareEntryTiming, timingScenarioSchema, type TimingScenario } from "@/lib/desk/entry-timing";

const now = Date.parse("2026-11-28T20:02:25Z");
const scenario: TimingScenario = { side: "sell", condition: "A sustained break below .091277 and a failed recovery",
    informationGain: "A failed recovery would weaken the range-repair case.",
    levelBasis: "The earlier flush reached .08819 and recovered to .096862; use the break as one possible later entry.",
    assumedLaterEntry: .091277, objective: .08819, adverseExit: .096862 };

it("compares the INIT options using only prices known at the decision", () => {
    const result = compareEntryTiming(scenario, {bid: .093028, ask: .093048, time: now - 1000}, now);
    expect(result.observedEntry).toBe(.093028);
    expect(result.enterNow.toObjectiveBps).toBeCloseTo(520.06, 1);
    expect(result.moveToAssumedEntryBps).toBeCloseTo(188.22, 1);
    expect(result.afterConfirmation.toObjectiveBps).toBeCloseTo(338.20, 1);
    expect(result.shareOfFavorableMoveUsed).toBeCloseTo(.362, 3);
    expect(result.enterNow.toAdverseExitBps).toBeLessThan(0);
    expect(result.afterConfirmation.toAdverseExitBps!).toBeLessThan(result.enterNow.toAdverseExitBps!);
});

it("uses asks for longs and preserves better entries and moves beyond the objective", () => {
    const quote = {bid: 99, ask: 100, time: now};
    const long = {...scenario, side: "buy" as const, objective: 105, assumedLaterEntry: 98, adverseExit: 96};
    const better = compareEntryTiming(long, quote, now);
    expect(better.observedEntry).toBe(100);
    expect(better.moveToAssumedEntryBps).toBe(-200);
    expect(better.shareOfFavorableMoveUsed).toBe(-.4);
    const late = compareEntryTiming({...long, assumedLaterEntry: 108}, quote, now);
    expect(late.shareOfFavorableMoveUsed).toBe(1.6);
    expect(late.afterConfirmation.toObjectiveBps).toBeLessThan(0);
});

it("keeps unknowns and unavailable quotes explicit and allows qualitative confirmation", () => {
    const noLevels = {...scenario, assumedLaterEntry: null, objective: null};
    expect(new Ajv().compile(timingScenarioSchema)(noLevels)).toBe(true);
    const quote = {bid: 100, ask: 101, time: now};
    expect(compareEntryTiming(noLevels, quote, now)).toMatchObject({observedEntry:100,
        moveToAssumedEntryBps:null, shareOfFavorableMoveUsed:null, afterConfirmation:{toObjectiveBps:null}});
    expect(compareEntryTiming({...scenario, objective:100},quote,now).shareOfFavorableMoveUsed).toBeNull();
    for (const bad of [undefined, {...quote, time: now - 6000}, {...quote, ask: 99}])
        expect(compareEntryTiming(scenario,bad,now)).toMatchObject({observedEntry:null,quoteAt:null,
            enterNow:{toObjectiveBps:null,toAdverseExitBps:null},shareOfFavorableMoveUsed:null});
});
