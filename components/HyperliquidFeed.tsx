"use client"

import { useEffect, useState, useRef, useMemo } from "react"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { useTrading } from "@/context/TradingContext"
import { cn } from "@/lib/utils"
import type { ScreenerConfig } from "@/lib/screener-config"
import {
    readActiveScreeningConfig,
    screeningConfigFromAppliedEventDetail,
    SCREENING_CONFIG_APPLIED_EVENT
} from "@/lib/screening-storage"
import { AlertCircle, ArrowDown, ArrowDownUp, ArrowUp, TrendingUp, TrendingDown } from "lucide-react"

type Ticker = {
    coin: string
    mid: number
    volume24h?: number
    spreadBps?: number
    depthUsd?: number
    volZscore?: number
    retZscore?: number
    change24h?: number
    funding?: number
    openInterest?: number
}

const columns = [
    { key: "coin", label: "Asset" },
    { key: "mid", label: "Price" },
    { key: "change24h", label: "24h %" },
    { key: "volume24h", label: "Volume 24h" },
] as const
type SortKey = (typeof columns)[number]["key"]
type SortDirection = "ascending" | "descending"

function isFiniteNumber(value: number | undefined): value is number {
    return value !== undefined && Number.isFinite(value)
}

export function HyperliquidFeed() {
    const [allTickers, setAllTickers] = useState<Ticker[]>([]) // Raw data from WS
    const [sort, setSort] = useState<{ key: SortKey; direction: SortDirection }>({
        key: "volume24h",
        direction: "descending",
    })
    const [status, setStatus] = useState<"connected" | "disconnected" | "connecting">("disconnected")
    const enrichedDataRef = useRef<Record<string, any>>({})
    const [screeningConfig, setScreeningConfig] = useState<ScreenerConfig | null>(null)
    const wsRef = useRef<WebSocket | null>(null)
    const pingIntervalRef = useRef<NodeJS.Timeout | null>(null)
    const { selectedPair, setSelectedPair, setMarketState, isTestnet } = useTrading()
    const [screenerNotice, setScreenerNotice] = useState<string | null>(null)

    // Load applied screening config. Draft edits do not trigger screening.
    useEffect(() => {
        setScreeningConfig(readActiveScreeningConfig())

        const handleConfigApplied = (e: any) => {
            console.log('[HyperliquidFeed] Config applied event received', e.detail)
            setScreeningConfig(screeningConfigFromAppliedEventDetail(e.detail).config)
        }

        window.addEventListener(SCREENING_CONFIG_APPLIED_EVENT, handleConfigApplied)
        return () => window.removeEventListener(SCREENING_CONFIG_APPLIED_EVENT, handleConfigApplied)
    }, [])

    // Fetch enriched market data (screening metrics)
    useEffect(() => {
        const fetchEnrichedData = async () => {
            try {
                const apiUrl = isTestnet
                    ? "https://api.hyperliquid-testnet.xyz/info"
                    : "https://api.hyperliquid.xyz/info"

                const response = await fetch(apiUrl, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ type: "metaAndAssetCtxs" })
                })

                if (!response.ok) return

                const data = await response.json()
                const enriched: Record<string, any> = {}

                data[0].universe.forEach((asset: any, idx: number) => {
                    const ctx = data[1][idx]
                    enriched[asset.name] = {
                        volume24h: parseFloat(ctx.dayNtlVlm),
                        funding: parseFloat(ctx.funding),
                        openInterest: parseFloat(ctx.openInterest),
                        prevDayPx: parseFloat(ctx.prevDayPx)
                    }
                })

                enrichedDataRef.current = enriched
            } catch (error) {
                console.error("Failed to fetch enriched data", error)
            }
        }

        fetchEnrichedData()
        const interval = setInterval(fetchEnrichedData, 30000) // Refresh every 30s
        return () => clearInterval(interval)
    }, [isTestnet])

    useEffect(() => {
        const connect = () => {
            setStatus("connecting")
            const wsUrl = isTestnet
                ? "wss://api.hyperliquid-testnet.xyz/ws"
                : "wss://api.hyperliquid.xyz/ws"
            const ws = new WebSocket(wsUrl)
            wsRef.current = ws

            ws.onopen = () => {
                setStatus("connected")
                console.log(`Connected to Hyperliquid WS (${isTestnet ? 'TESTNET' : 'MAINNET'}): ${wsUrl}`)

                // Subscribe to allMids
                ws.send(JSON.stringify({
                    method: "subscribe",
                    subscription: { type: "allMids" }
                }))

                // Setup heartbeat
                pingIntervalRef.current = setInterval(() => {
                    if (ws.readyState === WebSocket.OPEN) {
                        ws.send(JSON.stringify({ method: "ping" }))
                    }
                }, 30000)
            }

            ws.onmessage = (event) => {
                const data = JSON.parse(event.data)

                if (data.channel === "allMids") {
                    const mids = data.data.mids
                    const tickerList = Object.entries(mids)
                        .filter(([coin]) => enrichedDataRef.current[coin]) // Only include known perps
                        .map(([coin, mid]) => {
                            const enrichment = enrichedDataRef.current[coin] || {}
                            const currentPrice = parseFloat(mid as string)
                            const prevPrice = enrichment.prevDayPx || currentPrice
                            const change24h = ((currentPrice - prevPrice) / prevPrice) * 100

                            return {
                                coin,
                                mid: currentPrice,
                                volume24h: enrichment.volume24h,
                                change24h,
                                funding: enrichment.funding,
                                openInterest: enrichment.openInterest
                            }
                        })

                    setAllTickers(tickerList) // Store raw WS data

                    // Update current price in context if selected pair is found
                    const currentTicker = tickerList.find(t => t.coin === selectedPair)
                    if (currentTicker) {
                        setMarketState({ pair: selectedPair, price: currentTicker.mid })
                    }
                } else if (data.channel === "pong") {
                    // Pong received
                }
            }

            ws.onclose = () => {
                setStatus("disconnected")
                console.log("Disconnected from Hyperliquid WS")
                if (pingIntervalRef.current) clearInterval(pingIntervalRef.current)
                if (wsRef.current === ws) {
                    console.log("Auto-reconnecting in 5s...")
                    setTimeout(connect, 5000)
                }
            }

            ws.onerror = (error) => {
                console.error("WS Error:", error)
                ws.close()
            }
        }

        console.log(`Initiating connection to ${isTestnet ? 'TESTNET' : 'MAINNET'}...`)
        connect()

        return () => {
            console.log("Cleaning up WebSocket connection for network switch...")
            const currentWs = wsRef.current
            wsRef.current = null

            if (currentWs && currentWs.readyState === WebSocket.OPEN) {
                currentWs.close()
            }
            if (pingIntervalRef.current) {
                clearInterval(pingIntervalRef.current)
                pingIntervalRef.current = null
            }
        }
    }, [selectedPair, setMarketState, isTestnet]) // WebSocket only needs to reconnect on network or pair change, NOT config

    // The screener still returns a capped shortlist with all four layers off.
    const activeScreeningConfig = screeningConfig && (
        screeningConfig.layer1Enabled || screeningConfig.layer2Enabled ||
        screeningConfig.layer3Enabled || screeningConfig.layer4Enabled
    ) ? screeningConfig : null
    const [allowedSymbols, setAllowedSymbols] = useState<Set<string> | null>(null)

    useEffect(() => {
        if (!activeScreeningConfig) {
            setAllowedSymbols(null)
            setScreenerNotice(null)
            return
        }

        const controller = new AbortController()
        const fetchScreenedSymbols = async () => {
            console.log('[HyperliquidFeed] Fetching screened symbols...', { isTestnet })
            try {
                const response = await fetch('/api/screener', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        isTestnet,
                        screeningConfig: activeScreeningConfig
                    }),
                    signal: controller.signal
                })

                if (!response.ok) {
                    const payload = await response.json().catch(() => ({}))
                    if (controller.signal.aborted) return
                    setScreenerNotice(payload.readiness?.message || payload.details || 'Market data not ready')
                    console.error('Failed to fetch screened symbols:', response.statusText)
                    setAllowedSymbols(null)
                    return
                }

                const data = await response.json()
                if (controller.signal.aborted) return
                setScreenerNotice(null)
                console.log('[HyperliquidFeed] Screened symbols fetched:', data.symbols.length)
                setAllowedSymbols(new Set(data.symbols.map((s: any) => s.symbol)))
            } catch (error) {
                if (controller.signal.aborted) return
                console.error('Failed to fetch screened symbols', error)
                setScreenerNotice('Screener is unavailable')
                setAllowedSymbols(null)
            }
        }

        const timeout = setTimeout(fetchScreenedSymbols, 500)

        return () => {
            clearTimeout(timeout)
            controller.abort()
        }
    }, [activeScreeningConfig, isTestnet])

    const filteredTickers = useMemo(() => {
        const { key, direction } = sort
        const order = direction === "ascending" ? 1 : -1
        const visible = activeScreeningConfig && allowedSymbols
            ? allTickers.filter(ticker => allowedSymbols.has(ticker.coin))
            : [...allTickers]

        return visible.sort((a, b) => {
            const byAsset = a.coin.localeCompare(b.coin)
            if (key === "coin") return order * byAsset
            const left = a[key]
            const right = b[key]
            if (!isFiniteNumber(left)) return isFiniteNumber(right) ? 1 : byAsset
            if (!isFiniteNumber(right)) return -1
            return order * (left - right) || byAsset
        })
    }, [activeScreeningConfig, allTickers, allowedSymbols, sort])

    function sortBy(key: SortKey) {
        setSort(current => ({
            key,
            direction: current.key === key
                ? current.direction === "ascending" ? "descending" : "ascending"
                : key === "coin" ? "ascending" : "descending",
        }))
    }

    return (
        <Card className="bg-slate-900 text-slate-100 border-slate-800 flex flex-col" style={{ maxHeight: '80vh' }}>
            <CardHeader className="flex flex-row items-center justify-between pb-3 border-b border-slate-800/50 shrink-0">
                <div className="flex items-center gap-2">
                    <CardTitle className="text-xl font-bold text-blue-400">Market Feed</CardTitle>
                    {screeningConfig && filteredTickers.length < allTickers.length && (
                        <Badge variant="outline" className="text-xs border-cyan-500/30 text-cyan-400 bg-cyan-500/5">
                            {filteredTickers.length} / {allTickers.length}
                        </Badge>
                    )}
                </div>
                <div className="flex gap-2">
                    <Badge variant={isTestnet ? "outline" : "default"} className={isTestnet ? "border-orange-500 text-orange-400 text-sm" : "border-blue-500 text-blue-400 text-sm"}>
                        {isTestnet ? "Testnet" : "Mainnet"}
                    </Badge>
                    <Badge variant={status === "connected" ? "default" : "destructive"} className={status === "connected" ? "bg-green-600 text-sm" : "bg-red-600 text-sm"}>
                        {status}
                    </Badge>
                </div>
            </CardHeader>
            <CardContent className="flex-1 overflow-y-auto p-3 min-h-0">
                {screenerNotice && (
                    <div className="mb-3 flex items-start gap-2 rounded border border-amber-900/60 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                        <span>{screenerNotice}</span>
                    </div>
                )}
                <div role="table" aria-label="Market Feed" className="space-y-1">
                    {/* Header */}
                    <div role="row" className="grid grid-cols-12 gap-2 text-sm font-semibold text-slate-400 mb-2 px-2 sticky top-0 bg-slate-900 pb-2 z-10">
                        {columns.map(({ key, label }) => {
                            const direction = sort.key === key ? sort.direction : undefined
                            const Icon = direction === "ascending" ? ArrowUp : direction === "descending" ? ArrowDown : ArrowDownUp
                            return (
                                <div key={key} role="columnheader" aria-sort={direction} className="col-span-3">
                                    <button
                                        type="button"
                                        onClick={() => sortBy(key)}
                                        className={cn(
                                            "flex w-full items-center gap-1 rounded text-right hover:text-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-400",
                                            key !== "coin" && "justify-end",
                                            direction && "text-sky-300"
                                        )}
                                    >
                                        {label}
                                        <Icon aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                                    </button>
                                </div>
                            )
                        })}
                    </div>

                    {/* Ticker Rows */}
                    {filteredTickers.map((ticker) => (
                        <div
                            key={ticker.coin}
                            role="row"
                            className={cn(
                                "grid grid-cols-12 gap-2 text-sm items-center border-b border-slate-800/50 py-2.5 px-2 last:border-0 cursor-pointer hover:bg-slate-800/50 rounded transition-colors",
                                selectedPair === ticker.coin && "bg-slate-800 border-l-4 border-l-blue-500"
                            )}
                            onClick={() => setSelectedPair(ticker.coin)}
                        >
                            <span role="cell" className="col-span-3 font-bold text-slate-200 text-base">{ticker.coin}</span>
                            <span role="cell" className="col-span-3 text-right font-mono text-blue-300 text-base">
                                {isFiniteNumber(ticker.mid) ? `$${ticker.mid.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "N/A"}
                            </span>
                            <span role="cell" className={cn(
                                "col-span-3 text-right font-semibold flex items-center justify-end gap-1 text-sm",
                                isFiniteNumber(ticker.change24h) && ticker.change24h !== 0
                                    ? ticker.change24h > 0 ? "text-green-400" : "text-red-400"
                                    : "text-slate-400"
                            )}>
                                {isFiniteNumber(ticker.change24h) && ticker.change24h > 0 && <TrendingUp aria-hidden="true" className="h-4 w-4" />}
                                {isFiniteNumber(ticker.change24h) && ticker.change24h < 0 && <TrendingDown aria-hidden="true" className="h-4 w-4" />}
                                {isFiniteNumber(ticker.change24h) ? `${ticker.change24h > 0 ? '+' : ''}${ticker.change24h.toFixed(2)}%` : 'N/A'}
                            </span>
                            <span role="cell" className="col-span-3 text-right font-mono text-slate-300 text-sm">
                                {isFiniteNumber(ticker.volume24h) ? `$${(ticker.volume24h / 1_000_000).toFixed(1)}M` : 'N/A'}
                            </span>
                        </div>
                    ))}
                </div>
                {filteredTickers.length === 0 && status === "connected" && (
                    <div className="text-center text-base text-slate-500 py-4">
                        {allTickers.length > 0 ? 'No markets match screening criteria' : 'Waiting for data...'}
                    </div>
                )}
            </CardContent>
        </Card>
    )
}
