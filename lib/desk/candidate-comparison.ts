import { portfolioChoiceSchema, reviewPortfolioChoice, type PortfolioChoice, type PriceFacts } from "./portfolio-choice";
import { timingScenarioSchema, type TimingScenario } from "./entry-timing";
type Candidate = { instrumentId: string; symbol?: string };
export function comparisonSlate(lanes: Array<{ family: string; candidates: Candidate[] }>, shortlist: Candidate[]) {
    const selected: Array<Candidate & { nominatedFrom: string }> = [];
    const add = (c: Candidate, source: string) => {
        if (!selected.some(x => x.instrumentId === c.instrumentId)) selected.push({ ...c, nominatedFrom: source });
    };
    for (const lane of lanes) {
        const candidate = lane.candidates.find(c => !selected.some(x => x.instrumentId === c.instrumentId));
        if (candidate) add(candidate, lane.family);
    }
    for (const candidate of shortlist) add(candidate, "remaining_shortlist");
    return { candidates: selected, instruction: "Starting slate, not a ranking or entry signal. Consider every nominated candidate using horizon-relevant evidence. Replace a nomination when another case is stronger. Different lanes are hypotheses, not independent signals. Record the comparison, including cash, with record_candidate_comparison; distinguish investigated cases from screen-only exclusions. Fewer credible candidates or urgent exposure work justify a narrower review with an explicit coverageReason. No trade quota." };
}
const text = { type: "string", minLength: 10, maxLength: 800 };
export const candidateComparisonSchema = {
    type: "object", additionalProperties: false,
    required: ["candidates", "preferredInstrumentId", "relativeReason", "coverageReason"],
    properties: {
        portfolioChoice: portfolioChoiceSchema,
        candidates: { type: "array", minItems: 0, items: {
            type: "object", additionalProperties: false,
            required: ["instrumentId", "mechanism", "stage", "evidenceIds", "support", "objection", "disposition", "nextStep"],
            properties: {
                timingScenario: timingScenarioSchema,
                timingPriceEvidenceId: { type: "string", minLength: 1, maxLength: 240, description: "Identify the preview quote used in your reasoning when multiple quotes are cited. Use its exact host priceEvidenceId." },
                evaluationHours: { type: "number", minimum: 0.25, maximum: 48, description: "Optional prospective pass observation horizon. Defaults to two hours for pass watches." },
                sizingReceipt: { type:"string", pattern:"^decision-size:[a-f0-9]{24}$", description:"Host receipt for live entry or size-dependent pass. Cite the receipt whose direction and dollar outcomes informed this choice." },
                entrySide: {type:"string", enum:["buy","sell"], description:"Direction compared with cash. Required for directional lead passes."},
                unsizedPassReason: { ...text, description:"For an investigated live pass independent of position size, state the evidence that rules out the thesis at any size." },
                instrumentId: { type: "string", minLength: 1 }, mechanism: text,
                stage: { type: "string", enum: ["investigated", "screen_only"] },
                evidenceIds: { type: "array", minItems: 1, maxItems: 8, items: { type: "string", minLength: 1 } },
                support: text, objection: { ...text, description: "Strongest objection. If it suggests a credible opposite trade, state the case for that direction and why it wins or loses against cash." },
                disposition: { type: "string", enum: ["enter", "wait", "research", "pass", "defer"] }, nextStep: { ...text, description: "If the decision hinges on future confirmation, include timingScenario with the value and cost of waiting, including on a pass." },
            },
        } },
        preferredInstrumentId: { type: ["string", "null"] },
        relativeReason: { type: "string", minLength: 10, maxLength: 2400, description: "In one or two short sentences, give the decisive reason for choosing the preferred candidate or cash. Put each asset's evidence in its candidate row." },
        coverageReason: { type: ["string", "null"], minLength: 10, maxLength: 2400, description: "Briefly explain why some candidates received only screening. Use null when all were investigated." },
    },
};
export type CandidateComparison = {
    portfolioChoice?: PortfolioChoice;
    candidates: Array<{ instrumentId: string; mechanism: string; stage: "investigated" | "screen_only"; evidenceIds: string[];
        support: string; objection: string; timingScenario?: TimingScenario; timingPriceEvidenceId?: string; evaluationHours?: number; disposition: string; nextStep: string; sizingReceipt?:string; entrySide?:"buy"|"sell"; unsizedPassReason?:string }>;
    preferredInstrumentId: string | null; relativeReason: string; coverageReason: string | null;
};
export function reviewCandidateComparison(input: CandidateComparison, facts?: PriceFacts) {
    for (const row of input.candidates) {
        if (row.timingScenario && row.entrySide && row.timingScenario.side !== row.entrySide)
            throw new Error("Use the compared entrySide for the timing scenario.");
    }
    const ids = input.candidates.map(c => c.instrumentId);
    if (new Set(ids).size !== ids.length) throw new Error("Compare distinct instruments; do not count multiple scenarios for one token as different candidates.");
    if (input.preferredInstrumentId !== null && !ids.includes(input.preferredInstrumentId)) throw new Error("Preferred instrument must be in this comparison; null means no new candidate selected, not liquidation of existing holdings.");
    if (input.portfolioChoice) reviewPortfolioChoice(input.portfolioChoice, facts);
    const investigated = input.candidates.filter(c => c.stage === "investigated").length;
    const limited = investigated === 0 || investigated < ids.length;
    if (limited && !input.coverageReason?.trim()) throw new Error("State coverageReason for a narrower investigation. Screen-only names do not count as investigated. Fewer candidates is allowed; no trade is required.");
    return { investigated, screenedOnly: ids.length - investigated, coverage: limited ? "limited_with_reason" : "compared",
        instruction: "Recorded model assessment, not verified alpha or entry permission. Repeated passes can be correct; compare the specific evidence and assumptions, not wording diversity. Lead passes have automatic outcome watches. Save separate research commitments or reopening conditions through their tools." };
}
