import { HistogramSeries, LineSeries, LineStyle, type CreatePriceLineOptions, type IChartApi, type IPriceLine, type ISeriesApi } from 'lightweight-charts'
import { calculateIndicator, indicatorLabel, indicatorReadyBars, type ChartCandle, type ChartIndicator, type RsiIndicatorOptions } from './chart-indicators'

type IndicatorSeries = ISeriesApi<'Line'> | ISeriesApi<'Histogram'>
export type PlottedIndicators = Map<number, {
    indicator: ChartIndicator
    series: IndicatorSeries[]
    rsiLevels?: IPriceLine[]
}>

function rsiLevelOptions(indicator: RsiIndicatorOptions): CreatePriceLineOptions[] {
    const style = { lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true } as const
    return [
        { ...style, price: indicator.lowerLevel, color: indicator.lowerColor },
        { ...style, price: indicator.upperLevel, color: indicator.upperColor },
    ]
}

function indicatorAppearance(indicator: ChartIndicator) {
    const title = indicatorLabel(indicator)
    const main = { title, color: indicator.color }
    if (indicator.kind === 'bb') return [
        main,
        { title: `${title} upper`, color: indicator.upperColor },
        { title: `${title} lower`, color: indicator.lowerColor },
    ]
    if (indicator.kind === 'macd') return [
        main,
        { title: 'Signal', color: indicator.signalColor },
        { title: 'Histogram', color: indicator.histogramColor },
    ]
    return [main]
}

function createIndicatorSeries(chart: IChartApi, plotted: PlottedIndicators, indicator: ChartIndicator): IndicatorSeries[] {
    const { kind } = indicator
    const [mainStyle, secondStyle, thirdStyle] = indicatorAppearance(indicator)
    if (kind === 'volume') {
        const volume = chart.addSeries(HistogramSeries, {
            ...mainStyle, priceFormat: { type: 'volume' }, priceScaleId: 'indicator-volume',
            priceLineVisible: false, lastValueVisible: false,
        })
        volume.priceScale().applyOptions({ scaleMargins: { top: 0.7, bottom: 0 } })
        return [volume]
    }

    const oscillator = kind === 'rsi' || kind === 'macd'
    const existing = oscillator && [...plotted.values()].find(plot => plot.indicator.kind === kind)
    const paneIndex = oscillator ? (existing ? existing.series[0].getPane().paneIndex() : chart.panes().length) : 0
    const line = (appearance: { color: string; title: string }, style: LineStyle = LineStyle.Solid) => chart.addSeries(LineSeries, {
        ...appearance, lineStyle: style, lineWidth: 2, priceLineVisible: false,
        lastValueVisible: oscillator,
        ...(kind === 'rsi' && { autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) }),
    }, paneIndex)

    const main = line(mainStyle, kind === 'bb' ? LineStyle.Dashed : LineStyle.Solid)
    if (oscillator && !existing) {
        main.getPane().setStretchFactor(chart.panes()[0].getStretchFactor() * 0.32)
    }
    if (kind === 'bb') return [main, line(secondStyle), line(thirdStyle)]
    if (kind === 'macd') {
        return [main, line(secondStyle), chart.addSeries(HistogramSeries, {
            ...thirdStyle, priceLineVisible: false, lastValueVisible: false,
        }, paneIndex)]
    }
    return [main]
}

export function reconcileIndicatorSeries(chart: IChartApi, plotted: PlottedIndicators, indicators: ChartIndicator[]) {
    const visible = new Map(indicators.filter(indicator => indicator.visible).map(indicator => [indicator.id, indicator]))
    for (const [id, plot] of plotted) {
        const next = visible.get(id)
        if (next === plot.indicator) continue
        if (next?.kind === plot.indicator.kind) {
            const appearance = indicatorAppearance(next)
            plot.series.forEach((series, index) => series.applyOptions(appearance[index]))
            if (next.kind === 'rsi') {
                const options = rsiLevelOptions(next)
                plot.rsiLevels?.forEach((level, index) => level.applyOptions(options[index]))
            }
            plot.indicator = next
        } else {
            for (const series of plot.series) chart.removeSeries(series)
            plotted.delete(id)
        }
    }
    for (const indicator of visible.values()) {
        if (!plotted.has(indicator.id)) {
            const series = createIndicatorSeries(chart, plotted, indicator)
            const rsiLevels = indicator.kind === 'rsi'
                ? rsiLevelOptions(indicator).map(options => series[0].createPriceLine(options))
                : undefined
            plotted.set(indicator.id, { indicator, series, rsiLevels })
        }
    }
}

export function updateIndicatorData(plotted: PlottedIndicators, candles: readonly ChartCandle[], latestOnly = false) {
    for (const { indicator, series } of plotted.values()) {
        const { kind } = indicator
        const hasFixedWindow = kind === 'volume' || kind === 'sma' || kind === 'bb'
        const source = latestOnly && hasFixedWindow ? candles.slice(-indicatorReadyBars(indicator)) : candles
        const data = calculateIndicator(source, indicator)
        series.forEach((line, index) => {
            if (latestOnly) {
                const point = data[index].at(-1)
                if (point && point.time === candles.at(-1)?.time) line.update(point)
            } else {
                line.setData(data[index])
            }
        })
    }
}
