import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { HyperliquidFeed } from "@/components/HyperliquidFeed"
import { DEFAULT_SCREENER_CONFIG } from "@/lib/screener-config"
import { applyDraftScreeningConfig, saveDraftScreeningConfig } from "@/lib/screening-storage"

vi.mock("@/context/TradingContext", () => {
    const setMarketState = vi.fn()
    return {
        useTrading: () => ({ selectedPair: "AAA", setMarketState, setSelectedPair: vi.fn(), isTestnet: false }),
    }
})

const disabledConfig = {
    ...DEFAULT_SCREENER_CONFIG,
    layer1Enabled: false,
    layer2Enabled: false,
    layer3Enabled: false,
    layer4Enabled: false,
}

class MarketSocket {
    static current: MarketSocket
    static readonly OPEN = 1
    readyState = MarketSocket.OPEN
    onmessage?: (event: { data: string }) => void
    constructor() {
        MarketSocket.current = this
    }
    publish(mids: Record<string, string>) {
        this.onmessage?.({ data: JSON.stringify({ channel: "allMids", data: { mids } }) })
    }
    close() {}
}

afterEach(() => {
    cleanup()
    localStorage.clear()
    vi.unstubAllGlobals()
    vi.useRealTimers()
})

it("sorts each column and keeps the selected order on live ticks", async () => {
    saveDraftScreeningConfig(disabledConfig)
    applyDraftScreeningConfig()

    vi.stubGlobal("WebSocket", MarketSocket)
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
        ok: true,
        json: async () => [
            { universe: [{ name: "AAA" }, { name: "BBB" }, { name: "CCC" }] },
            [
                { dayNtlVlm: "1000000", prevDayPx: "5" },
                { dayNtlVlm: "3000000", prevDayPx: "20" },
                { dayNtlVlm: "", prevDayPx: "6" },
            ],
        ],
    }))

    await act(async () => { render(<HyperliquidFeed />) })
    act(() => MarketSocket.current.publish({ AAA: "10", BBB: "20", CCC: "3" }))

    const order = () => screen.getAllByRole("row").slice(1)
        .map(row => within(row).getAllByRole("cell")[0].textContent)
    const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }))

    expect(order()).toEqual(["BBB", "AAA", "CCC"])
    expect(screen.getByRole("columnheader", { name: "Volume 24h" })).toHaveAttribute("aria-sort", "descending")
    click("Volume 24h")
    expect(order()).toEqual(["AAA", "BBB", "CCC"])
    click("Asset")
    expect(order()).toEqual(["AAA", "BBB", "CCC"])
    click("Asset")
    expect(order()).toEqual(["CCC", "BBB", "AAA"])
    click("Price")
    expect(order()).toEqual(["BBB", "AAA", "CCC"])
    click("Price")
    expect(order()).toEqual(["CCC", "AAA", "BBB"])
    act(() => MarketSocket.current.publish({ AAA: "1", BBB: "20", CCC: "3" }))
    expect(order()).toEqual(["AAA", "CCC", "BBB"])
    click("24h %")
    expect(order()).toEqual(["BBB", "CCC", "AAA"])
    expect(screen.getByText("0.00%")).toBeInTheDocument()
    click("24h %")
    expect(order()).toEqual(["AAA", "CCC", "BBB"])
})

it("shows every live market after applying all four steps off and screens again when a step is enabled", async () => {
    vi.useFakeTimers()
    const symbols = Array.from({ length: 20 }, (_, index) => `ASSET${index + 1}`)
    const screenSymbols = vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ symbols: symbols.slice(0, 15).map(symbol => ({ symbol })) }),
    })
    vi.stubGlobal("WebSocket", MarketSocket)
    vi.stubGlobal("fetch", vi.fn(async (url: string, options: RequestInit) => {
        if (url === "/api/screener") return screenSymbols(options)
        return {
            ok: true,
            json: async () => [
                { universe: symbols.map(name => ({ name })) },
                symbols.map(() => ({ dayNtlVlm: "1000000", prevDayPx: "5" })),
            ],
        }
    }))

    await act(async () => { render(<HyperliquidFeed />) })
    act(() => MarketSocket.current.publish(Object.fromEntries(symbols.map(symbol => [symbol, "10"]))))
    await act(() => vi.advanceTimersByTimeAsync(500))
    expect(screen.getByText("15 / 20")).toBeInTheDocument()

    saveDraftScreeningConfig(disabledConfig)
    expect(screen.queryByText("ASSET20")).toBeNull()

    act(() => { applyDraftScreeningConfig() })
    await act(() => vi.advanceTimersByTimeAsync(500))
    expect(screen.getAllByRole("row")).toHaveLength(21) // Includes the header.
    expect(screenSymbols).toHaveBeenCalledTimes(1)

    saveDraftScreeningConfig({ ...disabledConfig, layer1Enabled: true })
    act(() => { applyDraftScreeningConfig() })
    await act(() => vi.advanceTimersByTimeAsync(500))
    expect(screen.getByText("15 / 20")).toBeInTheDocument()
    expect(screenSymbols).toHaveBeenCalledTimes(2)
})
