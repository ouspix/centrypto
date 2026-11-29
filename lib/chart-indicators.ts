import type { CandlestickData, UTCTimestamp } from 'lightweight-charts'

export type ChartCandle = CandlestickData<UTCTimestamp> & { volume: number }
export type IndicatorPoint = { time: UTCTimestamp; value: number; color?: string }

export type RsiIndicatorOptions = {
    kind: 'rsi'; period: number; color: string
    lowerLevel: number; upperLevel: number; lowerColor: string; upperColor: string
}

export type IndicatorOptions =
    | { kind: 'volume'; color: string; byDirection: boolean }
    | { kind: 'sma' | 'ema'; period: number; color: string }
    | RsiIndicatorOptions
    | { kind: 'bb'; period: number; deviations: number; color: string; upperColor: string; lowerColor: string }
    | { kind: 'macd'; period: number; slowPeriod: number; signalPeriod: number; color: string; signalColor: string; histogramColor: string }

export type ChartIndicator = IndicatorOptions & { id: number; visible: boolean }
export type IndicatorKind = IndicatorOptions['kind']

export const MAX_INDICATOR_PERIOD = 5000
export const INDICATOR_STORAGE_KEY = 'centrypto:chart-indicators:v1'

export const INDICATOR_NAMES: Record<IndicatorKind, string> = {
    volume: 'Volume',
    sma: 'Simple Moving Average (SMA)',
    ema: 'Exponential Moving Average (EMA)',
    bb: 'Bollinger Bands (BB)',
    rsi: 'Relative Strength Index (RSI)',
    macd: 'MACD',
}

export const INDICATOR_DEFAULTS: { [K in IndicatorKind]: IndicatorOptions & { kind: K } } = {
    volume: { kind: 'volume', color: '#26a69a', byDirection: true },
    sma: { kind: 'sma', period: 20, color: '#3b82f6' },
    ema: { kind: 'ema', period: 20, color: '#2dd4bf' },
    bb: { kind: 'bb', period: 20, deviations: 2, color: '#a78bfa', upperColor: '#818cf8', lowerColor: '#818cf8' },
    rsi: { kind: 'rsi', period: 14, color: '#c084fc', lowerLevel: 30, upperLevel: 70, lowerColor: '#2dd4bf', upperColor: '#fb7185' },
    macd: { kind: 'macd', period: 12, slowPeriod: 26, signalPeriod: 9, color: '#38bdf8', signalColor: '#fb923c', histogramColor: '#64748b' },
}

export const DEFAULT_CHART_INDICATORS: ChartIndicator[] = [
    { ...INDICATOR_DEFAULTS.volume, id: 1, visible: true },
    { ...INDICATOR_DEFAULTS.sma, id: 2, visible: false },
    { ...INDICATOR_DEFAULTS.sma, id: 3, visible: false, period: 50, color: '#f59e0b' },
]

export function indicatorLabel(options: IndicatorOptions): string {
    switch (options.kind) {
        case 'volume': return 'Vol'
        case 'bb': return `BB ${options.period}/${options.deviations}`
        case 'macd': return `MACD ${options.period}/${options.slowPeriod}/${options.signalPeriod}`
        default: return `${options.kind.toUpperCase()} ${options.period}`
    }
}

export function indicatorReadyBars(options: IndicatorOptions): number {
    switch (options.kind) {
        case 'volume': return 1
        case 'rsi': return options.period + 1
        case 'macd': return options.slowPeriod + options.signalPeriod - 1
        default: return options.period
    }
}

const isPeriod = (value: number) => Number.isInteger(value) && value >= 1 && value <= MAX_INDICATOR_PERIOD
const isColor = (value: unknown) => typeof value === 'string' && /^#[\da-f]{6}$/i.test(value)

export function validIndicator(options: IndicatorOptions): boolean {
    if (!options || !Object.hasOwn(INDICATOR_DEFAULTS, options.kind) || !isColor(options.color)) return false
    if (options.kind === 'volume') return typeof options.byDirection === 'boolean'
    if (!isPeriod(options.period)) return false
    if (options.kind === 'rsi') {
        const { lowerLevel, upperLevel, lowerColor, upperColor } = options
        return Number.isFinite(lowerLevel) && Number.isFinite(upperLevel)
            && lowerLevel >= 0 && upperLevel <= 100 && lowerLevel < upperLevel
            && isColor(lowerColor) && isColor(upperColor)
    }
    if (options.kind === 'bb') {
        return Number.isFinite(options.deviations) && options.deviations >= 0.1 && options.deviations <= 10
            && isColor(options.upperColor) && isColor(options.lowerColor)
    }
    if (options.kind === 'macd') {
        return isPeriod(options.slowPeriod) && options.slowPeriod > options.period && isPeriod(options.signalPeriod)
            && isColor(options.signalColor) && isColor(options.histogramColor)
    }
    return true
}

export function readChartIndicators(raw: string): ChartIndicator[] | undefined {
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return
    const ids = new Set<number>()
    const indicators: ChartIndicator[] = []
    for (const saved of parsed) {
        const indicator = saved?.kind === 'rsi' ? { ...INDICATOR_DEFAULTS.rsi, ...saved } : saved
        if (!validIndicator(indicator) || !Number.isSafeInteger(indicator.id) || indicator.id < 1
            || ids.has(indicator.id) || typeof indicator.visible !== 'boolean') return
        ids.add(indicator.id)
        indicators.push(indicator)
    }
    return indicators
}

function exponentialAverage(values: readonly number[], period: number): number[] {
    const averages: number[] = []
    const alpha = 2 / (period + 1)
    let average = 0
    for (let i = 0; i < values.length; i++) {
        if (i < period) {
            average += values[i] / period
            if (i < period - 1) continue
        } else {
            average += (values[i] - average) * alpha
        }
        averages.push(average)
    }
    return averages
}

export function calculateIndicator(candles: readonly ChartCandle[], options: IndicatorOptions): IndicatorPoint[][] {
    if (options.kind === 'volume') {
        return [candles.map(({ time, volume, open, close }) => ({
            time, value: volume,
            color: options.byDirection ? (close >= open ? '#22c55e80' : '#ef444480') : options.color,
        }))]
    }

    const { period } = options
    const closes = candles.map(candle => candle.close)
    const points = (values: readonly number[], start: number) =>
        values.map((value, index) => ({ time: candles[start + index].time, value }))

    if (options.kind === 'ema') return [points(exponentialAverage(closes, period), period - 1)]
    if (options.kind === 'macd') {
        const fast = exponentialAverage(closes, period)
        const slow = exponentialAverage(closes, options.slowPeriod)
        const macd = slow.map((value, index) => fast[index + options.slowPeriod - period] - value)
        const signal = exponentialAverage(macd, options.signalPeriod)
        const histogram = signal.map((value, index) => macd[index + options.signalPeriod - 1] - value)
        const start = options.slowPeriod - 1
        return [points(macd, start), points(signal, start + options.signalPeriod - 1), points(histogram, start + options.signalPeriod - 1)]
    }
    if (options.kind === 'rsi') {
        const values: number[] = []
        let averageGain = 0
        let averageLoss = 0
        for (let i = 1; i < closes.length; i++) {
            const change = closes[i] - closes[i - 1]
            const gain = Math.max(change, 0)
            const loss = Math.max(-change, 0)
            if (i <= period) {
                averageGain += gain / period
                averageLoss += loss / period
                if (i < period) continue
            } else {
                averageGain += (gain - averageGain) / period
                averageLoss += (loss - averageLoss) / period
            }
            values.push(averageGain + averageLoss === 0 ? 50 : 100 * (averageGain / (averageGain + averageLoss)))
        }
        return [points(values, period)]
    }

    const middle: number[] = []
    const upper: number[] = []
    const lower: number[] = []
    const origin = closes[0] ?? 0
    let sum = 0
    let squared = 0
    for (let i = 0; i < closes.length; i++) {
        const current = closes[i] - origin
        sum += current
        if (options.kind === 'bb') squared += current * current
        if (i >= period) {
            const leaving = closes[i - period] - origin
            sum -= leaving
            if (options.kind === 'bb') squared -= leaving * leaving
        }
        if (i < period - 1) continue
        const mean = sum / period
        middle.push(origin + mean)
        if (options.kind === 'bb') {
            const band = options.deviations * Math.sqrt(Math.max(0, squared / period - mean * mean))
            upper.push(origin + mean + band)
            lower.push(origin + mean - band)
        }
    }
    const start = period - 1
    return options.kind === 'bb' ? [points(middle, start), points(upper, start), points(lower, start)] : [points(middle, start)]
}
