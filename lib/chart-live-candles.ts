import { WebSocketTransport } from '@nktkas/hyperliquid'
import { candle } from '@nktkas/hyperliquid/api/subscription'
import type { UTCTimestamp } from 'lightweight-charts'
import type { ChartCandle } from './chart-indicators'
import type { ChartTimeframe } from './chart-timeframes'

export function openLiveChartCandles(
    symbol: string, interval: ChartTimeframe, isTestnet: boolean, onCandle: (bar: ChartCandle) => void,
): () => void {
    const transport = new WebSocketTransport({ isTestnet })
    let closed = false
    const stop = () => {
        if (closed) return
        closed = true
        void transport.close().catch(() => undefined)
    }

    void candle({ transport }, { coin: symbol, interval }, event => {
        if (closed) return
        const time = (event.t / 1000) as UTCTimestamp
        const [open, high, low, close, volume] = [event.o, event.h, event.l, event.c, event.v].map(Number)
        if ([time, open, high, low, close, volume].every(Number.isFinite)) {
            onCandle({ time, open, high, low, close, volume })
        }
    }).catch(stop)

    return stop
}
