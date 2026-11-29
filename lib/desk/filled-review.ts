import type { DeskBook, DeskShift, PrismaClient } from "@prisma/client";
import type { CandidateComparison } from "./candidate-comparison";
import { opportunityCandidateIds, type ReviewTrigger } from "./review-admission";
import type { DeskTool } from "./runtime";

/** Reuse the saved discovery decision only after matching this shift's execution receipts. */
export async function recoverFilledReview(db: Pick<PrismaClient, "deskRecord" | "deskIntent" | "deskCashFlow">,
    book: DeskBook, shift: DeskShift, triggers: ReviewTrigger[]) {
    if (shift.mode !== "live" || shift.bookId !== book.id || shift.version !== book.version ||
        !triggers.length || triggers.some(t => !["opportunity_scan", "scheduled"].includes(t.kind) || (t.priority ?? 0) >= 10)) return null;
    const admitted = new Set(triggers.flatMap(opportunityCandidateIds));
    if (!admitted.size && triggers.some(t => t.kind === "opportunity_scan")) return null;
    const receipt = await db.deskRecord.findFirst({ where: { bookId: book.id, shiftId: shift.id, role: "lead",
        kind: "candidate_comparison", key: `candidate-comparison:${shift.id}:lead` }, select: { key: true, createdAt: true, dataJson: true } });
    if (!receipt) return null;
    const comparison = JSON.parse(receipt.dataJson) as Partial<CandidateComparison> & { mode?: string };
    if (comparison.mode !== "live" || !Array.isArray(comparison.candidates)) return null;
    const covered = new Set(comparison.candidates.filter(c => c.stage === "investigated" || c.stage === "screen_only").map(c => c.instrumentId));
    if (!covered.size || [...admitted].some(id => !covered.has(id))) return null;

    const orders = await db.deskIntent.findMany({ where: { bookId: book.id, policyVersion: book.version,
        OR: [{ intentKey: { startsWith: shift.id + ":" } }, { intentKey: { startsWith: "delegated:" + shift.id + ":" } }] },
        select: { id: true, instrumentId: true, state: true, side: true, quantity: true, filledQty: true, limitPrice: true, reason: true, reservedUsd: true, requestJson: true } });
    if (!orders.length) return null;
    const fills = await db.deskCashFlow.findMany({ where: { bookId: book.id, kind: "fill",
        intentId: { in: orders.map(o => o.id) }, quantity: { not: 0 } }, orderBy: { occurredAt: "asc" },
        select: { intentId: true, instrumentId: true, quantity: true, price: true, feeUsd: true, occurredAt: true } });
    const zeroFill = fills.length === 0;
    if (zeroFill && !orders.every(o => ["terminal", "rejected"].includes(o.state) && o.filledQty === 0 && o.reservedUsd === 0)) return null;
    const scheduled = triggers.some(t => t.kind === "scheduled");
    if (fills.length && scheduled) return null;
    const receipts = orders.map(({ requestJson, reservedUsd, ...order }) => {
        const request = JSON.parse(requestJson);
        return { ...order, proposalKey: request.proposalKey ?? null, entryExpiresAt: request.entryExpiresAt ?? null };
    });
    return {
        comparisonKey: receipt.key, recordedAt: receipt.createdAt, preferredInstrumentId: comparison.preferredInstrumentId,
        relativeReason: comparison.relativeReason,
        investigated: comparison.candidates.filter(c => c.stage === "investigated").map(c => c.instrumentId),
        screened: comparison.candidates.filter(c => c.stage === "screen_only").map(c => c.instrumentId),
        orders: receipts, fills, zeroFill, scheduled,
    };
}
export type FilledReview = NonNullable<Awaited<ReturnType<typeof recoverFilledReview>>>;

export function filledReviewTools(tools: DeskTool[], heldIds: string[]) {
    return tools.filter(t => !["screen_markets", "record_candidate_comparison"].includes(t.name) &&
        (t.name !== "market_overview" || heldIds.length > 0)).map(tool => {
        if (tool.name !== "market_overview") return tool;
        return { ...tool,
            description: "Refresh these owned positions. The saved comparison covers the original candidate slate.",
            inputSchema: { ...tool.inputSchema, allOf: [{ type: "object", properties: {
                instrumentIds: { type: "array", items: { type: "string", enum: heldIds } },
            } }] },
            run: (args: Record<string, unknown>, ctx: Parameters<DeskTool["run"]>[1]) => {
                if (!Array.isArray(args.instrumentIds) || args.instrumentIds.some(id => !heldIds.includes(id)))
                    throw new Error("The candidate comparison is complete. Request only owned instruments in this batch.");
                return tool.run(args, ctx);
            },
        };
    });
}
