import "server-only";
import { proposalQuery, type HistoryLoader, type HistoryPacket, type CaseQuery } from "./case-memory";
import { randomUUID } from "node:crypto";
import type { RoleActivityEvent } from "./activity-types";
import { filledReviewTools, type FilledReview } from "./filled-review";
import { routineOpening } from "./routine-work";
import { entryDecisionReview, recentDecisionContext } from "./entry-decision";
import Ajv from "ajv";
import {
    codexDeskTransport,
    assembleDeskInput,
    type DeskTool,
    type DeskTransport,
} from "./runtime";
import {
    deskRoles,
    ROLE_VERSION,
    roleInstructions,
    roleNoteSchema,
    type DeskRole,
    type RoleNote,
} from "./roles";
import { openingSpecialists } from "./work-routing";
import {
    proposalSchema,
    validateProposal,
    researchQuestion,
    reviewedResearchDraft,
    type ProposalDraft,
    type TradeProposal,
    type ProposalReview,
} from "./proposals";

export type { DeskTool, DeskTransport } from "./runtime";
export type { DeskRole, RoleNote } from "./roles";
type Notes = Partial<Record<DeskRole, RoleNote>>;
export type DeskConsultation = {
    requester: DeskRole;
    colleague: DeskRole;
    question: string;
    note: RoleNote;
    proposalKey?: string;
    proposalRevision?: number;
    toolsUsed?: string[];
    independent?: boolean;
};

export type RoundtableInput = {
    shiftId: string;
    bookId?: string;
    /** Bounded, still-fresh public observations gathered by earlier roles in this shift. */
    history?: HistoryLoader;
    capture?: import("./runtime").DeskTurn["capture"];
    sharedObservations?: () => unknown;
    /** Refresh local policy/reconciliation before each role without model tool reads. */
    refreshContext?: () => Promise<Record<string, unknown>>;
    /** Opening cause, current exposures, changes, due watches, unresolved order receipts. */
    brief: unknown;
    mode: "research" | "live";
    tools: DeskTool[];
    activeRoles?: DeskRole[];
    memory?: Partial<Record<DeskRole, unknown>>;
    /** Only supply notes already committed for THIS shift and book. */
    completed?: Notes;
    /** Already committed consultations for this shift; reuse their analysis, not expired quotes. */
    consultations?: DeskConsultation[];
    proposals?: TradeProposal[];
    /** Prior shifts' findings remain dated evidence, never a fresh/reusable consultation. */
    historicalReviews?: ProposalReview[];
    saveProposal?: (
        draft: ProposalDraft,
        role: DeskRole,
    ) => Promise<TradeProposal>;
    /** Commit a role's note durably before dependent roles run. */
    save: (role: DeskRole, note: RoleNote) => Promise<void>;
    recordConsult?: (entry: DeskConsultation) => Promise<void>;
    onActivity?: (event: RoleActivityEvent) => Promise<void>;
    signal?: AbortSignal;
    transport?: DeskTransport;
};

const validate = new Ajv().compile(roleNoteSchema);
function decodeNote(raw: string): RoleNote {
    const note = JSON.parse(raw);
    if (!validate(note))
        throw new Error(
            "Codex desk journal did not match the role-note schema",
        );
    const result = note as RoleNote;
    if (
        result.followUpAt !== null &&
        (!/(Z|[+-]\d\d:\d\d)$/.test(result.followUpAt) ||
            !Number.isFinite(Date.parse(result.followUpAt)))
    )
        throw new Error("Desk follow-up time must include a timezone");
    return result;
}

function toolsForRole(
    input: RoundtableInput,
    role: DeskRole,
    consult: boolean,
    signal: AbortSignal,
    invocationId: string,
) {
    const opening = input.brief as { admission?: { requiredWorkOnly?: boolean }; triggers?: { kind: string }[];
        zeroFillReview?: FilledReview; filledReview?: FilledReview; portfolio?: { holdings: { instrumentId: string; quantity: number }[] } } | null;
    const requiredOnly = opening?.admission?.requiredWorkOnly && !opening.triggers?.some(t => t.kind === "operator");
    const available = (opening?.filledReview || opening?.zeroFillReview) ? filledReviewTools(input.tools,
        (opening.portfolio?.holdings ?? []).filter(h => h.quantity !== 0).map(h => h.instrumentId)) : input.tools;
    return available
        .filter(tool => !requiredOnly || tool.name !== "screen_markets")
        .filter(
            (tool) =>
                tool.access === "read" ||
                (!consult &&
                    (tool.access === "journal" ||
                        (input.mode === "live" &&
                            ((role === "lead" && tool.access === "lead") ||
                                (role === "execution" &&
                                    tool.access === "execution"))))),
        )
        .map((tool) => ({
            ...tool,
            run: async (
                args: Record<string, unknown>,
                ctx: Parameters<DeskTool["run"]>[1],
            ) => {
                if (signal.aborted || ctx.signal.aborted)
                    throw new Error("Desk shift cancelled");
                // Bind the authorization context to the host's shift, never to model or tool arguments.
                return tool.run(args, {
                    ...ctx,
                    role,
                    shiftId: input.shiftId,
                    bookId: input.bookId,
                    invocationId,
                });
            },
        }));
}

export async function runRoundtable(
    input: RoundtableInput,
): Promise<Partial<Record<DeskRole, RoleNote>>> {
    if (!input.shiftId.trim())
        throw new Error("A durable desk shift ID is required");
    const notes: Notes = { ...input.completed };
    const consultations = [...(input.consultations ?? [])];
    const proposals = new Map((input.proposals ?? []).map((p) => [p.key, p]));
    const backlog=(input.brief as {researchBacklog?:Array<{proposalKey:string;attempts:Array<{status:string;originShiftId?:string}>}>}|null)?.researchBacklog??[];
    const submittedResearchProposals=new Set(backlog.filter(p=>p.attempts.some(a=>["queued","running"].includes(a.status)||(a.originShiftId===input.shiftId&&a.status==="completed"))).map(p=>p.proposalKey));
    let newProposals = (input.proposals ?? []).filter(
        (p) => p.sourceShiftId === input.shiftId,
    ).length;
    let proposalWrite = Promise.resolve();
    let specialistCalls = consultations.length;
    let automaticResearchCalls = consultations.filter((c) =>
        c.question.startsWith("[Research task "),
    ).length;
    const pendingConsults = new Map<string, Promise<RoleNote>>();
    for (const note of Object.values(notes)) decodeNote(JSON.stringify(note));
    const transport = input.transport ?? codexDeskTransport;
    type SavedReview = FilledReview & { recordedHoldings: string[] };
    const openingReview = input.brief as { filledReview?: SavedReview; zeroFillReview?: SavedReview } | null;
    const executionReview = openingReview?.zeroFillReview ?? openingReview?.filledReview;
    const controller = new AbortController();
    const abort = () => controller.abort();
    input.signal?.addEventListener("abort", abort, { once: true });
    if (input.signal?.aborted) controller.abort();

    const report = async (event: RoleActivityEvent) => {
        try {
            await input.onActivity?.(event);
        } catch {
            console.warn("[Desk activity] Could not record analyst activity");
        }
    };
    const runRole = async (
        role: DeskRole,
        prior: Notes,
        question?: string,
        requester: DeskRole | null = null,
        parentInvocationId: string | null = null,
        assignedProposal?: TradeProposal,
        independent = false,
    ): Promise<RoleNote> => {
        if (controller.signal.aborted) throw new Error("Desk shift cancelled");
        const event: RoleActivityEvent = {
            invocationId: randomUUID(),
            role,
            requester,
            ...(question ? { question: question.replace(/\s+/g, " ").trim().slice(0, 240) } : {}),
            parentInvocationId,
            phase: "started",
            startedAt: new Date().toISOString(),
            endedAt: null,
            error: null,
        };
        await report(event);
        try {
            const tools: DeskTool[] = toolsForRole(
                input,
                role,
                !!question,
                controller.signal,
                event.invocationId,
            );
            if (!independent) tools.push({
                name: "read_trade_proposals",
                access: "read",
                description:
                    "Read this shift's mode-scoped proposal board and reviews. Research and live boards have separate revisions; research_backlog can inspect live ideas but this tool edits neither board. Older-version reviews are historical.",
                inputSchema: {
                    type: "object",
                    properties: {},
                    additionalProperties: false,
                },
                run: async () => ({
                    mode: input.mode,
                    proposals: [...proposals.values()],
                    entryDecisions: [...proposals.values()].map(p => ({ proposalKey: p.key, revision: p.revision, ...entryDecisionReview(p.decisionPlan) })),
                    reviews: consultations.filter((c) => c.proposalKey),
                    historicalReviews: input.historicalReviews ?? [],
                    remainingSpecialistCalls: Math.max(0, 6 - specialistCalls),
                }),
            });
            if (!question && input.saveProposal)
                tools.push({
                    name: "update_trade_proposal",
                    access: "journal",
                    inputSchema: proposalSchema,
                    description:
                        "Create or revise a draft on THIS shift's mode-scoped board. Use expectedRevision=0 for a new key; preserve findings. On a substantive decision record decisionPlan and its evidence assessment. Before a new discretionary entry also supply decisionPlan.allocation: net continuation/stagnation/failure payoff, support for required extension, concrete event sizing/timing action, and common-driver joint exposure versus cash. Host checks review completeness and ticket consistency, not an alpha score or payoff ratio. Changed criteria require a fresh changeReason. Legacy plans remain readable/closable but cannot authorize a new entry without this review. Research cannot edit live revisions; use resolve_research_idea for findings. Null price/size means unresolved. Only the lead parks/closes proposals. Saving never authorizes an order.",
                    run: async (args) => {
                        const write = proposalWrite.then(async () => {
                            if (controller.signal.aborted)
                                throw new Error("Desk shift cancelled");
                            validateProposal(args, role);
                            if (input.history && input.mode === "live" && args.decisionPlan?.action === "enter" && args.status === "candidate") {
                                for (const leg of args.legs) {
                                    const packet = await input.history(proposalQuery(args, leg.instrumentId));
                                    const research = packet.sources.filter(s => s.completedResearch && s.match === "instrument");
                                    if (research.length && !args.decisionPlan.historyReview?.some(r => research.some(s => s.sourceId === r.sourceId)))
                                        return { recorded: false, candidateHistory: packet, instruction: "Reconcile the prior research in decisionPlan.historyReview. Cite its sourceId and explain applicability or evidence for a difference. Choose your own action." };
                                }
                            }
                            const fresh = args.expectedRevision===0 && !proposals.has(args.key);
                            if (
                                fresh &&
                                newProposals >= 4
                            )
                                throw new Error(
                                    "Four new ideas already saved this turn. Track recorded passes with set_watch and omit proposalKey. Existing proposals can still be revised.",
                                );
                            const stored = await input.saveProposal!(
                                args,
                                role,
                            );
                            if (fresh) newProposals++;
                            proposals.set(stored.key, stored);
                            return stored;
                        });
                        proposalWrite = write.then(
                            () => undefined,
                            () => undefined,
                        );
                        return write;
                    },
                });
            let consultationCount = consultations.filter(
                (c) => c.requester === role,
            ).length;
            if (!question && !input.activeRoles)
                tools.push({
                    name: "consult_colleague",
                    access: "read",
                    description:
                        "Ask only the specialist needed to resolve a concrete question. Include proposalKey for a candidate review; the host attaches the exact revision. Identical completed requests reuse their historical answer. Change the question explicitly when fresh evidence or quotes are needed. At most six new consultations per shift; no nested delegation or transferred authority.",
                    inputSchema: {
                        type: "object",
                        additionalProperties: false,
                        required: ["role", "question"],
                        properties: {
                            role: {
                                type: "string",
                                enum: deskRoles.filter((r) => r !== role),
                            },
                            independent: { type: "boolean", description: "Request a facts-first initial view. Ask a neutral question naming the instrument and uncertainty. The initial packet omits the current proposal and colleagues’ verdicts." },
                            question: {
                                type: "string",
                                minLength: 1,
                                maxLength: 1000,
                            },
                            proposalKey: {
                                type: "string",
                                minLength: 1,
                                maxLength: 80,
                            },
                        },
                    },
                    run: async (args) => {
                        if (controller.signal.aborted)
                            throw new Error("Desk shift cancelled");
                        const colleague = args.role as DeskRole;
                        if (
                            colleague === role ||
                            !deskRoles.includes(colleague) ||
                            typeof args.question !== "string" ||
                            !args.question.trim() ||
                            args.question.length > 1000
                        )
                            throw new Error(
                                "Invalid or exhausted colleague consultation",
                            );
                        const proposal =
                            typeof args.proposalKey === "string"
                                ? proposals.get(args.proposalKey)
                                : undefined;
                        if (
                            args.proposalKey !== undefined &&
                            (!proposal ||
                                Date.parse(proposal.validUntil) <= Date.now())
                        )
                            throw new Error(
                                "Read a current shared proposal before requesting its review.",
                            );
                        const question = args.question.trim();
                        const match = (c: DeskConsultation) =>
                            c.requester === role &&
                            c.colleague === colleague &&
                            !!c.independent === (args.independent === true) &&
                            c.question === question &&
                            c.proposalKey === proposal?.key &&
                            c.proposalRevision === proposal?.revision;
                        const saved = consultations.find(match);
                        if (saved)
                            return {
                                colleague,
                                note: saved.note,
                                reused: true,
                                proposalKey: saved.proposalKey,
                                proposalRevision: saved.proposalRevision,
                                warning:
                                    "Historical review; quote validity is unchanged.",
                            };
                        const key = JSON.stringify([
                            role,
                            colleague,
                            question,
                            proposal?.key,
                            proposal?.revision,
                            args.independent === true,
                        ]);
                        const pending = pendingConsults.get(key);
                        if (pending)
                            return {
                                colleague,
                                note: await pending,
                                reused: true,
                                proposalKey: proposal?.key,
                                proposalRevision: proposal?.revision,
                            };
                        if (
                            consultationCount >= (role === "lead" ? 6 : 2) ||
                            specialistCalls >= 6
                        )
                            throw new Error(
                                "Specialist budget exhausted; decide or state the unresolved research need.",
                            );
                        consultationCount++;
                        specialistCalls++;
                        const work = runRole(
                            colleague,
                            { ...notes },
                            question,
                            role,
                            event.invocationId,
                            proposal,
                            args.independent === true,
                        );
                        pendingConsults.set(key, work);
                        try {
                            const note = await work;
                            return {
                                colleague,
                                mandateVersion: ROLE_VERSION,
                                note,
                                proposalKey: proposal?.key,
                                proposalRevision: proposal?.revision,
                            };
                        } finally {
                            pendingConsults.delete(key);
                        }
                    },
                });
            const usedTools = new Set<string>();
            const hostContext = {
                role,
                shiftId: input.shiftId,
                bookId: input.bookId,
                signal: controller.signal,
                invocationId: event.invocationId,
                callId: "host-research",
            };
            tools.push({
                name: "tool_catalog",
                access: "read",
                description:
                    "List the actual capabilities and permissions available in this session. Research tools do not grant execution authority.",
                inputSchema: {
                    type: "object",
                    properties: {},
                    additionalProperties: false,
                },
                run: async () =>
                    tools.map((t) => ({
                        name: t.name,
                        access: t.access,
                        description: t.description,
                    })),
            });
            const historyDelivered = new Set<string>();
            const completedResearchTools = new Set<string>();
            let comparisonRecorded = false;
            const portfolioComparisons = new Set<string>(executionReview?.recordedHoldings);
            const presentedTools = tools.map((t) => ({
                ...t,
                run: async (
                    a: Record<string, unknown>,
                    c: Parameters<DeskTool["run"]>[1],
                ) => {
                    usedTools.add(t.name);
                    if(t.name === "backtest_strategy" && opening?.triggers?.some(t => t.kind === "hypothesis_research") && a.engine !== "candles" && (!Array.isArray(a.additionalWindows) || a.additionalWindows.length < 2))
                        throw new Error("Scheduled hypothesis research requires a campaign: supply at least two additionalWindows on distinct dates, with fixed rules/costs. A single short window is only a smoke test. Inspect backtest_catalog for supported dates.");
                    // A batched save-and-test call must await the already pending draft commit.
                    if(["backtest_strategy", "set_watch", "manage_watch", "trade_plan"].includes(t.name)&&typeof a.proposalKey==="string")await proposalWrite;
                    if (t.name === "record_candidate_comparison" && input.history && Array.isArray(a.candidates)) {
                        const missing = a.candidates.filter(candidate => candidate.stage === "investigated" && typeof candidate.instrumentId === "string" && !historyDelivered.has(candidate.instrumentId));
                        for (let i = 0; i < missing.length; i += 3) {
                            const candidateHistory = await Promise.all(missing.slice(i, i + 3).map(candidate => input.history!({ instrumentId: candidate.instrumentId, mechanism: candidate.mechanism })));
                            for (const packet of candidateHistory) historyDelivered.add(packet.instrumentId);
                            if (candidateHistory.some(p => p.sources.length || p.status === "retrieval_failed")) return { recorded: false, candidateHistory,
                                instruction: "Review these dated findings or retrieval gaps for the newly investigated instrument. Cite relevant source IDs and applicability in the case, then record your own choice." };
                        }
                    }
                    const result = await t.run(a, c);
                    if (typeof a.instrumentId === "string" && (t.name === "candidate_history" ||
                        (t.name === "market_history" && (result as {candidateHistory?: unknown})?.candidateHistory))) historyDelivered.add(a.instrumentId);
                    if (t.name === "record_candidate_comparison" && (result as { recorded?: boolean })?.recorded) comparisonRecorded = true;
                    if (["record_candidate_comparison", "record_portfolio_comparison"].includes(t.name) && (result as { portfolioRecorded?: boolean })?.portfolioRecorded) {
                        const id = (result as { holdingInstrumentId?: string }).holdingInstrumentId;
                        if (id) portfolioComparisons.add(id);
                    }
                    if(t.name==="backtest_strategy"&&typeof a.proposalKey==="string"&&["queued","running"].includes(String((result as {status?:string})?.status)))submittedResearchProposals.add(a.proposalKey);
                    if(t.name==="backtest_strategy")completedResearchTools.add(t.name);
                    if(t.name==="resolve_research_idea"&&(result as {researchProgress?:boolean})?.researchProgress)completedResearchTools.add(t.name);
                    if(t.name==="start_prospective_test"&&!(result as {reused?:boolean})?.reused)completedResearchTools.add("backtest_strategy");
                    if(t.name==="retry_backtest" && result && typeof result==="object" && ["queued","running"].includes(String((result as {status?:unknown}).status)))completedResearchTools.add("backtest_strategy");
                    return result;
                },
            }));
            const resolveReadyResearch = async () => {
                const consult = tools.find(
                        (t) => t.name === "consult_colleague",
                    ),
                    update = tools.find(
                        (t) => t.name === "update_trade_proposal",
                    );
                if (
                    role !== "lead" ||
                    question ||
                    input.activeRoles || executionReview ||
                    !consult ||
                    !update
                )
                    return 0;
                let completed = 0;
                for (const key of proposals.keys()) {
                    let p = proposals.get(key)!;
                    if (
                        p.status === "closed" ||
                        Date.parse(p.validUntil) <= Date.now()
                    )
                        continue;
                    for (const initial of p.researchPlan ?? []) {
                        p = proposals.get(key)!;
                        const task = p.researchPlan.find(
                            (t) => t.id === initial.id,
                        );
                        if (!task || task.status !== "ready") continue;
                        // Submission owns the next step through its completion event.
                        // A still-ready draft must not launch a polling consultation.
                        if(submittedResearchProposals.has(p.key)&&["backtest_strategy","backtest_status","retry_backtest"].includes(task.nextTool))continue;
                        const q = researchQuestion(p, task);
                        let receipt = consultations.find(
                            (c) =>
                                c.requester === "lead" &&
                                c.colleague === task.owner &&
                                c.question === q &&
                                c.proposalKey === p.key &&
                                c.proposalRevision === p.revision,
                        );
                        if (!receipt) {
                            if (
                                automaticResearchCalls >= 2 ||
                                specialistCalls >= 6
                            )
                                return completed;
                            automaticResearchCalls++;
                            await consult.run(
                                {
                                    role: task.owner,
                                    question: q,
                                    proposalKey: p.key,
                                },
                                hostContext,
                            );
                            receipt = consultations.find(
                                (c) =>
                                    c.requester === "lead" &&
                                    c.colleague === task.owner &&
                                    c.question === q &&
                                    c.proposalKey === p.key &&
                                    c.proposalRevision === p.revision,
                            );
                        }
                        if (receipt) {
                            await update.run(
                                reviewedResearchDraft(
                                    p,
                                    task.id,
                                    receipt.note,
                                    receipt.toolsUsed ?? [],
                                ) as unknown as Record<string, unknown>,
                                hostContext,
                            );
                            completed++;
                        }
                    }
                }
                return completed;
            };
            // Recovered ready work runs once; committed receipts repair an interrupted
            // proposal update even when this shift's new-consultation budget is spent.
            await resolveReadyResearch();
            let opportunityScan: unknown;
            const opening = input.brief as {
                triggers?: { kind: string; priority?: number; payload?: unknown }[]; routineOnly?: boolean; admission?: { requiredWorkOnly?: boolean; scheduledPortfolioReview?: boolean };
                portfolio?: { holdings?: Array<{ instrumentId: string; quantity: number }> }; portfolioReviewReuse?: unknown;
            } | null;
            const discovery = opening?.triggers?.find(t => t.kind === "opportunity_scan");
            const screening = tools.find((t) => t.name === "screen_markets");
            const leadDiscovery = role === "lead" && !question && discovery;
            if (leadDiscovery && discovery.payload) {
                const { triage, ...scan } = discovery.payload as Record<string, unknown>;
                opportunityScan = opening?.admission ? scan : discovery.payload;
            }
            if (
                role === "lead" &&
                !question &&
                !discovery &&
                !opening?.admission?.requiredWorkOnly &&
                !opening?.admission?.scheduledPortfolioReview &&
                (input.mode === "live" || !input.activeRoles) &&
                opening?.routineOnly !== true &&
                screening &&
                opening?.triggers?.some((t) => t.kind === "scheduled")
            ) {
                try {
                    opportunityScan = await screening.run(
                        { limit: 5 },
                        { ...hostContext, callId: randomUUID() },
                    );
                } catch (e) {
                    opportunityScan = {
                        status: "unavailable",
                        reason:
                            e instanceof Error
                                ? e.message
                                : "Screen unavailable",
                    };
                }
            }
            const requiresComparison = role === "lead" && !question && input.mode === "live" &&
                !opening?.admission?.requiredWorkOnly &&
                opening?.routineOnly !== true && !!opening?.triggers?.some(t => t.kind === "scheduled" || t.kind === "opportunity_scan") &&
                tools.some(t => t.name === "record_candidate_comparison");
            const requiresReplay = role === "lead" && !question && opening?.triggers?.some(t => t.kind === "hypothesis_research");
            const scheduledPortfolio = executionReview?.scheduled || opening?.triggers?.some(t => t.kind === "scheduled");
            const nominatedIds = new Set((discovery?.payload as { comparisonBrief?: { candidates?: Array<{ instrumentId: string }> } })
                ?.comparisonBrief?.candidates?.map(c => c.instrumentId) ?? []);
            if (executionReview) {
                for (const id of [...executionReview.investigated, ...executionReview.screened]) nominatedIds.add(id);
                for (const fill of executionReview.fills) nominatedIds.add(fill.instrumentId);
            }
            // Discovery of an unrelated candidate does not require another journal
            // for every incumbent. Scheduled reviews still cover the whole book.
            const portfolioTargets = (opening?.portfolio?.holdings ?? []).filter(p => p.quantity !== 0 &&
                (scheduledPortfolio || nominatedIds.has(p.instrumentId)));
            const requiresPortfolio = role === "lead" && !question && input.mode === "live" &&
                !opening?.portfolioReviewReuse &&
                portfolioTargets.length > 0 &&
                !opening?.triggers?.some(t => (t.priority ?? 0) >= 10 || ["risk", "correction", "fill", "missed_fill"].includes(t.kind)) &&
                tools.some(t => t.name === "record_portfolio_comparison");
            const missingPortfolio = () => portfolioTargets.filter(p => !portfolioComparisons.has(p.instrumentId)).map(p => p.instrumentId);
            const scan = (opportunityScan ?? discovery?.payload) as { comparisonBrief?: { candidates?: Array<CaseQuery & { nominatedFrom?: string }> } } | undefined;
            const candidates = new Map<string, CaseQuery>();
            const add = (q: CaseQuery) => { if (q.instrumentId && !candidates.has(q.instrumentId)) candidates.set(q.instrumentId, q); };
            for (const leg of assignedProposal?.legs ?? []) add(independent ? { instrumentId: leg.instrumentId } : proposalQuery(assignedProposal!, leg.instrumentId));
            for (const t of opening?.triggers ?? []) {
                const p = t.payload as { instrumentId?: string; instrumentIds?: string[] } | undefined;
                for (const id of [...(p?.instrumentIds ?? []), p?.instrumentId]) if (id) add({ instrumentId: id });
            }
            for (const c of scan?.comparisonBrief?.candidates ?? []) add({ instrumentId: c.instrumentId, mechanism: c.mechanism ?? c.nominatedFrom });
            for (const p of opening?.portfolio?.holdings ?? []) add({ instrumentId: p.instrumentId });
            if (!independent) for (const p of proposals.values()) for (const leg of p.legs ?? []) add(proposalQuery(p, leg.instrumentId));
            const queries = [...candidates.values()];
            const history: HistoryPacket[] = [];
            if (input.history && !executionReview && !opening?.triggers?.some(t => (t.priority ?? 0) >= 10)) {
                for (let i = 0; i < Math.min(queries.length, 8); i += 2)
                    history.push(...await Promise.all(queries.slice(i, i + 2).map(q => input.history!(q))));
            }
            let note: RoleNote | undefined;
            for (let synthesis = 0; synthesis < 2; synthesis++) {
                const observations = await input.sharedObservations?.();
                const brief = input.activeRoles ? routineOpening(input.brief, role) : input.brief;
                const refreshed = await input.refreshContext?.();
                let modelBrief = refreshed ? { ...(brief as Record<string, unknown>), ...refreshed } : brief;
                if (leadDiscovery && modelBrief && typeof modelBrief === "object" && "triggers" in modelBrief) {
                    const b = modelBrief as { triggers: NonNullable<NonNullable<typeof opening>["triggers"]>; admission?: Record<string, unknown> };
                    const { entryDepthChecks, ...admission } = b.admission ?? {};
                    const primary = b.triggers.find(t => t.kind === "opportunity_scan");
                    modelBrief = { ...b, ...(b.admission ? { admission } : {}),
                        triggers: b.triggers.map(t => t === primary ? { ...t, payload: { source: "opportunityScan" } } : t) };
                }
                if (independent) {
                    const b = modelBrief as Record<string, any>;
                    modelBrief = { asOf: b.asOf, strategyProfile: b.strategyProfile, protection: b.protection, mandate: b.mandate,
                        marketContext: b.marketContext, holdings: b.portfolio?.holdings?.map(({instrumentId, quantity, stopPrice, originalExitDeadline}: any) => ({instrumentId, quantity, stopPrice, originalExitDeadline})),
                        focus: assignedProposal?.legs.map(l => l.instrumentId) };
                }
                for (const p of history) historyDelivered.add(p.instrumentId);
                const result = await transport({
                    capture: input.capture, invocationId: event.invocationId, synthesis,
                    role,
                    effort: role === "lead" ? "high" : "medium",
                    meter: {
                        kind: question ? "consult" : "role",
                        bookId: input.bookId,
                    },
                    shiftId: input.shiftId,
                    signal: controller.signal,
                    schema: roleNoteSchema,
                    instructions: roleInstructions(role, {
                        live: input.mode === "live",
                        consult: !!question,
                    }),
                    tools: presentedTools,
                    input: assembleDeskInput({
                        openingBrief: modelBrief,
                        ...(!independent && observations &&
                        (!Array.isArray(observations) || observations.length)
                            ? { sharedObservations: observations }
                            : {}),
                        candidateHistory: history, omittedHistoryInstruments: queries.filter(q => !history.some(p => p.instrumentId === q.instrumentId)).map(q => q.instrumentId),
                        previousJournal: independent ? [] : input.memory?.[role] ?? [],
                        decisionContext: independent ? undefined : recentDecisionContext([...proposals.values()]),
                        ...(independent ? { assessmentMode: "independent_initial", instruction: "Identify your own case and strongest countercase from shared facts. The lead will reconcile the assessments." } : {}),
                        ...(requiresComparison ? { comparisonWork: {
                            recorded: comparisonRecorded,
                            previousDecision: note ?? null,
                            ...(leadDiscovery && !synthesis && tools.some(t => t.name === "market_overview") ? {
                                firstRead: "Batch admitted candidates in market_overview. Use its quotes view for price refreshes and market_history for a specific missing detail. Reuse supplied proposals. Record your comparison before routine follow-up writes. Distinguish planned actions from confirmed receipts.",
                            } : {}),
                            instruction: "Consider every admitted candidate against cash. Focus additional investigation on questions that could change the decision. Record actual investigation coverage before the final journal, explaining narrower coverage. On a second synthesis finish using already observed evidence; do not repeat orders, scans or unchanged tool reads. No trade quota and no requirement to find positive expectancy. Admission is permission to investigate, never an entry signal or renewed trade authority.",
                        } } : {}),
                        ...(role === "lead" && !independent
                            ? {
                                  previousSpecialistJournals:
                                      Object.fromEntries(
                                          deskRoles
                                              .filter((r) => r !== "lead")
                                              .map((r) => [
                                                  r,
                                                  Array.isArray(
                                                      input.memory?.[r],
                                                  )
                                                      ? (
                                                            input.memory![
                                                                r
                                                            ] as unknown[]
                                                        ).slice(0, 1)
                                                      : [],
                                              ]),
                                      ),
                              }
                            : {}),
                        roundtable: independent || input.activeRoles ? {} : prior,
                        consultations: independent ? [] : consultations
                            .filter(
                                (c) =>
                                    role === "lead" ||
                                    c.colleague === role ||
                                    c.requester === role,
                            )
                            .slice(-6),
                        sharedProposals: independent ? [] : [...proposals.values()],
                        ...(!independent && opportunityScan ? { opportunityScan } : {}),
                        ...(requiresPortfolio ? { portfolioWork: {
                            recorded: missingPortfolio().length === 0,
                            missingHoldingInstrumentIds: missingPortfolio(),
                            previousDecision: note ?? null,
                            instruction: "Record concise hold/cash/rotation assessments for the listed holdings, prioritizing consequential changes; do not repeat recorded holdings. Supply forwardCase: marginal advantage over cash, why evidence outweighs the strongest objection and payoff sensitivity, why the mechanism fits the remaining original time, and its vulnerable assumption. Use checked live-versus-close relations; cite priceEvidenceId plus priceClaims for numerical assertions. Unknown probabilities stay unknown. Holding, cash and unresolved remain valid; a surviving stop or deadline alone is not an investment case. With no credible replacement mark rotation unavailable. On synthesis 1 finish from existing evidence without repeated orders or unchanged reads. Explain any omitted holdings. No trade quota or execution gate; urgent protection comes first.",
                        } } : {}),
                        mandatoryHypothesisTest: requiresReplay ? {
                            instruction: "If an evidence-followup trigger nominates an instrument and question, resolve that specific gap first using its source-shift evidence; do not substitute unrelated discovery. Otherwise use research_landscape, research_backlog and backtest_catalog. Choose a defensible under-tested family/direction from researchLanes; a failed current entry is not grounds to stop historical research. Then test a shortlist mechanism with backtest_strategy engine=candles, source=venue_candles, 30-90 days at 1h (or finer recent 15m), fixed rules/costs and proposalKey. Depth replay requires at least two additionalWindows. A backtest_status read alone is not new research progress; resolve the finding or submit a materially expanded experiment. Or resolve a genuinely changed applicable result; do not use an unchanged administrative disposition to consume every research review. For promising sparse evidence, start_prospective_test registers real frozen-rule forward observation. Do not demand future trade outcomes from the price-only setup_outcomes tool. Queue and return; completion reviews it. Scenario calculations alone do not meet this task. If coverage is unusable, cite the observed catalog and exact gap. No live action is authorized.",
                            replayUsed: completedResearchTools.has("backtest_strategy") || completedResearchTools.has("resolve_research_idea"),
                        } : undefined,
                        researchWork: executionReview ? undefined : {
                            remainingAutomaticAssignments: Math.max(
                                0,
                                2 - automaticResearchCalls,
                            ),
                            synthesis,
                            instruction: synthesis
                                ? "Specialist findings are committed. Incorporate them, classify unresolved work as a specific external dependency or close it, and finish the decision. Do not repeat the same research."
                                : "Ready proposal tasks may trigger up to two targeted assignments and one further lead synthesis.",
                        },
                        historicalProposalReviews:
                            independent ? [] : input.historicalReviews ?? [],
                        ...(assignedProposal && !independent ? { assignedProposal } : {}),
                        workflow: "selective_collaboration",
                        ...(question ? { researchQuestion: question } : {}),
                        role,
                        mandateVersion: ROLE_VERSION,
                        mode: input.mode,
                    }),
                });
                note = decodeNote(result);
                if (synthesis === 0 && ((requiresComparison && !comparisonRecorded) || (requiresPortfolio && missingPortfolio().length > 0)) &&
                    !usedTools.has("work_order") && !usedTools.has("recover_missed_fill")) continue;
                if (synthesis === 0 && requiresReplay && !completedResearchTools.has("backtest_strategy") && !completedResearchTools.has("resolve_research_idea")) continue;
                if (synthesis === 0 && (await resolveReadyResearch())) continue;
                break;
            }
            if (!note) throw new Error("No completed desk assessment");
            if (requiresReplay && !completedResearchTools.has("backtest_strategy") && !completedResearchTools.has("resolve_research_idea"))
                note.summary = "Historical hypothesis test remains incomplete. " + note.summary;
            if (requiresComparison && !comparisonRecorded)
                note.summary = "Candidate comparison not recorded. " + note.summary;
            if (requiresPortfolio && missingPortfolio().length > 0)
                note.summary = "Portfolio alternatives not recorded for " + missingPortfolio().join(", ") + ". " + note.summary;
            if (controller.signal.aborted)
                throw new Error("Desk shift cancelled");
            if (question && requester) {
                const entry: DeskConsultation = {
                    requester,
                    ...(independent && { independent }),
                    colleague: role,
                    question,
                    note,
                    toolsUsed: [...usedTools],
                    ...(assignedProposal
                        ? {
                              proposalKey: assignedProposal.key,
                              proposalRevision: assignedProposal.revision,
                          }
                        : {}),
                };
                await input.recordConsult?.(entry);
                consultations.push(entry);
            } else {
                await input.save(role, note);
                notes[role] = note;
            }
            await report({
                ...event,
                phase: "completed",
                endedAt: new Date().toISOString(),
            });
            return note;
        } catch (error) {
            await report({
                ...event,
                phase: controller.signal.aborted ? "cancelled" : "failed",
                endedAt: new Date().toISOString(),
                error:
                    error instanceof Error
                        ? error.message.slice(0, 350)
                        : "Analyst turn failed",
            });
            throw error;
        }
    };

    try {
        // Event owners can originate ideas independently. The lead selectively requests
        // further research/execution/risk work instead of an automatic five-role review.
        const waves: DeskRole[][] = input.activeRoles
            ? [
                  input.activeRoles.filter((r) => r !== "lead"),
                  input.activeRoles.includes("lead") ? ["lead"] : [],
              ]
            : [openingSpecialists(input.brief), ["lead"]];
        for (const wave of waves) {
            const prior = { ...notes };
            const tasks = wave
                .filter(
                    (role) =>
                        !notes[role] &&
                        (!input.activeRoles ||
                            input.activeRoles.includes(role)),
                )
                .map(async (role) => {
                    try {
                        await runRole(role, prior);
                    } catch (error) {
                        controller.abort();
                        throw error;
                    }
                });
            const results = await Promise.allSettled(tasks);
            const failure = results.find(
                (r): r is PromiseRejectedResult => r.status === "rejected",
            );
            if (failure) throw failure.reason;
        }
        if (controller.signal.aborted) throw new Error("Desk shift cancelled");
        return notes;
    } finally {
        controller.abort();
        input.signal?.removeEventListener("abort", abort);
    }
}
