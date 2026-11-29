import "server-only";
import { captureReviewContext } from "./market-context";
import { createHash } from "node:crypto";
import type { DeskBook, DeskShift } from "@prisma/client";
import { prisma } from "@/lib/db";
import { record, queueWake } from "./books";
import { journalTransaction } from "./journal";
import { discoveryStateKey, syncDiscoveryReviews } from "./review-memory";
import { discoveryFreshnessMs, discoveryInstrumentCooldownMs, materialDiscoveryChanges, type DiscoveryState } from "./discovery-queue";
import { freshPerpBooks, instrument, publicQuote } from "./market";
import { bandLiquidity } from "./liquidity";
import { parseDeskMandate } from "./mandate";
import type { DeskL2 } from "./execution-types";
import { freshBookTime, LIVE_ORDER_STATES } from "./execution-risk";
import { newsExposure } from "./news-exposure";
import { captureDeskPacket } from "./decision-packet";
import { portfolioContext } from "./portfolio-context";
import { deskTriageModel } from "./token-usage";
import { codexDeskTransport, type DeskTransport } from "./runtime";
import { compactTriageCandidate, reviewTriageEnabled, decodeTriage, isLeadDepthRecovery, isOpportunityTrigger, opportunityCandidateIds, scopeOpportunityTrigger, reusableTriage, triageInstructions, triageLimits, triageSchema,
    type DepthSides, type TradeSide, type ReviewDepth, type ReviewTrigger, type TriageCandidate, type TriageCheckpoint, type TriageVerdict } from "./review-admission";

type TriageState = { model?: string; nextAt: number; failures: number; decisions: Record<string, TriageCheckpoint> };


/** Split mandatory work from unrelated discovery without waiting on the model or
 * venue. Original wake evidence/deadlines are retained; retries reuse one wake.
 */
async function requiredReview(book: DeskBook, shift: DeskShift, signal: AbortSignal, opening: any,
    mandatory: ReviewTrigger[], opportunities: ReviewTrigger[], requiredIds: Set<string>) {
    const directWatches = mandatory.filter(isLeadDepthRecovery);
    const watchedIds = new Set(directWatches.map(t => t.payload.instrumentId));
    const deferredIds = new Set(opportunities.flatMap(opportunityCandidateIds).filter(id => !requiredIds.has(id) && !watchedIds.has(id)));
    const scoped = opportunities.flatMap(t => { const scoped = scopeOpportunityTrigger(t, requiredIds); return scoped ? [scoped] : []; });
    const next = { ...opening, triggers: [...mandatory, ...scoped], admission: {
        requiredWorkOnly: true, requiredInstrumentIds: [...new Set([...requiredIds, ...watchedIds])], deferredInstrumentIds: [...deferredIds],
        directWatchIds: directWatches.map(t => t.payload.watchId),
        candidates: [], cheapChecks: [], modelCalled: false, failure: null,
        instruction: directWatches.length
            ? "Handle fills and protection first. Reassess the named watch using its timestamped depth evidence, latest observation and original deadline. Check current economics and use a fresh preview for any proposed order. Keep this review focused on the triggered work."
            : "Handle the required events and existing exposure now. Unrelated opportunity candidates are queued separately for admission. Do not refill this review with a fresh market screen or discretionary new-entry comparisons. This does not restrict protective actions, event-specific investigation or explicit operator instructions.",
    } };
    await journalTransaction(prisma, book, shift, signal, async tx => {
        for (const t of opportunities) {
            const deferred = scopeOpportunityTrigger(t, deferredIds);
            if (!deferred) continue;
            const source = await tx.deskWake.findFirst({ where: { id: t.id, bookId: book.id, version: book.version } });
            if (!source || (source.expiresAt && +source.expiresAt <= Date.now())) continue;
            const rootId = t.payload.admissionSourceWakeId ?? source.id;
            const payload = { ...deferred.payload, admissionSourceWakeId: rootId };
            const dueAt = new Date(Date.now() + 5000);
            if (source.key === `candidate-admission:${rootId}`) {
                await tx.deskWake.updateMany({ where: { id: source.id, shiftId: shift.id },
                    data: { shiftId: null, dueAt, payload: JSON.stringify(payload) } });
            } else {
                await queueWake(tx, book, `candidate-admission:${rootId}`, source.kind, "live", payload,
                    Math.min(source.priority, 6), dueAt, source.expiresAt);
            }
        }
        await tx.deskShift.updateMany({ where: { id: shift.id, lease: shift.lease, status: "running" }, data: { briefJson: JSON.stringify(next) } });
        await record(tx, book.id, shift.id, `review-admission:${shift.id}`, "review_admission", "host", {
            ...next.admission, accepted: [], decision: "required_review", at: new Date().toISOString(),
        });
    });
    return { review: true, opening: next };
}

async function liquidity(book: DeskBook, id: string, checkedSides: DepthSides, batch?: Map<string, DeskL2>): Promise<ReviewDepth> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        return await Promise.race([
            (async () => {
                let snapshot = batch?.get(id);
                if (!snapshot) {
                    const item = await instrument(book.isTestnet, id);
                    if (item.kind !== "perp" || item.quote !== "USDC") throw new Error("Not a native USDC perp");
                    const q = await publicQuote(item, book.isTestnet, true);
                    snapshot = { time: q.time, levels: [q.bids, q.asks] };
                }
                if (!snapshot) throw new Error("Book unavailable");
                const band = bandLiquidity(snapshot, parseDeskMandate(book.mandateJson), 1);
                const sides = checkedSides === "bids" ? [band.bids] : checkedSides === "asks" ? [band.asks] : [band.bids, band.asks];
                const sufficient = checkedSides === "both" ? sides.every(s => s.status === "sufficient") : sides.some(s => s.status === "sufficient");
                const insufficient = checkedSides === "both" ? sides.some(s => s.status === "insufficient") : sides.every(s => s.status === "insufficient");
                const status: ReviewDepth["status"] = sufficient ? "sufficient" : insufficient ? "insufficient" : "unavailable";
                return { status, checkedSides, at: snapshot.time, bidUsd: band.bids.observedDepthUsd!, askUsd: band.asks.observedDepthUsd!,
                    bidStatus: band.bids.status, askStatus: band.asks.status };
            })(),
            new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error("Liquidity preflight timeout")), 8000); }),
        ]);
    } catch { return { status: "unavailable", checkedSides, at: Date.now() }; }
    finally { clearTimeout(timer); }
}

async function batchBooks(book: DeskBook, ids: string[], signal: AbortSignal) {
    if (ids.length <= 4) return undefined;
    try { return await freshPerpBooks(book.isTestnet, ids, signal); }
    catch { signal.throwIfAborted(); return undefined; }
}

// Split only to fit transport budgets. Each group's decisions go straight to
// the worker; there is no cross-group ranking or elimination round.
function triageGroups(pool: TriageCandidate[], context: object) {
    const groups: TriageCandidate[][] = [];
    let group: TriageCandidate[] = [];
    const fixed = JSON.stringify({ ...context, candidates: [] }).length + triageInstructions.length;
    let size = fixed;
    for (const c of pool) {
        const chars = JSON.stringify(compactTriageCandidate(c)).length + 1;
        if (fixed + chars > triageLimits.inputCharacters) throw new Error("Candidate exceeds triage input budget");
        if (group.length >= 100 || size + chars > triageLimits.inputCharacters) {
            groups.push(group);
            group = [];
            size = fixed;
        }
        group.push(c);
        size += chars;
    }
    if (group.length) groups.push(group);
    return groups;
}

/** Runs before loading full desk context. It cannot submit orders and shares the
 * shift's revocable lease and urgent-event cancellation, while execution runs independently. */
export async function admitReview(book: DeskBook, shift: DeskShift, signal: AbortSignal,
    transport: DeskTransport = codexDeskTransport): Promise<{ review: boolean; opening: any }> {
    const opening = JSON.parse(shift.briefJson);
    let triggers: ReviewTrigger[] = opening.triggers ?? [];
    const bypass = { review: true, opening };
    const triageEnabled = reviewTriageEnabled();
    const scannerIds = new Set(triggers.filter(t => t.kind === "opportunity_scan" && isOpportunityTrigger(t)).flatMap(opportunityCandidateIds));
    const recoveries = triggers.filter(isLeadDepthRecovery);
    if (shift.mode !== "live" || book.kind !== "directional" || !triggers.length ||
        (!triageEnabled && !scannerIds.size && !recoveries.length)) return bypass;
    // Recovery of an already-started full review keeps its existing safety semantics.
    if (await prisma.deskRecord.count({ where: { bookId: book.id, shiftId: shift.id, kind: { in: ["note", "dispatch"] } } })) return bypass;
    if (recoveries.length) {
        // A recovery can wait behind an active review. A retired, expired or superseded
        // watch cannot start a new one, even if an older wake survived a restart.
        const watches = await prisma.deskWatch.findMany({ where: { bookId: book.id, mode: "live", kind: "pass",
            key: { startsWith: `routine:lead:${book.version}:live:` }, instrumentId: { in: recoveries.map(t => t.payload.instrumentId) } },
            distinct: ["instrumentId"], orderBy: [{ createdAt: "desc" }, { id: "desc" }] });
        const active = new Map(watches.map(w => [w.id, w]));
        triggers = triggers.filter(t => {
            if (!isLeadDepthRecovery(t)) return true;
            const watch = active.get(t.payload.watchId);
            if (!watch || watch.instrumentId !== t.payload.instrumentId || watch.status !== "open" || +watch.deadline <= Date.now()) return false;
            const outcome = JSON.parse(watch.outcomeJson ?? "{}");
            return !outcome.monitoringDisabled && outcome.revisitWhen === t.payload.revisitWhen;
        });
        if (!triggers.length) return { review: false, opening: { ...opening, triggers } };
    }
    const mandatory = triggers.filter(t => !isOpportunityTrigger(t));
    const scheduled = mandatory.filter(t => t.kind === "scheduled" && (t.priority ?? 0) < 10);
    const immediate = mandatory.filter(t => !scheduled.includes(t));
    const opportunities = triggers.filter(isOpportunityTrigger);
    const nominees = opportunities.flatMap(t => t.kind === "opportunity_scan" ? t.payload.comparisonBrief?.candidates ?? [] :
        t.kind === "market_move" ? t.payload.moves.map((m: { instrumentId: string }) => ({ ...m, nominatedFrom: "market_move" })) :
            t.kind === "watch" ? [{ instrumentId: t.payload.instrumentId, nominatedFrom: "depth_recovery" }] : []);
    const unique = [...new Map<string, any>(nominees.map((c: any) => [c.instrumentId, c])).values()];
    const ids = unique.map(c => c.instrumentId);
    const [inventory, pending] = await Promise.all([
        prisma.deskInventory.findMany({ where: { bookId: book.id, instrumentId: { in: ids }, OR: [{ quantity: { not: 0 } }, { suspended: true }] }, select: { instrumentId: true } }),
        prisma.deskIntent.findMany({ where: { bookId: book.id, instrumentId: { in: ids }, OR: [{ reservedUsd: { gt: 0 } }, { state: { in: LIVE_ORDER_STATES } }] }, select: { instrumentId: true } }),
    ]);
    const requiredIds = new Set([...inventory, ...pending].map(r => r.instrumentId));
    // Mandatory work never waits on an exposure HTTP request or triage. Unknown
    // market exposure still gets its original full review, scoped to those moves.
    if (!mandatory.length && opportunities.some(t => t.kind === "market_move")) {
        const exposure = await newsExposure(book);
        for (const t of opportunities.filter(t => t.kind === "market_move"))
            for (const id of opportunityCandidateIds(t))
                if (exposure.coverage.needsReconciliation || exposure.heldIds.includes(id)) requiredIds.add(id);
    }
    if (immediate.length || (requiredIds.size && (!scheduled.length || opportunities.some(t => t.kind !== "opportunity_scan"))))
        return requiredReview(book, shift, signal, opening, mandatory, opportunities, requiredIds);
    // Ordinary scheduled portfolio work can share its review with admitted discovery.
    // Never defer it into a second five-second wake or make urgent work wait for triage.
    if (scheduled.length && !opportunities.length) return requiredReview(book, shift, signal, opening, scheduled, [], requiredIds);
    await journalTransaction(prisma, book, shift, signal, tx => syncDiscoveryReviews(tx, book));
    const stored = await prisma.deskRecord.findUnique({ where: { bookId_key: discoveryStateKey(book) } });
    const scan: DiscoveryState | null = stored ? JSON.parse(stored.dataJson) : null;
    const now = Date.now();
    const watches = await prisma.deskWatch.findMany({ where: { bookId: book.id, instrumentId: { in: ids }, mode: "live",
        kind: "pass", status: "open", deadline: { gt: new Date(now) }, key: { startsWith: `routine:lead:${book.version}:live:` },
    }, orderBy: { createdAt: "desc" } });
    const depthWatch = new Map<string, boolean>();
    for (const w of watches) if (!depthWatch.has(w.instrumentId!)) {
        const data = JSON.parse(w.outcomeJson ?? "{}");
        depthWatch.set(w.instrumentId!, !data.monitoringDisabled &&
            (["both_depth", "bid_depth", "ask_depth"].includes(data.revisitWhen) || !!data.depthBlockedAt));
    }
    const cheap: Array<{ instrumentId: string; reason: string }> = [];
    const candidates: TriageCandidate[] = [];
    const entryDepthChecks: Record<string, ReviewDepth> = {};
    const preflightBooks = await batchBooks(book, ids.filter(id => !requiredIds.has(id)), signal);
    async function assess(n: typeof unique[number]): Promise<TriageCandidate | undefined> {
        const id = n.instrumentId, previous = scan?.reviews[id] ?? null;
        // The scheduled portfolio assessment already owns these holdings. Triage
        // only the unrelated new candidates, without creating a second review.
        if (requiredIds.has(id)) return;
        if (!id.startsWith(book.isTestnet ? "testnet:perp:" : "mainnet:perp:")) {
            cheap.push({ instrumentId: id, reason: "Outside the native perpetual discovery universe" }); return;
        }
        const recovery = opportunities.some(t => t.kind === "watch" && t.payload.instrumentId === id);
        if (!recovery && previous && now - previous.reviewedAt < discoveryInstrumentCooldownMs) {
            cheap.push({ instrumentId: id, reason: "Already investigated within the shared ten-minute cooldown" }); return;
        }
        const row = scan?.candidates[id]?.observation;
        const current = row && now - row.observedAt <= discoveryFreshnessMs ? row : null;
        if (n.nominatedFrom !== "market_move" && !recovery && !current) {
            cheap.push({ instrumentId: id, reason: "Discovery evidence is no longer fresh" }); return;
        }
        const scanner = scannerIds.has(id);
        const needsDepth = triageEnabled || scanner || depthWatch.get(id) || recovery;
        const side = current?.setup === undefined ? n.setup?.side : current.setup?.side;
        const entrySides = side === "long" ? "asks" : side === "short" ? "bids" : "either";
        const checkedSides = recovery || (!scanner && depthWatch.get(id)) ? "both" : !triageEnabled && scanner ? entrySides : "either";
        const check = needsDepth ? await liquidity(book, id, checkedSides, preflightBooks) : undefined;
        signal.throwIfAborted();
        if ((scanner || triageEnabled) && check) {
            entryDepthChecks[id] = check;
            if (check.status !== "sufficient") {
                cheap.push({ instrumentId: id, reason: check.status === "insufficient" ? "Entry depth below mandate" : "Entry depth unconfirmed" });
                return;
            }
        }
        if (check?.status === "insufficient" || (recovery && check?.status !== "sufficient")) {
            cheap.push({ instrumentId: id, reason: check?.status === "insufficient" ? "Fresh complete liquidity still fails entry or exit depth" : "Liquidity recovery is unconfirmed" }); return;
        }
        const eligibleSides: TradeSide[] = [];
        if (check?.askStatus === "sufficient") eligibleSides.push("long");
        if (check?.bidStatus === "sufficient") eligibleSides.push("short");
        return { instrumentId: id, nomination: n.nominatedFrom ?? "market_change", changes: n.changes ??
            (Number.isFinite(n.move) ? [{ field: "fiveMinuteMove", before: n.previous, after: n.mid, fraction: n.move }] : []),
            current: current ? { observedAt: current.observedAt, price: current.price, setup: current.setup, return1hBps: current.return1hBps,
                return4hBps: current.return4hBps, oiChange1hPct: current.oiChange1hPct, fundingHourly: current.fundingHourly } : null,
            previous, eligibleSides };
    }
    // Keep venue traffic bounded and check cancellation between groups during large scans.
    const parallel = 4;
    for (let i = 0; i < unique.length; i += parallel) {
        signal.throwIfAborted();
        const group = await Promise.all(unique.slice(i, i + parallel).map(assess));
        for (const c of group) if (c) candidates.push(c);
    }
    const portfolio = await portfolioContext(prisma, book, now, false);
    // Admission reuse must not carry a full-book objection through an exit (or
    // a flat-book approval through a fill). Clocks alone do not invalidate it.
    const portfolioFingerprint = createHash("sha256").update(JSON.stringify({ capacity: portfolio.capacity,
        reconciled: portfolio.reconciledRecently, holdings: portfolio.holdings.map(p => ({ instrumentId: p.instrumentId, quantity: p.quantity,
            stopPrice: p.stopPrice, originalExitDeadline: p.originalExitDeadline })).sort((a, b) => a.instrumentId.localeCompare(b.instrumentId)) })).digest("hex");
    const key = { bookId: book.id, key: `review-triage-state:${book.version}` };
    const saved = await prisma.deskRecord.findUnique({ where: { bookId_key: key } });
    const state: TriageState = saved ? JSON.parse(saved.dataJson) : { nextAt: 0, failures: 0, decisions: {} };
    if (state.model !== deskTriageModel) {
        state.decisions = {};
        state.model = deskTriageModel;
    }
    const verdicts: TriageVerdict[] = [];
    const fresh = candidates.filter(c => {
        if (!triageEnabled) return false;
        const cached = state.decisions[c.instrumentId];
        if (cached?.portfolioFingerprint !== portfolioFingerprint || !reusableTriage(cached, c, now)) return true;
        verdicts.push(cached); return false;
    });
    const modelInputIds: string[] = [];
    let failure: string | null = null, modelCalled = false;
    if (fresh.length && now >= state.nextAt) {
        // Reserve before inference. Restarts cannot silently buy another triage turn.
        state.nextAt = now + triageLimits.intervalMs;
        await journalTransaction(prisma, book, shift, signal, tx => tx.deskRecord.upsert({ where: { bookId_key: key },
            create: { ...key, kind: "review_triage_state", role: "host", dataJson: JSON.stringify(state) },
            update: { dataJson: JSON.stringify(state) } }));
        try {
            const marketContext = await captureReviewContext(book, shift, scan?.snapshotId ?? undefined).catch(() => null);
            signal.throwIfAborted();
            const context = { asOf: new Date(now).toISOString(), portfolio: { capacity: portfolio.capacity },
                marketContext: marketContext?.summary };
            for (const group of triageGroups(fresh, context)) {
                signal.throwIfAborted();
                const input = JSON.stringify({ ...context, candidates: group.map(compactTriageCandidate) });
                modelInputIds.push(...group.map(c => c.instrumentId));
                modelCalled = true;
                const text = await transport({ role: "lead", shiftId: shift.id, meter: { kind: "triage", bookId: book.id },
                    capture: p => captureDeskPacket(prisma, book.id, shift.id, p),
                    effort: "low", tools: [], signal, instructions: triageInstructions, input, schema: triageSchema,
                    budget: { inputCharacters: triageLimits.inputCharacters, outputTokens: 800 + 200 * group.length,
                        wallMs: Math.min(180_000, 30_000 + 1500 * group.length) } });
                const decisions = decodeTriage(text, group);
                verdicts.push(...decisions);
                const picked = new Map(decisions.map(v => [v.instrumentId, v]));
                for (const c of group) {
                    const verdict = picked.get(c.instrumentId) ?? { instrumentId: c.instrumentId, decision: "monitor" as const, side: null,
                        reason: "Omitted from Luna's review list" };
                    state.decisions[c.instrumentId] = { ...verdict, at: Date.now(), reviewedAt: c.previous?.reviewedAt ?? 0,
                        summaryAt: c.previous?.summaryAt, observed: c.current, eligibleSides: c.eligibleSides, portfolioFingerprint };
                }
            }
            state.failures = 0;
        } catch (error) {
            signal.throwIfAborted();
            failure = error instanceof Error ? error.message.slice(0, 200) : "Triage unavailable";
            state.failures = Math.min(state.failures + 1, 3);
            state.nextAt = Date.now() + triageLimits.intervalMs * 2 ** state.failures;
        }
    } else for (const c of fresh) cheap.push({ instrumentId: c.instrumentId, reason: "Shared triage budget cooling down" });
    const accepted = new Set([...requiredIds, ...(!triageEnabled ? candidates.map(c => c.instrumentId) : [])]);
    const handoffDepthChecks: Record<string, { side: TradeSide; depth: ReviewDepth }> = {};
    const watchIds = new Set(triggers.filter(t => t.kind === "watch").map(t => t.payload.instrumentId));
    // The batch can take a minute. Require the proposed side to pass in the evidence
    // Luna saw and confirm it again on a fresh book just before handing it to the lead.
    const pickedIds = verdicts.filter(v => v.decision === "review").map(v => v.instrumentId);
    const handoffBooks = await batchBooks(book, pickedIds, signal);
    await Promise.all(verdicts.map(async v => {
        if (v.decision !== "review") return;
        const id = v.instrumentId;
        const sides = v.side === "long" ? "asks" : "bids";
        const statusKey = v.side === "long" ? "askStatus" : "bidStatus";
        if (entryDepthChecks[id]?.[statusKey] !== "sufficient") {
            cheap.push({ instrumentId: id, reason: `Proposed ${v.side} failed ${sides} depth at preflight` });
            return;
        }
        const depth = await liquidity(book, id, watchIds.has(id) ? "both" : sides, handoffBooks);
        handoffDepthChecks[id] = { side: v.side, depth };
        if (depth.status === "sufficient" && depth[statusKey] === "sufficient") accepted.add(id);
        else cheap.push({ instrumentId: id, reason: `Proposed ${v.side} failed the ${depth.checkedSides} depth check at handoff` });
    }));
    signal.throwIfAborted();
    if (!triageEnabled) for (const id of watchIds) {
        if (accepted.has(id) && (await liquidity(book, id, "both")).status !== "sufficient") {
            accepted.delete(id);
            cheap.push({ instrumentId: id, reason: "Liquidity recovery did not survive triage" });
        }
    }
    const latestRecord = accepted.size ? await prisma.deskRecord.findUnique({ where: { bookId_key: discoveryStateKey(book) } }) : null;
    const latest: DiscoveryState | null = latestRecord ? JSON.parse(latestRecord.dataJson) : null;
    for (const c of candidates.filter(c => accepted.has(c.instrumentId) && c.nomination !== "market_move" && c.nomination !== "depth_recovery")) {
        const point = latest?.candidates[c.instrumentId]?.observation;
        if (!point || Date.now() - point.observedAt > discoveryFreshnessMs ||
            (c.current && (materialDiscoveryChanges(c.current, point).length ||
                (c.current.price && Math.abs(point.price / c.current.price - 1) >= .01)))) {
            accepted.delete(c.instrumentId);
            cheap.push({ instrumentId: c.instrumentId, reason: "Discovery evidence expired or changed materially during triage" });
        }
    }
    const handoffAt = Date.now();
    for (const [id, check] of Object.entries(handoffDepthChecks)) {
        if (accepted.has(id) && !freshBookTime(check.depth.at, handoffAt)) {
            accepted.delete(id);
            cheap.push({ instrumentId: id, reason: `Proposed ${check.side} entry depth expired before handoff` });
        }
    }
    const leadVerdicts = verdicts.filter(v => v.decision === "review" && accepted.has(v.instrumentId));
    function entryEvidence(id: string) {
        const initial = entryDepthChecks[id];
        const handoff = handoffDepthChecks[id];
        const depth = handoff?.depth ?? initial;
        const eligibleSides: TradeSide[] = [];
        if (initial?.askStatus === "sufficient" && depth?.askStatus === "sufficient") eligibleSides.push("long");
        if (initial?.bidStatus === "sufficient" && depth?.bidStatus === "sufficient") eligibleSides.push("short");
        return { ...(handoff && { side: handoff.side }), eligibleSides, entryDepth: depth };
    }
    const admitted = triggers.flatMap<ReviewTrigger>(t => {
        if (t.kind === "opportunity_scan") {
            const selected = t.payload.comparisonBrief.candidates.filter((c: { instrumentId: string }) => accepted.has(c.instrumentId) &&
                latest?.candidates[c.instrumentId] && Date.now() - latest.candidates[c.instrumentId].observation.observedAt <= discoveryFreshnessMs)
                .map((c: { instrumentId: string }) => {
                    const p = latest!.candidates[c.instrumentId].observation;
                    return { ...c, ...entryEvidence(c.instrumentId), setup: p.setup, observedAt: new Date(p.observedAt).toISOString(), return1hBps: p.return1hBps, return4hBps: p.return4hBps,
                        fundingHourly: p.fundingHourly, oiChange1hPct: p.oiChange1hPct, relativeBtcBps: p.relativeBtcBps };
                });
            return selected.length ? [{ ...t, payload: { ...t.payload, asOf: new Date(latest!.scannedAt).toISOString(),
                evidenceKey: `opportunity-scan:${book.version}:${latest!.scannedAt}`,
                comparisonBrief: { ...t.payload.comparisonBrief, candidates: selected }, triage: leadVerdicts } }] : [];
        }
        if (t.kind === "market_move") {
            const moves = t.payload.moves.filter((c: { instrumentId: string }) => accepted.has(c.instrumentId))
                .map((c: { instrumentId: string }) => ({ ...c, ...entryEvidence(c.instrumentId) }));
            return moves.length ? [{ ...t, payload: { ...t.payload, moves, triage: leadVerdicts } }] : [];
        }
        return t.kind === "watch" && accepted.has(t.payload.instrumentId)
            ? [{ ...t, payload: { ...t.payload, ...entryEvidence(t.payload.instrumentId) } }] : [];
    });
    const review = scheduled.length > 0 || admitted.length > 0;
    const leadDepthChecks = Object.fromEntries(Object.entries(entryDepthChecks).filter(([id]) => accepted.has(id))
        .map(([id, initial]) => [id, handoffDepthChecks[id]?.depth ?? initial]));
    const result = { review, opening: { ...opening, triggers: [...scheduled, ...admitted],
        discoveryScanAt: admitted.some(t => t.kind === "opportunity_scan") ? latest?.scannedAt ?? null : opening.discoveryScanAt,
        admission: { candidates: review ? leadVerdicts : verdicts,
            cheapChecks: review ? [] : cheap, entryDepthChecks: review ? leadDepthChecks : entryDepthChecks,
            modelCalled, failure, scheduledPortfolioReview: scheduled.length > 0,
            requiredWorkOnly: scheduled.length > 0 && admitted.length === 0,
            instruction: [
                scheduled.length && "Complete the scheduled portfolio assessment and admitted candidate questions together. Do not repeat a broad screen or refill the slate with deferred candidates. A failed or empty admission does not cancel portfolio work.",
                leadVerdicts.length && "The nominated side starts the review. If the objection makes a credible trade in the opposite direction, compare that trade with cash on its own evidence and record the conclusion in the candidate objection. eligibleSides describes observed entry depth. Refresh the relevant side before acting.",
            ].filter(Boolean).join(" ") || undefined } } };
    await journalTransaction(prisma, book, shift, signal, async tx => {
        state.decisions = Object.fromEntries(Object.entries(state.decisions).filter(([, v]) => Date.now() - v.at < 86400000));
        await tx.deskRecord.upsert({ where: { bookId_key: key }, create: { ...key, kind: "review_triage_state", role: "host", dataJson: JSON.stringify(state) },
            update: { dataJson: JSON.stringify(state) } });
        await record(tx, book.id, shift.id, `review-admission:${shift.id}`, "review_admission", "host", {
            ...result.opening.admission, candidates: verdicts, cheapChecks: cheap, entryDepthChecks, handoffDepthChecks,
            modelInputIds, accepted: [...accepted], decision: result.review ? "review" : "monitor", at: new Date().toISOString(),
        });
        for (const t of triggers.filter(t => t.kind === "watch" && !accepted.has(t.payload.instrumentId))) {
            const watch = await tx.deskWatch.findFirst({ where: { id: t.payload.watchId, bookId: book.id, kind: "pass", status: "open", deadline: { gt: new Date() } } });
            if (!watch) continue;
            const outcome = JSON.parse(watch.outcomeJson ?? "{}");
            delete outcome.depthReopenedAt;
            outcome.admissionRetryAt = Date.now() + (state.decisions[t.payload.instrumentId]?.decision === "monitor" ? triageLimits.deferMs : 60000);
            await tx.deskWatch.updateMany({ where: { id: watch.id, outcomeJson: watch.outcomeJson }, data: { outcomeJson: JSON.stringify(outcome) } });
        }
        // Wake rows retain the original events. Persist the narrower model brief
        // so recovery and comparison bookkeeping use the evidence actually supplied.
        if (result.review) await tx.deskShift.updateMany({ where: { id: shift.id, lease: shift.lease, status: "running" },
            data: { briefJson: JSON.stringify(result.opening) } });
    });
    return result;
}
