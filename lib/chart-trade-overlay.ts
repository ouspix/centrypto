import type { IChartApi, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, UTCTimestamp } from 'lightweight-charts'

export type TradeChartPoint = {
    time: UTCTimestamp
    price: number
    kind: 'entry' | 'exit'
    label: string
}

type LabelBounds = { x: number; y: number; width: number; height: number }

function labelsOverlap(a: LabelBounds, b: LabelBounds) {
    return a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y
}

export function createTradeOverlay(
    chart: IChartApi,
    series: ISeriesApi<'Line'>,
    points: TradeChartPoint[],
    side: 'long' | 'short',
): ISeriesPrimitive {
    const color = side === 'long' ? '#34d399' : '#fb7185'
    const timeScale = chart.timeScale()
    const counts = new Map<UTCTimestamp, number>()
    const seen = new Map<UTCTimestamp, number>()
    for (const { time } of points) counts.set(time, (counts.get(time) ?? 0) + 1)
    const spacedPoints = points.map(point => {
        const count = counts.get(point.time) ?? 1
        const index = seen.get(point.time) ?? 0
        seen.set(point.time, index + 1)
        const spacing = Math.min(12, 36 / Math.max(1, count - 1))
        return { ...point, offset: (index - (count - 1) / 2) * spacing }
    })
    const views: IPrimitivePaneView[] = [{
        zOrder: () => 'top',
        renderer: () => ({
            draw: target => target.useMediaCoordinateSpace(({ context, mediaSize }) => {
                const markers = spacedPoints.flatMap(point => {
                    const candleX = timeScale.timeToCoordinate(point.time)
                    const y = series.priceToCoordinate(point.price)
                    if (candleX === null || y === null) return []
                    return [{ ...point, x: candleX + point.offset, y }]
                })

                context.save()
                context.strokeStyle = color
                const exit = markers.find(marker => marker.kind === 'exit')
                if (exit) {
                    context.beginPath()
                    for (const marker of markers) {
                        if (marker.kind === 'exit') continue
                        context.moveTo(marker.x, marker.y)
                        context.lineTo(exit.x, exit.y)
                    }
                    context.lineWidth = 1.5
                    context.setLineDash([4, 4])
                    context.stroke()
                    context.setLineDash([])
                }

                context.font = '600 11px ui-monospace, monospace'
                context.textBaseline = 'middle'
                const drawnLabels: LabelBounds[] = []
                for (const { x, y, kind, label } of markers) {
                    context.beginPath()
                    if (kind === 'entry') {
                        const baseY = y + (side === 'long' ? 8 : -8)
                        context.moveTo(x, y)
                        context.lineTo(x - 5, baseY)
                        context.lineTo(x + 5, baseY)
                        context.closePath()
                        context.fillStyle = color
                        context.fill()
                        context.strokeStyle = '#0f172a'
                        context.lineWidth = 1
                        context.stroke()
                    } else {
                        context.arc(x, y, 4, 0, Math.PI * 2)
                        context.fillStyle = '#0f172a'
                        context.fill()
                        context.strokeStyle = color
                        context.lineWidth = 2
                        context.stroke()
                    }

                    if (x < 0 || x > mediaSize.width || y < 0 || y > mediaSize.height) continue
                    const width = Math.ceil(context.measureText(label).width) + 12
                    const preferredX = kind === 'entry' ? x - width - 8 : x + 8
                    const labelX = Math.max(4, Math.min(preferredX, mediaSize.width - width - 4))
                    const labelBounds = [0, -22, 22, -44, 44].map(offset => ({
                        x: labelX, y: Math.max(4, Math.min(y - 10 + offset, mediaSize.height - 24)), width, height: 20,
                    })).find(bounds => !drawnLabels.some(other => labelsOverlap(bounds, other)))
                    if (!labelBounds) continue
                    drawnLabels.push(labelBounds)

                    if (Math.abs(labelBounds.y + 10 - y) > 12) {
                        context.beginPath()
                        context.moveTo(x, y)
                        context.lineTo(kind === 'entry' ? labelBounds.x + width : labelBounds.x, labelBounds.y + 10)
                        context.strokeStyle = color
                        context.lineWidth = 1
                        context.stroke()
                    }
                    context.beginPath()
                    context.roundRect(labelBounds.x, labelBounds.y, width, 20, 4)
                    context.fillStyle = '#0f172a'
                    context.fill()
                    context.strokeStyle = color
                    context.lineWidth = 1
                    context.stroke()
                    context.fillStyle = '#f1f5f9'
                    context.fillText(label, labelBounds.x + 6, labelBounds.y + 10)
                }
                context.restore()
            }),
        }),
    }]

    return {
        paneViews: () => views,
        autoscaleInfo: (from, to) => {
            const visible = points.filter(point => {
                const index = timeScale.timeToIndex(point.time)
                return index !== null && index >= from && index <= to
            })
            if (visible.length === 0) return null
            const prices = visible.map(point => point.price)
            return {
                priceRange: { minValue: Math.min(...prices), maxValue: Math.max(...prices) },
                margins: { above: 20, below: 20 },
            }
        },
    }
}
