"use client"

import { useEffect, useRef, useState } from "react"
import { useAccount } from "wagmi"
import { PositionsTable, type PortfolioHoldings, type PortfolioPositions } from "@/components/PositionsTable"
import { TechnicalChart, type ChartFill } from "@/components/TechnicalChart"
import { useTrading } from "@/context/TradingContext"

const EMPTY_POSITIONS: PortfolioPositions["positions"] = []

type PortfolioSelection = {
    symbol: string
    address: string | undefined
    isTestnet: boolean
    viewedAt: number
    fill?: ChartFill
}

export function ChartAndPortfolio() {
    const { address, isConnected } = useAccount()
    const { selectedPair, setSelectedPair, isTestnet } = useTrading()
    const chartRef = useRef<HTMLElement>(null)
    const [snapshot, setSnapshot] = useState<PortfolioPositions | null>(null)
    const [holdingSnapshot, setHoldingSnapshot] = useState<PortfolioHoldings | null>(null)
    const [selection, setSelection] = useState<PortfolioSelection | null>(null)
    const positions = isConnected && snapshot && snapshot.address === address && snapshot.isTestnet === isTestnet
        ? snapshot.positions : EMPTY_POSITIONS
    const chartSelection = isConnected && selection?.symbol === selectedPair
        && selection.address === address && selection.isTestnet === isTestnet ? selection : undefined
    const position = positions.find(position => position.coin === selectedPair)
    const holding = holdingSnapshot && holdingSnapshot.address === address && holdingSnapshot.isTestnet === isTestnet
        ? holdingSnapshot.holdings[selectedPair] : undefined
    const liveHolding = chartSelection && !chartSelection.fill && position && holding
        && Math.abs(holding.quantity - Number(position.szi)) < 1e-9
        && holding.openedAt / 1000 <= chartSelection.viewedAt
        ? { start: holding.openedAt / 1000, end: chartSelection.viewedAt } : undefined

    useEffect(() => {
        if (selection && !chartSelection) setSelection(null)
    }, [selection, chartSelection])

    const showAsset = (symbol: string, fill?: ChartFill) => {
        setSelectedPair(symbol)
        setSelection({ symbol, address, isTestnet, fill, viewedAt: Date.now() / 1000 })
        chartRef.current?.focus({ preventScroll: true })
        chartRef.current?.scrollIntoView({ block: "start" })
    }

    return (
        <div className="space-y-4">
            <section ref={chartRef} tabIndex={-1} aria-label="Price chart" className="h-[60vh] scroll-mt-20">
                <TechnicalChart position={position} selection={chartSelection} liveHolding={liveHolding} />
            </section>
            <PositionsTable positions={positions} onPositionsChange={setSnapshot} onHoldingsChange={setHoldingSnapshot} onShowAsset={showAsset} />
        </div>
    )
}
