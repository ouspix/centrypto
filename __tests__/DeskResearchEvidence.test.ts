import { expect, it } from "vitest";
import { candleReviewSummary, evidenceSection } from "@/lib/desk/research-evidence";

it("exposes the frozen validation, holdout and stress metrics for the selected rule", () => {
    const metric = (pnl: number) => ({ metrics: { netPnlUsd: pnl }, dataQuality: { usableForSelection: true } });
    const result = {
        engine: "desk-candle-1", selectedVariant: "selected",
        variants: [{ name: "other", validation: metric(91) }, { name: "selected", validation: metric(-2) }],
        holdout: metric(0), stressedHoldout: metric(-3), assessment: { reliability: "preliminary" },
    };
    expect(candleReviewSummary({ resultArtifactId: "result", result })).toMatchObject({
        resultArtifactId: "result", result: {
            validation: metric(-2), holdout: metric(0), stressedHoldout: metric(-3),
            assessment: { reliability: "preliminary" },
        },
    });
    expect(evidenceSection(result, ["variants", "1", "validation", "metrics"]).text).toBe('{"netPnlUsd":-2}');
    expect(() => evidenceSection(result, ["constructor"])).toThrow(/path/);
    expect(() => evidenceSection(result, ["variants", "2"])).toThrow(/path/);
    const large = { value: "x".repeat(15000) };
    expect(evidenceSection(large, [], 12000).text).toBe(JSON.stringify(large).slice(12000));
    expect(evidenceSection(large, ["value"]).nextOffset).toBe(12000);
    const legacy = { status: "awaiting_completion_review" };
    expect(candleReviewSummary(legacy)).toBe(legacy);
});
