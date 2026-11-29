import { freshBookTime } from "./execution-risk";
import type { PriceFacts } from "./portfolio-choice";

export type TimingScenario = {
    side: "buy" | "sell";
    condition: string;
    informationGain: string;
    levelBasis: string;
    assumedLaterEntry: number | null;
    objective: number | null;
    adverseExit?: number | null;
};

const explanation = { type: "string", minLength: 1, maxLength: 500 };
const price = { type: ["number", "null"], exclusiveMinimum: 0 };
export const timingScenarioSchema = {
    type: "object", additionalProperties: false,
    description: "Prospective comparison when waiting for information could change entry economics. Use the original horizon for both entries and null for ungrounded prices.",
    required: ["side", "condition", "informationGain", "levelBasis", "assumedLaterEntry", "objective"],
    properties: {
        side: { type: "string", enum: ["buy", "sell"] },
        condition: { ...explanation, description: "What additional observation would change the decision?" },
        informationGain: { ...explanation, description: "Which false signal or adverse outcome could waiting help avoid?" },
        levelBasis: { ...explanation, description: "Cite contemporaneous evidence for these scenario prices or explain why they are unknown." },
        assumedLaterEntry: { ...price, description: "Plausible entry after the evidence arrives, allowing for delay and gaps. A trigger alone need not be a fill price." },
        objective: { ...price, description: "Same plausible favorable exit price by the original deadline for both entries." },
        adverseExit: { ...price, description: "Optional common exit in the adverse scenario." },
    },
};

/** Gross price sensitivity, at fixed units and an unchanged horizon. The desk owns the assumptions. */
export function compareEntryTiming(scenario: TimingScenario, quote: Pick<PriceFacts, "bid" | "ask" | "time"> | undefined, at: number) {
    const { side, assumedLaterEntry, objective, adverseExit } = scenario;
    const fresh = quote && freshBookTime(quote.time, at) && Number.isFinite(quote.ask) && quote.ask >= quote.bid && quote.bid > 0;
    const entry = fresh ? (side === "buy" ? quote.ask : quote.bid) : null;
    const sign = side === "buy" ? 1 : -1;
    function grossBps(from: number | null, to: number | null | undefined) {
        return from != null && to != null ? sign * (to - from) / from * 10000 : null;
    }
    const immediateRoom = grossBps(entry, objective);
    const moveToConfirmation = grossBps(entry, assumedLaterEntry);
    return {
        basis: "Gross price moves at equal units to the same exits by the original deadline. Positive moveToAssumedEntryBps is favorable movement forgone while waiting. A negative value means a better entry. A wait that never confirms stays in cash. Future fills, fees, impact and carry remain uncertain.",
        quoteAt: fresh ? new Date(quote.time).toISOString() : null, observedEntry: entry,
        moveToAssumedEntryBps: moveToConfirmation,
        shareOfFavorableMoveUsed: immediateRoom !== null && immediateRoom > 0 && moveToConfirmation !== null
            ? moveToConfirmation / immediateRoom : null,
        enterNow: { toObjectiveBps: immediateRoom, toAdverseExitBps: grossBps(entry, adverseExit) },
        afterConfirmation: { toObjectiveBps: grossBps(assumedLaterEntry, objective), toAdverseExitBps: grossBps(assumedLaterEntry, adverseExit) },
    };
}
