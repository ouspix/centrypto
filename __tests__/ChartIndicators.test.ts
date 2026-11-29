import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'
import { calculateIndicator, INDICATOR_DEFAULTS, readChartIndicators, type ChartCandle } from '@/lib/chart-indicators'

const bars = (closes: number[]): ChartCandle[] => closes.map((close, index) => ({
    time: ((index + 1) * 60) as UTCTimestamp, open: close, high: close, low: close, close, volume: 10,
}))

describe('chart indicator calculations', () => {
    it('starts moving averages and bands on the first complete window', () => {
        const candles = bars([2, 4, 8, 16])
        const [sma] = calculateIndicator(candles, { ...INDICATOR_DEFAULTS.sma, period: 2 })
        expect(sma).toEqual([{ time: 120, value: 3 }, { time: 180, value: 6 }, { time: 240, value: 12 }])

        const [ema] = calculateIndicator(candles, { ...INDICATOR_DEFAULTS.ema, period: 2 })
        expect(ema[0]).toEqual({ time: 120, value: 3 })
        expect(ema.at(-1)?.value).toBeCloseTo(115 / 9)

        const [middle, upper, lower] = calculateIndicator(candles, { ...INDICATOR_DEFAULTS.bb, period: 2 })
        expect(middle).toEqual(sma)
        expect(upper.map(point => point.value)).toEqual([5, 10, 20])
        expect(lower.map(point => point.value)).toEqual([1, 2, 4])
    })

    it('uses Wilder smoothing and has a neutral RSI for flat closes', () => {
        const options = { ...INDICATOR_DEFAULTS.rsi, period: 2 }
        const [rsi] = calculateIndicator(bars([10, 12, 11, 12, 11]), options)
        expect(rsi[0].time).toBe(180)
        expect(rsi[0].value).toBeCloseTo(200 / 3)
        expect(rsi[1].value).toBeCloseTo(80)
        expect(rsi[2].value).toBeCloseTo(400 / 9)
        expect(calculateIndicator(bars([10, 10, 10]), options)).toEqual([[{ time: 180, value: 50 }]])
    })

    it('adds guide defaults to saved RSI settings and preserves customized guides', () => {
        const saved = { kind: 'rsi', id: 4, visible: true, period: 4, color: '#8b5cf6' }
        const updated = readChartIndicators(JSON.stringify([saved]))
        expect(updated).toEqual([{
            ...saved, lowerLevel: 30, upperLevel: 70,
            lowerColor: INDICATOR_DEFAULTS.rsi.lowerColor, upperColor: INDICATOR_DEFAULTS.rsi.upperColor,
        }])

        const customized = { ...INDICATOR_DEFAULTS.rsi, ...saved, lowerLevel: 0, upperLevel: 85, upperColor: '#ffffff' }
        expect(readChartIndicators(JSON.stringify([customized]))).toEqual([customized])
    })

    it('aligns MACD, its signal, and its histogram to their warm-up windows', () => {
        const [macd, signal, histogram] = calculateIndicator(bars([2, 4, 8, 16]), {
            ...INDICATOR_DEFAULTS.macd, period: 2, slowPeriod: 3, signalPeriod: 2,
        })
        expect(macd[0].time).toBe(180)
        expect(macd[0].value).toBeCloseTo(5 / 3)
        expect(signal[0].time).toBe(240)
        expect(signal[0].value).toBeCloseTo(37 / 18)
        expect(histogram[0].time).toBe(240)
        expect(histogram[0].value).toBeCloseTo(7 / 18)
    })
})
