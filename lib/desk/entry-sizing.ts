import { Prisma, type DeskBook } from "@prisma/client";
import { formatSize } from "@nktkas/hyperliquid/utils";
import { prisma } from "@/lib/db";
import { decimalPrice, venuePrice } from "./venue-price";
import { sizeSwingRisk } from "./risk-sizing";
import { marketShockCheck, shockExposure, shockPolicy } from "./shared-shock";
import { pendingOrderExposure } from "./pending-exposure";
import { parseDeskMandate, bookRiskContext, DIRECTIONAL_HOST_LIMITS, LEGACY_SIZING_DEFAULTS } from "./mandate";
import { accountExposure } from "./market";
import { previewDeskEntrySize } from "./execution";
import type { bandLiquidity } from "./liquidity";
import type { DeskInstrument } from "./instruments";
import type { PortfolioQuote } from "./portfolio-choice";

type Args = { side?:unknown; stopPrice?:unknown; limitPrice?:unknown; quantity?:unknown; maxNotionalUsd?:unknown };
type Quote = PortfolioQuote & {liquidity:ReturnType<typeof bandLiquidity>};

export async function swingSize(book: DeskBook, item: DeskInstrument, args: Args, quote: Quote, reserveExistingTradeRisk = false) {
    const [account, inventory, intents] = await Promise.all([
        accountExposure(book),
        prisma.deskInventory.findMany({where:{bookId:book.id, quantity:{not:0}}}),
        prisma.deskIntent.findMany({where:{bookId:book.id, state:{in:["submitting","unknown","working","settling","blocked"]}}}),
    ]);
    const mandate = parseDeskMandate(book.mandateJson);
    const collateral = account.collateral;
    const equity = collateral.accountMode === "unifiedAccount" ? collateral.spotUsdcAvailable : collateral.perpEquityUsd;
    if (equity === null || !["unified_usdc_collateral_present","perp_equity_present_requires_order_preview"].includes(collateral.status))
        throw new Error("Usable collateral is unavailable; read account_exposure");

    const buy = args.side === "buy";
    const entry = Number(args.limitPrice ?? (buy ? quote.ask : quote.bid));
    const stop = Number(args.stopPrice);
    const costBps = mandate.costAllowanceBps ?? LEGACY_SIZING_DEFAULTS.costAllowanceBps;
    let gross = 0, positionRiskUsd = 0, instrumentUsd = 0, priorTradeRiskUsd = 0;
    for (const position of account.positions) {
        const value = Math.abs(Number(position.value)), quantity = Number(position.quantity);
        const mark = quantity ? value / Math.abs(quantity) : 0;
        const held = inventory.find(p => p.instrumentId.endsWith(":perp:" + position.coin));
        gross += value;
        positionRiskUsd += held?.stopPrice && !held.suspended
            ? Math.max(0, (mark-held.stopPrice)*quantity) + value*costBps/10000 : value;
        if (position.coin === item.coin) {
            instrumentUsd += value;
            if (reserveExistingTradeRisk) priorTradeRiskUsd += Math.abs(quote.liquidity.midpoint-stop)*Math.abs(quantity);
        }
    }
    const pending = intents.map(intent => pendingOrderExposure(intent, costBps));
    const reserved = pending.reduce((sum, p) => sum+p.notionalUsd, 0);
    const pendingRiskUsd = pending.reduce((sum, p) => sum+p.riskUsd, 0);
    const symbols = new Set([
        ...account.positions.filter((p:{quantity:string}) => Number(p.quantity) !== 0).map((p:{coin:string}) => p.coin),
        ...intents.filter(p => p.reservedUsd > 0).map(p => p.coin), item.coin,
    ]);
    if (symbols.size > (mandate.maxConcurrentPositions ?? LEGACY_SIZING_DEFAULTS.concurrentPositions))
        return {status:"concurrent_position_limit", quantity:0};
    const liquidity = quote.liquidity, depth = buy ? liquidity.asks : liquidity.bids;
    if (depth.observedDepthUsd === null) throw new Error("Quote currency USD conversion unavailable");
    if (depth.status === "incomplete")
        return {status:"depth_data_incomplete", quantity:0, liquidity, note:"Insufficient observations to establish minimum depth."};

    const headroom = 1-DIRECTIONAL_HOST_LIMITS.sizingHeadroomBps/10000;
    const shock = book.kind === "directional" ? await shockPolicy(prisma, book.id) : null;
    const sharedShock = shock === null ? null : await marketShockCheck(prisma, book, item.coin, buy ? "buy" : "sell",
        shockExposure(account.positions.filter((p:{quantity:string}) => Number(p.quantity) !== 0)
            .map((p:{coin:string;quantity:string;value:string}) => ({
                coin:p.coin, side:Number(p.quantity) < 0 ? "sell" : "buy", notionalUsd:Math.abs(Number(p.value)),
            })), intents, account.openOrders.map(o => ({coin:o.coin, side:o.side, price:Number(o.price),
                quantity:Number(o.quantity), oid:String(o.orderId), cloid:o.cloid, reduceOnly:o.reduceOnly}))),
        shock, mandate.maxRiskPerTradeUsd, costBps, true);
    const maxShockQuantity = sharedShock ? headroom*sharedShock.maxNewNotionalUsd/Math.max(entry, liquidity.midpoint) : undefined;
    const sized = sizeSwingRisk({
        entry, stop, side:buy ? "buy" : "sell", equityUsd:equity, committedUsd:gross+reserved, instrumentUsd,
        openRiskUsd:positionRiskUsd+pendingRiskUsd, depthUsd:depth.observedDepthUsd, maxShockQuantity, szDecimals:item.szDecimals,
        mandate:{...mandate, maxRiskPerTradeUsd:Math.max(0, mandate.maxRiskPerTradeUsd*headroom-priorTradeRiskUsd),
            maxOpenRiskUsd:mandate.maxOpenRiskUsd ?? mandate.maxRiskPerTradeUsd*2*headroom,
            maxOrderUsd:mandate.maxOrderUsd*headroom, maxInstrumentUsd:mandate.maxInstrumentUsd*headroom},
    });
    return {...sized, sharedShock, liquidity, riskPolicy:bookRiskContext(book), sizingHeadroomBps:DIRECTIONAL_HOST_LIMITS.sizingHeadroomBps,
        policyRiskPerTradeUsd:mandate.maxRiskPerTradeUsd, entry, stop, collateral,
        riskBreakdown:{positionRiskUsd, pendingRiskUsd, pendingNotionalUsd:reserved, aggregateRiskLimitUsd:mandate.maxOpenRiskUsd ?? mandate.maxRiskPerTradeUsd*2},
        observedAt:new Date(quote.time).toISOString()};
}

export async function priceEntryDecision(book: DeskBook, item: DeskInstrument, args: Args, q: Quote) {
    if (item.kind !== "perp" || item.quote !== "USDC") throw new Error("Live entry sizing requires a native USDC perpetual.");
    if (args.side !== "buy" && args.side !== "sell") throw new Error("Specify the proposed entry side.");
    if (!(Number(args.stopPrice) > 0)) throw new Error("Supply the thesis stopPrice to size this live entry before comparing dollar outcomes.");
    const side = args.side;
    const stopPrice = venuePrice(Number(args.stopPrice), item.szDecimals, true);
    const limitPrice = Number(args.limitPrice ?? (side === "buy" ? q.ask : q.bid));
    const risk = await swingSize(book, item, { side, limitPrice, stopPrice }, q, true);
    const requested = args.quantity === undefined ? risk.quantity : Number(args.quantity);
    if (!Number.isFinite(requested) || requested < 0) throw new Error("Invalid requested quantity.");
    const cap = args.maxNotionalUsd == null ? null : Number(args.maxNotionalUsd);
    if (cap !== null && !(Number.isFinite(cap) && cap > 0)) throw new Error("maxNotionalUsd must be positive.");
    // Use the ticket's venue-rounded limit and round down to tradable lots before walking depth.
    const wireLimit = venuePrice(limitPrice, item.szDecimals, true);
    const capQuantity = cap === null ? Infinity : new Prisma.Decimal(cap).div(wireLimit)
        .toDecimalPlaces(item.szDecimals, Prisma.Decimal.ROUND_DOWN).toNumber();
    const upper = Math.min(requested, risk.quantity, capQuantity);
    const lots = upper > 0 ? Number(formatSize(decimalPrice(upper), item.szDecimals)) : 0;
    let quantity = 0, average: number | null = null, time = q.time, status = risk.status;
    let decisionQuote: Pick<Quote,"time" | "bid" | "ask" | "bids" | "asks"> = q;
    let checkedLimit = wireLimit;
    if (lots > 0 && lots * Math.max(limitPrice, q.liquidity.midpoint) >= 10) {
        const checked = await previewDeskEntrySize(book.id, {instrumentId:item.id, side, limitPrice, stopPrice, quantity:lots});
        time = checked.depthTime;
        decisionQuote = checked.quote;
        checkedLimit = checked.limitPrice;
        if (checked.average !== null && checked.quantity * checked.average >= 10) {
            quantity = checked.quantity;
            average = checked.average;
            status = checked.status === "partial" ? "partial_depth" : "sized_for_preview";
        } else status = checked.quantity ? "below_minimum" : "price_blocked";
    } else if (risk.quantity > 0) status = "below_minimum";
    const values = {instrumentId:item.id, side, limitPrice:checkedLimit, stopPrice, quantity, averageEntryPrice:average,
        notionalUsd:quantity * (average ?? 0), limitNotionalUsd:quantity * checkedLimit, maxNotionalUsd:cap,
        status, observedAt:new Date(time).toISOString()};

    return {risk, sizing:values, quote:decisionQuote};
}
