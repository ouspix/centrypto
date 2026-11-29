// @vitest-environment node
import { describe, expect, it } from "vitest";
import { sharedShockBudget, shockExposure, shockProfile } from "@/lib/desk/shared-shock";
import { sizeSwingRisk } from "@/lib/desk/risk-sizing";
import { SWING_DESK_MANDATE } from "@/lib/desk/mandate";

const asOf = Date.UTC(2026, 10, 24);
const profiles = ["GOAT", "BERA"].map(coin => ({coin, asOf, samples:2016, btcBeta:1, ethBeta:1, rally:.02, drop:.03}));
describe("shared live market shock budget", () => {
    it("gives a second short only the room left under the joint loss limit, and rounds down to lots", () => {
        const existing = [{coin:"GOAT", side:"sell" as const, notionalUsd:100}];
        const check = sharedShockBudget(profiles, existing, "BERA", "sell", .05, 6.225, 50);
        expect(check.maxNewNotionalUsd).toBeCloseTo((6.225 - 5.5)/.055);
        expect(check.limitingScenario).toMatchObject({name:"parallel_rally",committedLossUsd:5.5});
        const size = sizeSwingRisk({entry:1, stop:1.01, side:"sell", equityUsd:1000, committedUsd:100,
            openRiskUsd:2, instrumentUsd:0, depthUsd:5000, szDecimals:1, mandate:SWING_DESK_MANDATE,
            maxShockQuantity:check.maxNewNotionalUsd});
        expect(size.quantity).toBe(13.1);
        expect(sharedShockBudget(profiles, [{...existing[0],notionalUsd:245}], "BERA", "sell", .05, 6.225, 50).maxNewNotionalUsd).toBe(0);
    });
    it("charges same-shock exposure across tickers using measured sensitivity without spending hypothetical hedge gains", () => {
        const divergent = [profiles[0], {...profiles[1], btcBeta:-2}];
        const result = sharedShockBudget(divergent, [{coin:"GOAT",side:"sell",notionalUsd:100}], "BERA", "buy", .05, 10, 0);
        expect(result.maxNewNotionalUsd).toBeCloseTo(50);
        const big = sharedShockBudget([{...profiles[0],rally:.16}], [], "GOAT", "sell", .05, 10, 0);
        expect(big.maxNewNotionalUsd).toBeCloseTo(62.5);
    });
    it("counts partial pending commitments once and includes unrelated outstanding venue entries", () => {
        const p = {instrumentId:"mainnet:perp:GOAT", side:"sell", quantity:100, filledQty:40, reservedUsd:100,
            limitPrice:1, requestJson:'{"stopPrice":1.02}', state:"working", oid:"7", cloid:"c"};
        const order = {coin:"GOAT",side:"A",quantity:60,price:1,oid:"7"};
        const e = shockExposure([{coin:"GOAT",side:"sell",notionalUsd:40}], [p],
            [order,order,{...order,oid:"8",coin:"BERA",quantity:30},{...order,oid:"9",reduceOnly:true}]);
        expect(e.reduce((n,x)=>n+x.notionalUsd,0)).toBe(130);
    });
    it("estimates sensitivity from aligned completed returns and rejects stale histories", () => {
        const btc = new Map<number,number>(), alt = new Map<number,number>();
        let b = 100, a = 100;
        for (let i=300;i>0;i--) {
            const move = i % 2 ? .001 : -.001;
            b *= 1+move; a *= 1+2*move;
            btc.set(asOf-i*300000,b); alt.set(asOf-i*300000,a);
        }
        expect(shockProfile("BERA",asOf,alt,btc,btc).btcBeta).toBeCloseTo(2);
        expect(()=>shockProfile("BERA",asOf+300000,alt,btc,btc)).toThrow(/recent/);
    });
});
