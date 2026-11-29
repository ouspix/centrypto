import type { runCandleResearch } from "./backtest/candles";

type CandleResult = ReturnType<typeof runCandleResearch>;

/** Model-facing view of a completed candle run. The full observation remains available. */
export function candleReviewSummary(observation: Record<string, unknown>) {
    const result = observation.result as Partial<CandleResult> | undefined;
    if (result?.engine !== "desk-candle-1") return observation;
    const experiment = observation.experiment as { hypothesis?: string; specification?: { instrumentIds?: string[] } } | undefined;
    const selected = result.variants?.find(variant => variant.name === result.selectedVariant);
    const partition = (value?: CandleResult["holdout"]) => {
        if (!value) return null;
        const quality = value.dataQuality;
        return { from: value.from, through: value.through, metrics: value.metrics, dataQuality: quality && {
            usableForSelection: quality.usableForSelection, unresolvedPositions: quality.unresolvedPositions,
            missingExposedBars: quality.missingExposedBars, missingFundingWhileExposed: quality.missingFundingWhileExposed,
        } };
    };
    return {
        runId: observation.runId, status: observation.status, resultArtifactId: observation.resultArtifactId,
        datasetArtifactId: observation.datasetArtifactId, hypothesis: experiment?.hypothesis,
        instrumentIds: experiment?.specification?.instrumentIds,
        result: {
            proposalKey: result.proposalKey, engine: result.engine, intervalSeconds: result.intervalSeconds,
            selectedVariant: result.selectedVariant, rule: selected?.rule,
            ruleDefinition: result.ruleDefinitions?.find(rule => rule.name === result.selectedVariant),
            coverage: result.coverage && { complete: result.coverage.complete,
                instruments: result.coverage.instruments?.map(({ instrumentId, observed, expected, missing, complete }) =>
                    ({ instrumentId, observed, expected, missing, complete })) },
            assessment: result.assessment,
            validation: partition(selected?.validation), holdout: partition(result.holdout),
            stressedHoldout: partition(result.stressedHoldout), benchmarks: result.benchmarks, limitations: result.limitations,
        },
    };
}

export function evidenceSection(artifact: unknown, path: string[] = [], offset = 0) {
    if (!Number.isSafeInteger(offset) || offset < 0) throw new Error("Invalid evidence offset.");
    let value = artifact;
    for (const key of path) {
        if (!value || typeof value !== "object" || !Object.prototype.hasOwnProperty.call(value, key) ||
            (Array.isArray(value) && !/^(0|[1-9]\d*)$/.test(key))) {
            throw new Error("Evidence path does not exist. Check the field or array index.");
        }
        value = (value as Record<string, unknown>)[key];
    }
    const json = JSON.stringify(value);
    const end = offset + 12000;
    return { ...(path.length ? { path } : {}), offset, totalCharacters: json.length,
        text: json.slice(offset, end), nextOffset: end < json.length ? end : null };
}
