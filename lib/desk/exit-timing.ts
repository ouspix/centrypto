import type { Prisma } from "@prisma/client";
import { SHOCK_POLICY_KEY } from "./shared-shock";

/** Attribute actual closing fills, including a protective stop winning a race
 * with the lead. Tool previews and formal decisions use separate clocks. */
export async function recordExitTiming(tx: Prisma.TransactionClient, fill: {
    bookId: string; instrumentId: string; venueKey: string; intentId: string; since: Date;
    filledAt: Date; quantity: number; price: number; feeUsd: number; protection: boolean;
}) {
    const { bookId, instrumentId, filledAt } = fill;
    const policy = await tx.deskRecord.findUnique({ where: { bookId_key: { bookId, key: SHOCK_POLICY_KEY } } });
    if (policy?.kind !== "market_shock_policy" || policy.role !== "operator" || filledAt < policy.createdAt) return;
    const rows = await tx.deskRecord.findMany({ where: {
        bookId, role: "lead", createdAt: { gte: fill.since, lte: filledAt }, AND: [
            { dataJson: { contains: JSON.stringify(instrumentId) } },
            { OR: [{ kind: "portfolio_comparison" }, ...["preview_order", "record_portfolio_comparison", "record_candidate_comparison"]
                .map(name => ({ kind:"tool", dataJson:{ contains:'"name":' + JSON.stringify(name) } }))] },
        ],
    }, select: { id:true, kind:true, shiftId:true, dataJson:true, createdAt:true }, orderBy: [{createdAt:"asc"},{id:"asc"}] });
    const toolCalls = rows.filter(r => r.kind === "tool" && r.shiftId);
    const live = toolCalls.length ? await tx.deskShift.findMany({where:{bookId, mode:"live",
        id:{in:[...new Set(toolCalls.map(r=>r.shiftId!))]}}, select:{id:true}}) : [];
    const shifts = new Set(live.map(s => s.id));
    const decisions = [], exitPreviews = [], declaredExits = [];
    for (const row of rows) {
        let data;
        try { data = JSON.parse(row.dataJson); } catch { continue; }
        const clock = { recordId:row.id, at:row.createdAt, msToFill:+filledAt - +row.createdAt };
        if (row.kind === "portfolio_comparison" && data.mode === "live" && data.holdingInstrumentId === instrumentId &&
            ["exit_to_cash", "rotate"].includes(data.choice)) decisions.push({...clock, choice:data.choice});
        if (!row.shiftId || !shifts.has(row.shiftId)) continue;
        // The formal summary is first-write-wins for each holding and shift. Preserve later
        // declarations as a separate clock, even if they superseded an earlier hold.
        const choice = data.name === "record_portfolio_comparison" ? data.args
            : data.name === "record_candidate_comparison" ? data.args?.portfolioChoice : null;
        if (choice?.holdingInstrumentId === instrumentId && ["exit_to_cash", "rotate"].includes(choice.choice))
            declaredExits.push({...clock, choice:choice.choice});
        if (data.name === "preview_order" && data.args?.instrumentId === instrumentId &&
            data.args.reduceOnly === true && data.args.side === (fill.quantity < 0 ? "sell" : "buy")) exitPreviews.push(clock);
    }
    const key = "exit-timing:" + fill.venueKey;
    const dataJson = JSON.stringify({ ...fill, decisions, firstDecisionToFillMs:decisions[0]?.msToFill ?? null,
        declaredExits, firstDeclaredExitToFillMs:declaredExits[0]?.msToFill ?? null,
        firstPreviewToFillMs:exitPreviews[0]?.msToFill ?? null, previews:exitPreviews });
    await tx.deskRecord.upsert({ where:{bookId_key:{bookId,key}}, update:{},
        create:{bookId,key,kind:"exit_timing",role:"host",dataJson} });
}
