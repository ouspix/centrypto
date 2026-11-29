import { vi } from 'vitest'
import '@testing-library/jest-dom'

vi.mock('server-only', () => ({}))

// Mock ResizeObserver
global.ResizeObserver = class ResizeObserver {
    observe() { }
    unobserve() { }
    disconnect() { }
}

// Mock fetch
global.fetch = vi.fn()

// Mock lightweight-charts
vi.mock('lightweight-charts', () => ({
    createChart: vi.fn(() => {
        const panes = [{
            getStretchFactor: vi.fn(() => 1),
            setStretchFactor: vi.fn(),
            paneIndex: vi.fn(() => 0),
        }]
        return {
            addSeries: vi.fn((_definition, _options, paneIndex = 0) => {
                const pane = panes[paneIndex] ?? {
                    getStretchFactor: vi.fn(() => 1),
                    setStretchFactor: vi.fn(),
                    paneIndex: vi.fn(() => paneIndex),
                }
                panes[paneIndex] = pane
                return {
                    getPane: vi.fn(() => pane),
                    update: vi.fn(),
                    setData: vi.fn(),
                    data: vi.fn(() => []),
                    barsInLogicalRange: vi.fn(() => null),
                    applyOptions: vi.fn(),
                    createPriceLine: vi.fn(() => ({ applyOptions: vi.fn() })),
                    removePriceLine: vi.fn(),
                    attachPrimitive: vi.fn(),
                    detachPrimitive: vi.fn(),
                    priceScale: vi.fn(() => ({ applyOptions: vi.fn() })),
                }
            }),
            panes: vi.fn(() => panes),
            applyOptions: vi.fn(),
            remove: vi.fn(),
            removeSeries: vi.fn(),
            timeScale: vi.fn(() => ({
                fitContent: vi.fn(),
                scrollToPosition: vi.fn(),
                timeToIndex: vi.fn(() => 10),
                getVisibleLogicalRange: vi.fn(() => null),
                setVisibleLogicalRange: vi.fn(),
                subscribeVisibleLogicalRangeChange: vi.fn(),
                unsubscribeVisibleLogicalRangeChange: vi.fn(),
            })),
        }
    }),
    ColorType: { Solid: 'Solid' },
    CandlestickSeries: 'CandlestickSeries',
    HistogramSeries: 'HistogramSeries',
    LineSeries: 'LineSeries',
    LineStyle: { Solid: 0, Dashed: 2 },
    TickMarkType: { Time: 0, TimeWithSeconds: 1, DayOfMonth: 2, Month: 3, Year: 4 },
}))

// Mock recharts
vi.mock('recharts', async () => {
    const actual = await vi.importActual('recharts')
    return {
        ...actual,
        ResponsiveContainer: ({ children }: { children: any }) => children,
    }
})
