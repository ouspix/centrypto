// @vitest-environment node
import { expect, it } from "vitest";
import { discoverMarket } from "@/lib/desk/discovery";
import { nativeInstruments } from "@/lib/desk/instruments";
import { advanceDiscovery, selectDiscoveryBatch, type DiscoveryState } from "@/lib/desk/discovery-queue";

const origin = Date.parse("2026-11-12T09:00:00Z");
const ids = Array.from({ length: 12 }, (_, n) => `COIN${n}`);
const instruments = nativeInstruments(false, ids.map(name => ({ name, szDecimals: 2 })), { tokens: [], universe: [] });
const scan = (at: number, options: { missing?: string; move?: number; funding?: number } = {}) => {
    const ticks = ids.filter(symbol => symbol !== options.missing).map((symbol, n) => ({ symbol, ts: new Date(at),
        markPrice: 120 - n + (n === 0 ? options.move ?? 0 : 0), openInterest: 1000,
        volume24h: 1_000_000, fundingRate: n === 0 ? options.funding ?? 0 : 0 }));
    const history = ticks.map(t => ({ ...t, markPrice: 100 }));
    return discoverMarket(instruments, ticks, history, history, [], [], at);
};

it("covers all eligible symbols and requires two distinct fresh collector snapshots", () => {
    const first = scan(origin, { missing: "COIN11" });
    const state = advanceDiscovery(null, first, origin)!;
    expect(state.coverage).toEqual({ eligible: 12, scanned: 11, unavailable: 1 });
    expect(selectDiscoveryBatch(state, origin)).toEqual([]);
    expect(advanceDiscovery(state, first, origin + 60000)).toBeNull();
    const later = origin + 60000;
    const updated = advanceDiscovery(state, scan(later), later)!;
    expect(selectDiscoveryBatch(updated, later)).toHaveLength(11);
    expect(updated.candidates["mainnet:perp:COIN11"].consecutive).toBe(1);
    expect(selectDiscoveryBatch(updated, later + 120001)).toEqual([]);
});

it("nominates new names below the top ten and applies both persisted cooldowns", () => {
    const later = origin + 60000;
    const state = advanceDiscovery(advanceDiscovery(null, scan(origin), origin), scan(later), later)!;
    state.candidates["mainnet:perp:COIN4"].qualifiedAt = origin;
    expect(new Set(selectDiscoveryBatch(state, later).map(c => c.symbol))).toEqual(new Set(ids));
    expect(state.candidates["mainnet:perp:COIN11"]).toMatchObject({ priority: false, reason: "unreviewed" });
    state.lastDispatchedAt = later;
    state.delivered["mainnet:perp:COIN0"] = later;
    const restored = JSON.parse(JSON.stringify(state)) as DiscoveryState;
    const retry = later + 299999;
    const newer = advanceDiscovery(restored, scan(retry), retry)!;
    const qualified = advanceDiscovery(newer, scan(retry + 1), retry + 1)!;
    expect(selectDiscoveryBatch(qualified, retry)).toEqual([]);
    expect(selectDiscoveryBatch(qualified, retry + 1).map(c => c.symbol)).not.toContain("COIN0");
});

it.each([0, 1])("sends the entire eligible flat pool including a new nomination behind a backlog across restart on scanner version %s", version => {
    const now = origin + 3600000;
    const state = advanceDiscovery(advanceDiscovery(null, scan(now - 60000), now - 60000), scan(now), now)!;
    state.featureVersion = version;
    for (const c of Object.values(state.candidates)) c.qualifiedAt = null;
    for (const [i, symbol] of ["COIN0", "COIN4", "COIN5", "COIN6", "COIN7"].entries())
        state.candidates["mainnet:perp:" + symbol].qualifiedAt = origin + i;
    state.delivered["mainnet:perp:COIN0"] = now - 900000;
    state.candidates["mainnet:perp:COIN7"].qualifiedAt = now;
    const restored = JSON.parse(JSON.stringify(state)) as DiscoveryState;
    expect(selectDiscoveryBatch(restored, now, true).map(c => c.symbol)).toEqual(["COIN4", "COIN5", "COIN6", "COIN0", "COIN7"]);
    expect(selectDiscoveryBatch(restored, now, false)[0].symbol).toBe("COIN0");
    for (const c of selectDiscoveryBatch(restored, now, true)) restored.delivered[c.instrumentId] = now;
    expect(selectDiscoveryBatch(restored, now, true).map(c => c.symbol)).toEqual([]);
});

it("holds a flat batch for fifteen minutes across restart and uses five minutes when exposure returns", () => {
    let state = advanceDiscovery(null, scan(origin), origin)!;
    state.lastDispatchedAt = origin;
    for (let minute = 1; minute <= 15; minute++) {
        const at = origin + minute * 60000;
        state = advanceDiscovery(state, scan(at), at)!;
        if (minute === 5) {
            state = JSON.parse(JSON.stringify(state)) as DiscoveryState;
            expect(selectDiscoveryBatch(state, at, false)).toHaveLength(12);
        }
        if (minute === 15) expect(selectDiscoveryBatch(state, at, true).length).toBeGreaterThan(3);
        else expect(selectDiscoveryBatch(state, at, true)).toHaveLength(0);
    }
    expect(selectDiscoveryBatch(state, origin + 18 * 60000, true)).toEqual([]);
});

it("sends only qualified names even with a small batch", () => {
    const later = origin + 60000;
    const state = advanceDiscovery(advanceDiscovery(null, scan(origin), origin), scan(later), later)!;
    for (const row of Object.values(state.candidates)) if (!["COIN0", "COIN1"].includes(row.observation.symbol)) row.qualifiedAt = null;
    const batch = selectDiscoveryBatch(state, later);
    expect(batch.map(c => c.symbol)).toEqual(["COIN0", "COIN1"]);
});

it("does not treat missing or recovered data as a change and requeues material changes after two samples", () => {
    const id = "mainnet:perp:COIN0";
    let state = advanceDiscovery(null, scan(origin), origin)!;
    state.reviews[id] = { observed: state.candidates[id].observation, reviewedAt: origin };
    let now = origin;
    const step = (options: Parameters<typeof scan>[1]) => {
        now += 60000;
        state = advanceDiscovery(state, scan(now, options), now)!;
        return state.candidates[id];
    };
    expect(step({ missing: "COIN0" })).toBeUndefined();
    expect(step({}).reason).toBeNull();
    expect(step({ move: .99 }).reason).toBeNull();
    expect(step({ move: 1 }).qualifiedAt).toBeNull();
    expect(step({ move: 1 }).reason).toBe("material_change");
    expect(state.candidates[id].qualifiedAt).toBe(now);
    expect(selectDiscoveryBatch(state, now).map(c => c.symbol)).not.toContain("COIN0");
    while (now < origin + 600000) step({ funding: .0001 });
    expect(selectDiscoveryBatch(state, now)[0].changes).toContainEqual({ field: "fundingHourly", before: 0, after: .0001 });
});
