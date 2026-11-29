import type { DeskBook, DeskIntent, PrismaClient } from "@prisma/client";
import { hyperliquidInfoUrl } from "@/lib/hyperliquid-info";
import { pendingOrderExposure } from "./pending-exposure";

export const SHOCK_POLICY_KEY = "shared-market-shock:v1";
const step = 300_000;
const week = 7 * 86_400_000;
const scenarioNames = ["parallel_rally", "parallel_drop", "btc_rally", "btc_drop", "eth_rally", "eth_drop"] as const;
type Side = "buy" | "sell";
type Store = Pick<PrismaClient, "deskRecord">;
type Book = Pick<DeskBook, "id" | "isTestnet">;
type Pending = Pick<DeskIntent, "instrumentId" | "side" | "quantity" | "filledQty" | "reservedUsd" | "limitPrice" | "state" | "requestJson" | "oid" | "cloid">;
export type ShockExposure = { coin: string; side: Side; notionalUsd: number };
type OpenOrder = { coin: string; side: string; quantity: number; price: number; oid: string; cloid?: string | null; reduceOnly?: boolean | null };
type Profile = { coin: string; asOf: number; samples: number; btcBeta: number; ethBeta: number; rally: number; drop: number };

export async function shockPolicy(db: Store, bookId: string) {
    const row = await db.deskRecord.findUnique({ where: { bookId_key: { bookId, key: SHOCK_POLICY_KEY } } });
    if (!row) return null;
    if (row.kind !== "market_shock_policy" || row.role !== "operator") throw new Error("Invalid shared market shock policy record");
    const { shockFraction } = JSON.parse(row.dataJson);
    if (!Number.isFinite(shockFraction) || shockFraction <= 0 || shockFraction >= 1) throw new Error("Invalid shared market shock policy");
    return Number(shockFraction);
}

// Use actual positions and only the outstanding portion of entry commitments.
// A pending reduction or protective child cannot release risk before it fills.
export function shockExposure(positions: ShockExposure[], pending: Pending[], orders: OpenOrder[]) {
    const exposures = [...positions];
    const reservations = new Map<Pending, number>();
    for (const p of pending) {
        if (!p.instrumentId.includes(":perp:")) continue;
        const { notionalUsd } = pendingOrderExposure(p, 0);
        reservations.set(p, notionalUsd);
    }
    const seenOrders = new Set<string>();
    for (const o of orders) {
        if (o.reduceOnly || o.coin.startsWith("@") || o.coin.includes("/") || seenOrders.has(o.oid)) continue;
        seenOrders.add(o.oid);
        if (o.side !== "A" && o.side !== "B") throw new Error("Unknown venue order side for shared risk");
        const own = pending.find(p => reservations.has(p) && ((p.oid && p.oid === o.oid) || (o.cloid && p.cloid === o.cloid)));
        const notionalUsd = o.quantity * o.price;
        if (own) reservations.set(own, Math.max(reservations.get(own)!, notionalUsd));
        else exposures.push({ coin: o.coin, side: o.side === "B" ? "buy" : "sell", notionalUsd });
    }
    for (const [p, notionalUsd] of reservations) {
        if (notionalUsd !== 0) exposures.push({ coin: p.instrumentId.split(":")[2], side: p.side as Side, notionalUsd });
    }
    for (const p of exposures) {
        if (!Number.isFinite(p.notionalUsd) || p.notionalUsd <= 0 || !["buy","sell"].includes(p.side))
            throw new Error("Unpriced exposure in shared shock budget");
    }
    return exposures;
}

type Bars = Map<number, number>;
// The rolling window is keyed by its last completed five-minute boundary.
// Only sizing reads market history. The signer reads the saved coefficients.
let cacheThrough = 0;
const cache = new Map<string, Promise<Bars>>();
async function closes(coin: string, testnet: boolean, through: number) {
    if (through !== cacheThrough) { cache.clear(); cacheThrough = through; }
    const key = JSON.stringify([testnet, coin]);
    let pending = cache.get(key);
    if (!pending) {
        const start = through - week - step;
        pending = (async () => {
            const response = await fetch(hyperliquidInfoUrl(testnet), { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ type: "candleSnapshot", req: { coin, interval: "5m", startTime: start, endTime: through - 1 } }),
                signal: AbortSignal.timeout(8000) });
            if (!response.ok) throw new Error("Shared risk candle read failed: " + response.status);
            const bars: Bars = new Map();
            for (const b of await response.json()) {
                const close = Number(b.c);
                if (b.s === coin && b.i === "5m" && b.t >= start && b.t + step <= through && b.t % step === 0 && Number.isFinite(close) && close > 0)
                    bars.set(b.t, close);
            }
            return bars;
        })();
        cache.set(key, pending);
        pending.catch(() => { if (cache.get(key) === pending) cache.delete(key); });
    }
    return pending;
}

export function shockProfile(coin: string, asOf: number, asset: Bars, btc: Bars, eth: Bars): Profile {
    let n = 0, total = 0, rally = 0, drop = 0;
    const benchmarks = [btc, eth].map(bars => ({ bars, sum: 0, squares: 0, cross: 0 }));
    for (const [t, close] of asset) {
        const previous = asset.get(t - step);
        if (!previous || benchmarks.some(b => !b.bars.has(t) || !b.bars.has(t - step))) continue;
        const move = close / previous - 1;
        rally = Math.max(rally, move); drop = Math.max(drop, -move);
        n++; total += move;
        for (const b of benchmarks) {
            const r = b.bars.get(t)! / b.bars.get(t - step)! - 1;
            b.sum += r; b.squares += r*r; b.cross += r*move;
        }
    }
    // A sparse or stale sample cannot establish how much new risk fits.
    if (n < 288 || [asset, btc, eth].some(b => !b.has(asOf - step))) throw new Error("Insufficient recent five-minute shock history for " + coin);
    const beta = benchmarks.map(b => {
        const variance = b.squares - b.sum*b.sum/n;
        if (variance <= 0) throw new Error("Benchmark has no measured variance for shared risk");
        return (b.cross - b.sum*total/n) / variance;
    });
    return { coin, asOf, samples: n, btcBeta: beta[0], ethBeta: beta[1], rally, drop };
}

export function sharedShockBudget(profiles: Profile[], exposures: ShockExposure[], coin: string, side: Side,
    shock: number, budgetUsd: number, costBps: number) {
    const profile = new Map(profiles.map(p => [p.coin, p]));
    function rates(symbol: string, direction: Side) {
        const p = profile.get(symbol);
        if (!p || ![p.btcBeta, p.ethBeta, p.rally, p.drop].every(Number.isFinite))
            throw new Error("Missing or invalid shared shock profile for " + symbol);
        const moves = [Math.max(shock, p.rally), -Math.max(shock, p.drop), shock*p.btcBeta, -shock*p.btcBeta, shock*p.ethBeta, -shock*p.ethBeta];
        return moves.map(move => {
            const loss = direction === "sell" ? move : -move;
            return loss > 0 ? loss + costBps/10000 : 0;
        });
    }
    const unit = rates(coin, side);
    const used = scenarioNames.map(() => 0);
    for (const p of exposures) rates(p.coin, p.side).forEach((rate, i) => { used[i] += p.notionalUsd * rate; });
    const scenarios = scenarioNames.map((name, i) => ({ name, committedLossUsd: used[i], newLossPerDollar: unit[i] }));
    const caps = scenarios.filter(s => s.newLossPerDollar > 0).map(s => ({
        ...s, maxNewNotionalUsd: Math.max(0, budgetUsd - s.committedLossUsd) / s.newLossPerDollar,
    }));
    const limitingScenario = caps.reduce((a, b) => a.maxNewNotionalUsd <= b.maxNewNotionalUsd ? a : b);
    return { policy: SHOCK_POLICY_KEY, asOf: new Date(profile.get(coin)!.asOf).toISOString(), shockFraction: shock, budgetUsd,
        maxNewNotionalUsd: limitingScenario.maxNewNotionalUsd, limitingScenario, scenarios, profiles, exposures };
}

export async function marketShockCheck(db: Store, book: Book, coin: string, side: Side, exposures: ShockExposure[],
    shock: number, budgetUsd: number, costBps: number, refresh: boolean) {
    const through = Math.floor(Date.now() / step) * step;
    const symbols = [...new Set([coin, ...exposures.map(e => e.coin)])];
    const profiles = await Promise.all(symbols.map(async symbol => {
        const key = "market-shock-profile:" + symbol;
        const where = { bookId_key: { bookId: book.id, key } };
        const row = await db.deskRecord.findUnique({ where });
        const saved: Profile | null = row?.kind === "market_shock_profile" && row.role === "host" ? JSON.parse(row.dataJson) : null;
        if (saved?.coin === symbol && saved.asOf <= through && saved.asOf >= through - (refresh ? 0 : step)) return saved;
        if (!refresh) throw new Error("Refresh size_swing_trade for current shared shock exposure on " + symbol);
        const [asset, btc, eth] = await Promise.all([symbol, "BTC", "ETH"].map(c => closes(c, book.isTestnet, through)));
        const p = shockProfile(symbol, through, asset, btc, eth);
        const dataJson = JSON.stringify(p);
        await db.deskRecord.upsert({ where, create: { bookId: book.id, key, kind: "market_shock_profile", role: "host", dataJson }, update: { dataJson } });
        return p;
    }));
    return sharedShockBudget(profiles, exposures, coin, side, shock, budgetUsd, costBps);
}
