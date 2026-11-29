export const CHART_TIMEFRAMES = {
    '1m': { seconds: 60, lookbackBars: 360 },
    '5m': { seconds: 300, lookbackBars: 288 },
    '15m': { seconds: 900, lookbackBars: 672 },
    '1h': { seconds: 3600, lookbackBars: 720 },
    '4h': { seconds: 14400, lookbackBars: 540 },
    '1d': { seconds: 86400, lookbackBars: 365 },
} as const

export type ChartTimeframe = keyof typeof CHART_TIMEFRAMES
export type HoldingRange = { start: number; end: number } // Unix seconds

export const chartTimeframes = Object.keys(CHART_TIMEFRAMES) as ChartTimeframe[]

export function pickHoldingTimeframe({ start, end }: HoldingRange): ChartTimeframe {
    const duration = end - start
    return chartTimeframes.find(timeframe => duration <= CHART_TIMEFRAMES[timeframe].seconds * 90) ?? '1d'
}

export function candleBucket(time: number, seconds: number): number {
    return Math.floor(time / seconds) * seconds
}

export function holdingPadding(bars: number): number {
    return Math.max(8, Math.ceil(bars * 0.1))
}

export function holdingCandleWindow(range: HoldingRange, timeframe: ChartTimeframe, now: number): HoldingRange {
    const { seconds, lookbackBars } = CHART_TIMEFRAMES[timeframe]
    const barsHeld = (candleBucket(range.end, seconds) - candleBucket(range.start, seconds)) / seconds + 1
    const barsAfter = Math.max(holdingPadding(barsHeld), Math.floor((lookbackBars - barsHeld) / 2))
    const end = Math.min(now, candleBucket(range.end, seconds) + (1 + barsAfter) * seconds)
    const start = Math.max(0, Math.ceil(end / seconds) * seconds - lookbackBars * seconds)
    return { start, end }
}
