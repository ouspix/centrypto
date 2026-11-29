import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { TechnicalChart } from '@/components/TechnicalChart'
import { vi, describe, it, expect, beforeEach } from 'vitest'
import { createChart, LineSeries, type UTCTimestamp } from 'lightweight-charts'
import { openLiveChartCandles } from '@/lib/chart-live-candles'
import { INDICATOR_STORAGE_KEY } from '@/lib/chart-indicators'

vi.mock('@/lib/chart-live-candles', () => ({ openLiveChartCandles: vi.fn(() => vi.fn()) }))

// Mock TradingContext
const mockUseTrading = vi.fn()
vi.mock('@/context/TradingContext', () => ({
    useTrading: () => mockUseTrading(),
}))

describe('TechnicalChart', () => {
    beforeEach(() => {
        vi.clearAllMocks()
        localStorage.removeItem(INDICATOR_STORAGE_KEY)
        mockUseTrading.mockReturnValue({ selectedPair: 'SOL' })
        global.fetch = vi.fn()
    })

    it('renders chart container and initializes chart', async () => {
        (global.fetch as any).mockResolvedValue({
            json: async () => ([
                { t: 1000, o: 10, h: 12, l: 9, c: 11 }
            ])
        })

        render(<TechnicalChart />)

        expect(screen.getByText('SOL / USD')).toBeDefined()
        expect(screen.getByText('Technical Analysis')).toBeDefined()

        await waitFor(() => {
            expect(createChart).toHaveBeenCalled()
        })
    })

    it('draws and replaces entry lines as the selected position changes', () => {
        const { rerender } = render(<TechnicalChart position={{ entryPx: '105', szi: '2' }} />)
        const chart = vi.mocked(createChart).mock.results[0].value
        const series = vi.mocked(chart.addSeries).mock.results[0].value
        expect(series.createPriceLine).toHaveBeenLastCalledWith(expect.objectContaining({ price: 105, title: 'Long entry' }))

        mockUseTrading.mockReturnValue({ selectedPair: 'ETH' })
        rerender(<TechnicalChart position={{ entryPx: '3200', szi: '-1' }} />)
        expect(series.removePriceLine).toHaveBeenCalledTimes(1)
        expect(series.createPriceLine).toHaveBeenLastCalledWith(expect.objectContaining({ price: 3200, title: 'Short entry' }))

        rerender(<TechnicalChart />)
        expect(series.removePriceLine).toHaveBeenCalledTimes(2)
        expect(series.createPriceLine).toHaveBeenCalledTimes(2)
    })

    it('keeps exact position and fill prices visible when candles are missing', async () => {
        vi.mocked(fetch).mockImplementation(async () => new Response('[]'))
        const position = { entryPx: '0.00001234', szi: '-2.5' }
        const { rerender } = render(<TechnicalChart position={position} selection={{}} />)
        expect(await screen.findByText('No candles for this timeframe')).toBeInTheDocument()
        const legend = screen.getByRole('group', { name: 'Position and fill levels' })
        expect(within(legend).getByText('Short entry')).toBeInTheDocument()
        expect(within(legend).getByText('$0.00001234')).toBeInTheDocument()
        expect(within(legend).getByText('2.5 SOL')).toBeInTheDocument()

        rerender(<TechnicalChart selection={{ fill: {
            side: 'long', status: 'open', size: 2.5, entries: [{ price: 0.000013, time: 7200, size: 2.5 }], exit: null,
        } }} />)
        expect(within(legend).getByText('Long entry')).toBeInTheDocument()
        expect(within(legend).getByText('$0.000013')).toBeInTheDocument()
        expect(within(legend).queryByText('Short entry')).toBeNull()
        const chart = vi.mocked(createChart).mock.results[0].value
        const tradeIndex = vi.mocked(chart.addSeries).mock.calls.findIndex(([, options]: Parameters<typeof chart.addSeries>) =>
            typeof options === 'object' && options !== null && 'lineVisible' in options
        )
        const series = vi.mocked(chart.addSeries).mock.results[tradeIndex].value
        expect(series.setData).toHaveBeenLastCalledWith([{ time: 7200, value: 0.000013 }])
        expect(series.attachPrimitive).toHaveBeenCalledOnce()

        rerender(<TechnicalChart selection={{ fill: {
            side: 'short', status: 'closed', size: 2.5,
            entries: [{ price: 0.000014, time: 7200, size: 2 }, { price: 0.000015, time: 7205, size: 0.5 }],
            exit: { price: 0.000012, time: 7250, size: 2.5 },
        } }} />)
        expect(within(legend).getByText('2 entry fills · 2.5 SOL')).toBeInTheDocument()
        expect(within(legend).getByText('$0.000014')).toBeInTheDocument()
        expect(within(legend).getByText('$0.000015')).toBeInTheDocument()
        expect(within(legend).getByText('Exit')).toBeInTheDocument()
        // Executions in the same bar share the anchor without creating duplicate series times.
        expect(series.setData).toHaveBeenLastCalledWith([{ time: 7200, value: 0.000012 }])
        expect(series.detachPrimitive).toHaveBeenCalledOnce()
        expect(series.attachPrimitive).toHaveBeenCalledTimes(2)
    })

    it('chooses a resolution for the selected holding and keeps a manual override until the next selection', async () => {
        vi.mocked(fetch).mockImplementation(async () => new Response('[]'))
        const start = Math.floor(Date.now() / 1000) - 9 * 86400
        const closed = {
            fill: {
                side: 'long', status: 'closed', size: 2,
                entries: [{ price: 100, time: start, size: 2 }], exit: { price: 103, time: start + 30 * 60, size: 2 },
            },
        } as const
        const selection = { fill: { ...closed.fill, entries: [...closed.fill.entries] } }
        const { rerender } = render(<TechnicalChart selection={selection} />)
        expect(screen.getByRole('button', { name: '1m' })).toHaveAttribute('aria-pressed', 'true')
        await waitFor(() => expect(fetch).toHaveBeenCalledWith(expect.stringContaining('interval=1m'), expect.anything()))
        const candleRequest = new URL(vi.mocked(fetch).mock.calls[0][0] as string, 'http://localhost')
        expect(Number(candleRequest.searchParams.get('start'))).toBeLessThan(start * 1000)
        expect(Number(candleRequest.searchParams.get('end'))).toBeGreaterThan((start + 30 * 60) * 1000)
        expect(Number(candleRequest.searchParams.get('end')) - Number(candleRequest.searchParams.get('start')))
            .toBe(6 * 3600000 - 1)
        const chart = vi.mocked(createChart).mock.results[0].value
        expect(vi.mocked(chart.timeScale).mock.results.at(-1)?.value.setVisibleLogicalRange)
            .toHaveBeenCalledWith({ from: 2, to: 18 })

        fireEvent.click(screen.getByRole('button', { name: '5m' }))
        rerender(<TechnicalChart selection={selection} />)
        expect(screen.getByRole('button', { name: '5m' })).toHaveAttribute('aria-pressed', 'true')

        rerender(<TechnicalChart selection={{}} liveHolding={{ start, end: start + 7 * 86400 }} />)
        expect(screen.getByRole('button', { name: '4h' })).toHaveAttribute('aria-pressed', 'true')
        rerender(<TechnicalChart selection={{}} liveHolding={{ start: start - 30 * 86400, end: start + 7 * 86400 }} />)
        expect(screen.getByRole('button', { name: '1d' })).toHaveAttribute('aria-pressed', 'true')
    })

    it('adds a custom SMA, plots live candles, edits its color, and saves visibility', async () => {
        const bar = (time: number, close: number) => ({
            time: time as UTCTimestamp, open: close, high: close, low: close, close, volume: 5,
        })
        vi.mocked(fetch).mockImplementation(async () => Response.json([bar(3600, 10), bar(7200, 14)]))
        const { unmount } = render(<TechnicalChart />)
        await waitFor(() => expect(openLiveChartCandles).toHaveBeenCalledWith('SOL', '1h', false, expect.any(Function)))

        fireEvent.click(screen.getByRole('button', { name: 'Add indicator' }))
        fireEvent.change(screen.getByLabelText('Period (bars)'), { target: { value: '2' } })
        fireEvent.change(screen.getByLabelText('Line color'), { target: { value: '#f43f5e' } })
        fireEvent.click(screen.getByRole('button', { name: /^Add$/ }))
        expect(screen.getByRole('button', { name: 'SMA 2' })).toHaveAttribute('aria-pressed', 'true')

        const chart = vi.mocked(createChart).mock.results[0].value
        const addSeries = vi.mocked(chart.addSeries)
        expect(addSeries).toHaveBeenLastCalledWith(LineSeries, expect.objectContaining({ color: '#f43f5e', title: 'SMA 2' }), 0)
        const plot = addSeries.mock.results.at(-1)!.value
        expect(plot.setData).toHaveBeenLastCalledWith([{ time: 7200, value: 12 }])

        const onCandle = vi.mocked(openLiveChartCandles).mock.calls[0][3]
        act(() => onCandle(bar(7200, 18)))
        expect(plot.update).toHaveBeenLastCalledWith({ time: 7200, value: 14 })
        act(() => onCandle(bar(10800, 22)))
        expect(plot.update).toHaveBeenLastCalledWith({ time: 10800, value: 20 })
        expect(addSeries.mock.results[0].value.update).toHaveBeenLastCalledWith(bar(10800, 22))

        fireEvent.click(screen.getByRole('button', { name: 'Edit SMA 2' }))
        fireEvent.change(screen.getByLabelText('Line color'), { target: { value: '#00aaff' } })
        fireEvent.click(screen.getByRole('button', { name: /^Save$/ }))
        expect(plot.applyOptions).toHaveBeenLastCalledWith(expect.objectContaining({ color: '#00aaff' }))

        fireEvent.click(screen.getByRole('button', { name: 'SMA 2' }))
        expect(chart.removeSeries).toHaveBeenLastCalledWith(plot)
        expect(screen.getByRole('button', { name: 'SMA 2' })).toHaveAttribute('aria-pressed', 'false')

        const stopLive = vi.mocked(openLiveChartCandles).mock.results[0].value
        unmount()
        expect(stopLive).toHaveBeenCalledOnce()
        render(<TechnicalChart />)
        expect(screen.getByRole('button', { name: 'SMA 2' })).toHaveAttribute('aria-pressed', 'false')
        fireEvent.click(screen.getByRole('button', { name: 'Edit SMA 2' }))
        expect(screen.getByLabelText('Line color')).toHaveValue('#00aaff')
        fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
        expect(screen.queryByRole('button', { name: 'SMA 2' })).toBeNull()
    })

    it('loads older history for RSI and draws configurable guides in its own pane', async () => {
        const bar = (time: number, close: number) => ({ time, open: close, high: close, low: close, close, volume: 5 })
        const older = [bar(3600, 10), bar(7200, 11)]
        const recent = [bar(10800, 12), bar(14400, 15)]
        vi.mocked(fetch).mockImplementation(async input =>
            Response.json(String(input).includes('before=') ? older : recent)
        )
        render(<TechnicalChart />)
        await waitFor(() => expect(openLiveChartCandles).toHaveBeenCalled())

        fireEvent.click(screen.getByRole('button', { name: 'Add indicator' }))
        fireEvent.change(screen.getByLabelText('Indicator'), { target: { value: 'rsi' } })
        fireEvent.change(screen.getByLabelText('Period (bars)'), { target: { value: '3' } })
        fireEvent.click(screen.getByRole('button', { name: /^Add$/ }))

        const chart = vi.mocked(createChart).mock.results[0].value
        const addSeries = vi.mocked(chart.addSeries)
        expect(addSeries).toHaveBeenLastCalledWith(LineSeries, expect.objectContaining({ title: 'RSI 3' }), 1)
        const plot = addSeries.mock.results.at(-1)!.value
        await waitFor(() => expect(plot.setData).toHaveBeenLastCalledWith([{ time: 14400, value: 100 }]))
        expect(fetch).toHaveBeenCalledWith(expect.stringContaining('before=10800000'), expect.anything())
        expect(plot.createPriceLine).toHaveBeenNthCalledWith(1, expect.objectContaining({ price: 30, axisLabelVisible: true }))
        expect(plot.createPriceLine).toHaveBeenNthCalledWith(2, expect.objectContaining({ price: 70, axisLabelVisible: true }))

        fireEvent.click(screen.getByRole('button', { name: 'Edit RSI 3' }))
        fireEvent.change(screen.getByLabelText('Lower level'), { target: { value: '75' } })
        const save = screen.getByRole('button', { name: /^Save$/ })
        expect(save).toBeDisabled()
        fireEvent.change(screen.getByLabelText('Lower level'), { target: { value: '0' } })
        fireEvent.change(screen.getByLabelText('Upper level'), { target: { value: '81.5' } })
        fireEvent.change(screen.getByLabelText('Upper level color'), { target: { value: '#cc44dd' } })
        fireEvent.click(save)

        const [lower, upper] = vi.mocked(plot.createPriceLine).mock.results
        expect(lower.value.applyOptions).toHaveBeenLastCalledWith(expect.objectContaining({ price: 0 }))
        expect(upper.value.applyOptions).toHaveBeenLastCalledWith(expect.objectContaining({ price: 81.5, color: '#cc44dd' }))
        expect(chart.removeSeries).not.toHaveBeenCalled()
    })

    it('keeps the holding candles while loading additional pages in either direction', async () => {
        const at = Math.floor(Date.now() / 60000) * 60 - 86400
        const point = (time: number) => ({ time, open: 100, high: 102, low: 99, close: 101, volume: 5 })
        const tradeBar = point(at)
        const olderBar = point(at - 60)
        const newerBar = point(at + 60)
        vi.mocked(fetch).mockImplementation(async input => {
            const query = new URL(String(input), 'http://localhost').searchParams
            return Response.json([query.has('before') ? olderBar : query.has('after') ? newerBar : tradeBar])
        })
        render(<TechnicalChart selection={{ fill: {
            side: 'long', status: 'open', size: 2, entries: [{ price: 100, time: at, size: 2 }], exit: null,
        } }} />)
        const chart = vi.mocked(createChart).mock.results[0].value
        const series = vi.mocked(chart.addSeries).mock.results[0].value
        const scale = vi.mocked(chart.timeScale).mock.results[0].value
        const handlePan = vi.mocked(scale.subscribeVisibleLogicalRangeChange).mock.calls[0][0]
        const nearEdge = vi.mocked(series.barsInLogicalRange)
        await waitFor(() => expect(series.setData).toHaveBeenLastCalledWith([tradeBar]))

        nearEdge.mockReturnValue({ barsBefore: 6, barsAfter: 100 })
        handlePan({ from: -2, to: 10 })
        await waitFor(() => expect(series.setData).toHaveBeenLastCalledWith([olderBar, tradeBar]))
        expect(fetch).toHaveBeenCalledWith(expect.stringContaining(`before=${at * 1000}`), expect.anything())

        nearEdge.mockReturnValue({ barsBefore: 100, barsAfter: 6 })
        handlePan({ from: 10, to: 20 })
        await waitFor(() => expect(series.setData).toHaveBeenLastCalledWith([olderBar, tradeBar, newerBar]))
        expect(fetch).toHaveBeenCalledWith(expect.stringContaining(`after=${(at + 60) * 1000}`), expect.anything())
    })
})
