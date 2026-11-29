"use client"

import { useEffect, useMemo, useRef, useState } from 'react'
import { createChart, ColorType, CandlestickSeries, LineSeries, LineStyle, TickMarkType, type AutoscaleInfo, type IChartApi, type ISeriesApi, type LogicalRange, type UTCTimestamp } from 'lightweight-charts'
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { ChartIndicatorControls } from '@/components/ChartIndicatorControls'
import { useTrading } from "@/context/TradingContext"
import { Loader2 } from "lucide-react"
import { createTradeOverlay, type TradeChartPoint } from '@/lib/chart-trade-overlay'
import {
    DEFAULT_CHART_INDICATORS, INDICATOR_STORAGE_KEY, indicatorReadyBars, readChartIndicators,
    type ChartCandle, type ChartIndicator,
} from '@/lib/chart-indicators'
import { reconcileIndicatorSeries, updateIndicatorData, type PlottedIndicators } from '@/lib/chart-indicator-series'
import { openLiveChartCandles } from '@/lib/chart-live-candles'
import {
    CHART_TIMEFRAMES, candleBucket, chartTimeframes, holdingCandleWindow, holdingPadding, pickHoldingTimeframe,
    type ChartTimeframe, type HoldingRange,
} from '@/lib/chart-timeframes'

type FillPoint = { price: number; time: number; size: number }

export type ChartFill = {
    side: 'long' | 'short'
    status: 'open' | 'closed'
    size: number
    entries: FillPoint[]
    exit: FillPoint | null
}

type ChartSelection = { fill?: ChartFill }
type CandleLoad = 'initial' | 'older' | 'newer' | 'refresh'

type ChartLevel = {
    price: number
    size: number
    title: string
    color: string
}

const formatPrice = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 16 })
const formatSize = new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 })
const formatFillTime = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Paris', dateStyle: 'short', timeStyle: 'medium',
})

export function TechnicalChart({ position, selection, liveHolding }: {
    position?: { entryPx: string; szi: string }
    selection?: ChartSelection
    liveHolding?: HoldingRange
} = {}) {
    const chartContainerRef = useRef<HTMLDivElement>(null)
    const chartRef = useRef<IChartApi | null>(null)
    const { selectedPair, isTestnet } = useTrading()
    const entryPrice = Number(position?.entryPx)
    const positionSize = Number(position?.szi)
    const fill = selection?.fill
    const liveEntry = useMemo<ChartLevel | null>(() => {
        if (fill || !Number.isFinite(entryPrice) || entryPrice <= 0 || !Number.isFinite(positionSize) || positionSize === 0) return null
        return {
            price: entryPrice, size: Math.abs(positionSize),
            title: positionSize > 0 ? 'Long entry' : 'Short entry',
            color: positionSize > 0 ? '#34d399' : '#fb7185',
        }
    }, [entryPrice, positionSize, fill])

    const [timeframeChoice, setTimeframeChoice] = useState<{ interval: ChartTimeframe; selection?: ChartSelection }>()
    const [latestSelection, setLatestSelection] = useState<ChartSelection>()
    const [isLoading, setIsLoading] = useState(false)
    const [candleNotice, setCandleNotice] = useState<string | null>(null)
    const historyLevels = useMemo(() => {
        if (!fill) return []
        const color = fill.side === 'long' ? '#34d399' : '#fb7185'
        const entryTitle = fill.status === 'closed' ? 'Entry' : fill.side === 'long' ? 'Long entry' : 'Short entry'
        return [
            ...fill.entries.map(point => ({ ...point, kind: 'entry' as const, title: entryTitle, color })),
            ...(fill.exit ? [{ ...fill.exit, kind: 'exit' as const, title: 'Exit', color }] : []),
        ].filter(point => Number.isFinite(point.price) && point.price > 0 && Number.isFinite(point.time) && point.time >= 0)
    }, [fill])
    const fillHolding = useMemo<HoldingRange | undefined>(() => {
        const times = historyLevels.map(level => level.time)
        if (times.length) return { start: Math.min(...times), end: Math.max(...times) }
    }, [historyLevels])
    const holding = fillHolding ?? liveHolding
    const viewingLatest = !!selection && latestSelection === selection
    const holdingStart = viewingLatest ? undefined : holding?.start
    const holdingEnd = viewingLatest ? undefined : holding?.end
    const interval = timeframeChoice && timeframeChoice.selection === selection
        ? timeframeChoice.interval : holding ? pickHoldingTimeframe(holding) : timeframeChoice?.interval ?? '1h'
    const intervalSeconds = CHART_TIMEFRAMES[interval].seconds
    const historical = !!fill
    const entryLevels = historyLevels.filter(level => level.kind === 'entry')
    const splitEntry = entryLevels.length > 1
    const levels = liveEntry ? [liveEntry] : splitEntry ? historyLevels.filter(level => level.kind === 'exit') : historyLevels
    const matchedSize = entryLevels.reduce((sum, entry) => sum + entry.size, 0)
    const incompleteEntry = fill?.status === 'closed' && fill.size - matchedSize > 1e-9

    const [savedIndicators, setSavedIndicators] = useState<ChartIndicator[] | null>(null)
    const indicators = savedIndicators ?? DEFAULT_CHART_INDICATORS
    const plottedIndicators = useRef<PlottedIndicators>(new Map())
    const candleHistoryRef = useRef<ChartCandle[]>([])
    const warmIndicatorHistoryRef = useRef<(() => void) | null>(null)

    const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
    const tradeSeriesRef = useRef<ISeriesApi<'Line'> | null>(null)
    const fitHoldingRef = useRef<(() => void) | null>(null)

    useEffect(() => {
        try {
            const raw = localStorage.getItem(INDICATOR_STORAGE_KEY)
            const stored = raw === null ? undefined : readChartIndicators(raw)
            if (stored) setSavedIndicators(stored)
        } catch {
            // Use defaults if browser storage is unavailable or invalid.
        }
    }, [])

    useEffect(() => {
        if (!savedIndicators) return
        try {
            localStorage.setItem(INDICATOR_STORAGE_KEY, JSON.stringify(savedIndicators))
        } catch {
            // Indicator controls also work without persistent storage.
        }
    }, [savedIndicators])

    // Initialize Chart
    useEffect(() => {
        if (!chartContainerRef.current) return

        const chart = createChart(chartContainerRef.current, {
            layout: {
                background: { type: ColorType.Solid, color: 'transparent' },
                textColor: '#94a3b8',
            },
            grid: {
                vertLines: { color: '#1e293b' },
                horzLines: { color: '#1e293b' },
            },
            width: chartContainerRef.current.clientWidth,
            height: chartContainerRef.current.clientHeight || 420,
            timeScale: {
                timeVisible: true,
                secondsVisible: false,
                tickMarkFormatter: (time: number, tickMarkType: TickMarkType, locale: string) => {
                    const date = new Date(time * 1000);
                    switch (tickMarkType) {
                        case TickMarkType.Year:
                            return new Intl.DateTimeFormat('fr-FR', { timeZone: 'Europe/Paris', year: 'numeric' }).format(date);
                        case TickMarkType.Month:
                            return new Intl.DateTimeFormat('fr-FR', { timeZone: 'Europe/Paris', month: 'short' }).format(date);
                        case TickMarkType.DayOfMonth:
                            return new Intl.DateTimeFormat('fr-FR', { timeZone: 'Europe/Paris', day: 'numeric', month: 'short' }).format(date);
                        case TickMarkType.Time:
                        case TickMarkType.TimeWithSeconds:
                            return new Intl.DateTimeFormat('fr-FR', { timeZone: 'Europe/Paris', hour: '2-digit', minute: '2-digit', hour12: false }).format(date);
                        default:
                            return "";
                    }
                },
            },
            localization: {
                timeFormatter: (time: number) => {
                    return new Date(time * 1000).toLocaleString('fr-FR', {
                        timeZone: 'Europe/Paris',
                        hour: '2-digit',
                        minute: '2-digit',
                        hour12: false,
                    });
                }
            },
            // Hide the TradingView logo/watermark if possible (attribution is usually required for free version, but we can try to style it)
            // Lightweight charts doesn't have a direct 'hide' option for the logo in the free version without attribution, 
            // but we can ensure it doesn't overlap important data.
        })
        chartRef.current = chart

        // Candle Series
        const candlestickSeries = chart.addSeries(CandlestickSeries, {
            upColor: '#22c55e',
            downColor: '#ef4444',
            borderVisible: false,
            wickUpColor: '#22c55e',
            wickDownColor: '#ef4444',
        })
        candleSeriesRef.current = candlestickSeries

        tradeSeriesRef.current = chart.addSeries(LineSeries, {
            lineVisible: false, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
        })

        const resizeChart = () => {
            if (!chartContainerRef.current) return
            const { clientWidth, clientHeight } = chartContainerRef.current
            chart.applyOptions({
                width: clientWidth,
                height: clientHeight || 420
            })
        }
        const indicatorSeries = plottedIndicators.current
        const resizeObserver = new ResizeObserver(resizeChart)
        resizeObserver.observe(chartContainerRef.current)
        resizeChart()

        return () => {
            resizeObserver.disconnect()
            candleSeriesRef.current = null
            tradeSeriesRef.current = null
            chartRef.current = null
            indicatorSeries.clear()
            chart.remove()
        }
    }, [])

    useEffect(() => {
        const chart = chartRef.current
        if (!chart) return
        reconcileIndicatorSeries(chart, plottedIndicators.current, indicators)
        updateIndicatorData(plottedIndicators.current, candleHistoryRef.current)
        warmIndicatorHistoryRef.current?.()
    }, [indicators])

    // Frame the holding once and extend the candle series as the user browses.
    useEffect(() => {
        const series = candleSeriesRef.current
        const timeScale = chartRef.current?.timeScale()
        if (!series || !timeScale || !selectedPair) return

        const controller = new AbortController()
        const { signal } = controller
        const now = Date.now() / 1000
        const initialWindow = holdingStart === undefined || holdingEnd === undefined
            ? undefined : holdingCandleWindow({ start: holdingStart, end: holdingEnd }, interval, now)
        const initialEnd = historical && initialWindow && initialWindow.end < now ? initialWindow.end * 1000 : undefined
        const step = intervalSeconds * 1000
        let candles: ChartCandle[] = []
        let isFetching = false
        let loaded = false
        let reachedOldest = false
        let followingLatest = initialEnd === undefined
        let stopLive: (() => void) | undefined
        let refreshGap: { from: number; through: number } | undefined
        const liveBars = new Map<UTCTimestamp, ChartCandle>()
        setIsLoading(true)
        setCandleNotice(null)
        series.setData([])
        series.priceScale().applyOptions({ autoScale: true })
        candleHistoryRef.current = candles
        updateIndicatorData(plottedIndicators.current, candles)

        const startLive = () => {
            if (stopLive || !followingLatest || signal.aborted) return
            stopLive = openLiveChartCandles(selectedPair, interval, Boolean(isTestnet), bar => {
                if (signal.aborted) return
                const last = candles.at(-1)
                if (last && bar.time < last.time) return
                if (last && bar.time > last.time + intervalSeconds) {
                    refreshGap = {
                        from: refreshGap?.from ?? last.time * 1000,
                        through: (bar.time - intervalSeconds) * 1000,
                    }
                }
                const firstLiveBar = !last
                if (last?.time === bar.time) candles[candles.length - 1] = bar
                else candles.push(bar)
                liveBars.set(bar.time, bar)
                for (const time of liveBars.keys()) {
                    if (time < bar.time - intervalSeconds * 2) liveBars.delete(time)
                }
                series.update(bar)
                updateIndicatorData(plottedIndicators.current, candles, true)
                if (firstLiveBar) {
                    setCandleNotice(null)
                    warmIndicatorHistory()
                }
            })
        }

        const warmIndicatorHistory = () => {
            const oldest = candles[0]?.time
            if (!loaded || isFetching || reachedOldest || oldest === undefined || signal.aborted) return
            const needsHistory = [...plottedIndicators.current.values()].some(({ indicator }) =>
                candles.length < indicatorReadyBars(indicator)
            )
            if (needsHistory) void loadCandles('older', oldest * 1000)
        }
        warmIndicatorHistoryRef.current = warmIndicatorHistory

        const loadCandles = async (kind: CandleLoad, cursor?: number) => {
            if (isFetching || signal.aborted) return
            isFetching = true
            const hadGap = refreshGap
            let extendedHistory = false
            try {
                const query = new URLSearchParams({
                    symbol: selectedPair, interval, isTestnet: String(isTestnet), _t: String(Date.now()),
                })
                if (kind === 'initial' && initialWindow) {
                    query.set('start', String(initialWindow.start * 1000))
                    if (initialEnd !== undefined) query.set('end', String(initialEnd - 1))
                } else if (kind === 'older' || kind === 'newer') {
                    query.set(kind === 'older' ? 'before' : 'after', String(cursor))
                } else if (kind === 'refresh' && candles.length) {
                    const newest = candles[candles.length - 1].time * 1000
                    query.set('start', String(Math.max(0, (hadGap?.from ?? newest) - 2 * step)))
                }
                const response = await fetch(`/api/candles?${query}`, { signal })
                if (!response.ok) throw new Error('Failed to fetch candles')
                const page: ChartCandle[] = await response.json()
                if (signal.aborted) return

                if (kind === 'older' && !page.length) reachedOldest = true
                if (kind === 'newer' && (!page.length || (page[page.length - 1].time + intervalSeconds) * 1000 > Date.now())) {
                    followingLatest = true
                }
                if (kind !== 'initial' && !page.length) return

                const viewport = kind === 'older' || kind === 'newer' ? timeScale.getVisibleLogicalRange() : null
                const anchor = candles[0]?.time ?? tradeSeriesRef.current?.data()[0]?.time
                const previousIndex = viewport && anchor !== undefined ? timeScale.timeToIndex(anchor) : null
                const byTime = new Map(candles.map(candle => [candle.time, candle]))
                for (const candle of page) byTime.set(candle.time, liveBars.get(candle.time) ?? candle)
                const oldest = candles[0]?.time
                candles = [...byTime.values()].sort((a, b) => a.time - b.time)
                extendedHistory = oldest !== undefined && candles[0]?.time < oldest
                if (kind === 'refresh' && hadGap && refreshGap === hadGap && page.at(-1)!.time * 1000 >= hadGap.through) {
                    refreshGap = undefined
                }

                candleHistoryRef.current = candles
                series.setData(candles)
                updateIndicatorData(plottedIndicators.current, candles)
                setCandleNotice(candles.length ? null : 'No candles for this timeframe')

                if (viewport && previousIndex !== null && anchor !== undefined) {
                    const nextIndex = timeScale.timeToIndex(anchor)
                    if (nextIndex !== null) {
                        const shift = nextIndex - previousIndex
                        timeScale.setVisibleLogicalRange({ from: viewport.from + shift, to: viewport.to + shift })
                    }
                }
                if (kind === 'initial') fitHoldingRef.current?.()
                loaded = true
            } catch (error) {
                if (!signal.aborted) {
                    if (!candles.length) setCandleNotice('Candle data unavailable')
                    console.error('Error fetching candles:', error)
                }
            } finally {
                isFetching = false
                if (!signal.aborted) {
                    if (kind === 'initial') setIsLoading(false)
                    startLive()
                    if (kind !== 'older' || extendedHistory) warmIndicatorHistory()
                }
            }
        }

        const extendOnPan = (range: LogicalRange | null) => {
            if (!loaded || isFetching || signal.aborted || !range) return
            const bars = series.barsInLogicalRange(range) ?? tradeSeriesRef.current?.barsInLogicalRange(range)
            if (!bars) return
            const before = candles.length ? candles[0].time * 1000 : (initialWindow?.start ?? 0) * 1000
            const after = candles.length ? candles[candles.length - 1].time * 1000 + step : initialEnd ?? 0
            if (bars.barsBefore < 20 && !reachedOldest && before > 0) {
                void loadCandles('older', before)
            } else if (bars.barsAfter < 20 && !followingLatest && after > 0 && after <= Date.now()) {
                void loadCandles('newer', after)
            }
        }

        timeScale.subscribeVisibleLogicalRangeChange(extendOnPan)
        const timer = setTimeout(() => loadCandles('initial'), 500)
        const intervalId = setInterval(() => {
            if (!loaded) void loadCandles('initial')
            else if (followingLatest) void loadCandles('refresh')
        }, 60000)
        return () => {
            clearTimeout(timer)
            clearInterval(intervalId)
            controller.abort()
            stopLive?.()
            warmIndicatorHistoryRef.current = null
            timeScale.unsubscribeVisibleLogicalRangeChange(extendOnPan)
        }
    }, [selectedPair, interval, intervalSeconds, isTestnet, holdingStart, holdingEnd, historical])

    useEffect(() => {
        const series = candleSeriesRef.current
        if (!series || !liveEntry) return

        const priceLine = series.createPriceLine({
            price: liveEntry.price, title: liveEntry.title, color: liveEntry.color,
            lineStyle: LineStyle.Solid,
            lineWidth: 3,
            axisLabelVisible: true,
        })
        series.applyOptions({
            autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
                const info = original()
                if (info?.priceRange) {
                    info.priceRange.minValue = Math.min(info.priceRange.minValue, liveEntry.price)
                    info.priceRange.maxValue = Math.max(info.priceRange.maxValue, liveEntry.price)
                }
                return info
            },
        })

        return () => {
            if (candleSeriesRef.current !== series) return
            series.removePriceLine(priceLine)
            series.applyOptions({ autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => original() })
        }
    }, [liveEntry])

    useEffect(() => {
        const chart = chartRef.current
        const series = tradeSeriesRef.current
        if (!chart || !series || !fill) return

        const points: TradeChartPoint[] = historyLevels.map(({ time, price, kind, title }) => ({
            time: candleBucket(time, intervalSeconds) as UTCTimestamp,
            price, kind, label: title + ' ' + formatPrice.format(price),
        })).sort((a, b) => a.time - b.time)
        if (points.length === 0) return

        const valuesByTime = new Map(points.map(point => [point.time, { time: point.time, value: point.price }]))
        series.setData([...valuesByTime.values()])
        const overlay = createTradeOverlay(chart, series, points, fill.side)
        series.attachPrimitive(overlay)

        return () => {
            if (tradeSeriesRef.current !== series) return
            series.detachPrimitive(overlay)
            series.setData([])
        }
    }, [fill, historyLevels, intervalSeconds])

    useEffect(() => {
        const chart = chartRef.current
        const series = candleSeriesRef.current
        if (!chart || !series || !selection) return
        series.priceScale().applyOptions({ autoScale: true })
        const timeScale = chart.timeScale()
        if (holdingStart === undefined || holdingEnd === undefined) {
            const focusLatest = () => timeScale.scrollToPosition(0, false)
            fitHoldingRef.current = focusLatest
            focusLatest()
            return () => { fitHoldingRef.current = null }
        }

        const startTime = candleBucket(holdingStart, intervalSeconds) as UTCTimestamp
        const endTime = candleBucket(holdingEnd, intervalSeconds) as UTCTimestamp
        const fit = () => {
            const start = timeScale.timeToIndex(startTime, true)
            const end = timeScale.timeToIndex(endTime, true)
            if (start === null || end === null) return
            const padding = holdingPadding(end - start)
            timeScale.setVisibleLogicalRange({ from: start - padding, to: end + padding })
        }
        fitHoldingRef.current = fit
        fit()
        return () => { fitHoldingRef.current = null }
    }, [selection, holdingStart, holdingEnd, intervalSeconds])

    return (
        <Card className="bg-slate-900 border-slate-800 col-span-2 flex flex-col h-full">
            <CardHeader className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 space-y-0 px-3 pb-4 sm:px-6 border-b border-slate-800/50">
                <div className="flex shrink-0 flex-col">
                    <CardTitle className="text-slate-100 text-lg font-semibold tracking-tight">
                        {selectedPair} / USD
                    </CardTitle>
                    <span className="text-xs text-slate-500 font-mono mt-1">Technical Analysis</span>
                </div>

                <div className="flex min-w-0 flex-wrap items-center gap-3">
                    {/* Timeframe Selector */}
                    <div className="flex bg-slate-950/50 rounded-lg p-1 border border-slate-800">
                        {chartTimeframes.map(timeframe => (
                            <button
                                key={timeframe}
                                aria-pressed={interval === timeframe}
                                onClick={() => setTimeframeChoice({ interval: timeframe, selection })}
                                className={`px-2 py-1.5 text-xs font-medium sm:px-3 rounded-md transition-all duration-200 ${interval === timeframe
                                    ? 'bg-slate-800 text-white shadow-sm'
                                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
                                    }`}
                            >
                                {timeframe}
                            </button>
                        ))}
                    </div>
                    {holding && !viewingLatest && (
                        <button
                            type="button"
                            onClick={() => setLatestSelection(selection)}
                            className="rounded-md border border-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
                        >
                            Latest
                        </button>
                    )}

                    <div className="h-6 w-px bg-slate-800 mx-1 hidden sm:block" />

                    <ChartIndicatorControls indicators={indicators} onChange={setSavedIndicators} />
                </div>
            </CardHeader>
            <CardContent className="flex-1 min-h-0 p-0 relative">
                {(levels.length > 0 || splitEntry || incompleteEntry) && (
                    <div role="group" aria-label="Position and fill levels" className="pointer-events-none absolute left-3 right-20 top-3 z-20 flex flex-wrap gap-2">
                        {splitEntry && (
                            <details className="pointer-events-auto rounded-md border border-slate-700 bg-slate-950/95 px-2.5 py-1.5 text-xs shadow-sm">
                                <summary className="cursor-pointer font-semibold" style={{ color: entryLevels[0].color }}>
                                    {entryLevels.length} entry fills · {formatSize.format(matchedSize)} {selectedPair}
                                </summary>
                                <ul className="mt-2 max-h-32 space-y-1 overflow-y-auto font-mono text-slate-100">
                                    {entryLevels.map(({ time, price, size }, index) => (
                                        <li key={index} className="flex gap-3">
                                            <time dateTime={new Date(time * 1000).toISOString()} className="text-slate-400">
                                                {formatFillTime.format(time * 1000)}
                                            </time>
                                            <span>{formatPrice.format(price)}</span>
                                            <span>{formatSize.format(size)} {selectedPair}</span>
                                        </li>
                                    ))}
                                </ul>
                            </details>
                        )}
                        {levels.map(({ title, price, size, color }) => (
                            <div key={title} className="flex items-center gap-2 rounded-md border border-slate-700 bg-slate-950/95 px-2.5 py-1.5 text-xs shadow-sm">
                                <span className="font-semibold" style={{ color }}>{title}</span>
                                <span className="font-mono text-slate-100">{formatPrice.format(price)}</span>
                                {Number.isFinite(size) && size > 0 && (
                                    <span className="text-slate-300">{formatSize.format(size)} {selectedPair}</span>
                                )}
                            </div>
                        ))}
                        {incompleteEntry && (
                            <span className="self-center rounded bg-slate-950/95 px-2 py-1 text-xs text-slate-300">
                                {entryLevels.length ? 'Entry history incomplete' : 'Entry unavailable'}
                            </span>
                        )}
                    </div>
                )}
                {isLoading && (
                    <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-900/50 backdrop-blur-[1px]">
                        <Loader2 className="h-8 w-8 animate-spin text-indigo-500" />
                    </div>
                )}
                {!isLoading && candleNotice && (
                    <div role="status" className={fill
                        ? "pointer-events-none absolute inset-x-0 bottom-8 z-10 text-center text-sm text-slate-400"
                        : "pointer-events-none absolute inset-0 z-10 grid place-items-center text-sm text-slate-400"}>
                        {candleNotice}
                    </div>
                )}
                <div ref={chartContainerRef} className="h-full w-full" />
            </CardContent>
        </Card>
    )
}
