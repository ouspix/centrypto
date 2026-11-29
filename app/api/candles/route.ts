import { NextRequest, NextResponse } from 'next/server';
import { marketDbMain, marketDbTest } from '@/lib/market-db';
import { CHART_TIMEFRAMES, chartTimeframes, type ChartTimeframe } from '@/lib/chart-timeframes';

export const dynamic = 'force-dynamic';

type Candle = { time: number; open: number; high: number; low: number; close: number; volume: number };

export async function GET(request: NextRequest) {
    try {
        const { searchParams } = new URL(request.url);
        const symbol = searchParams.get('symbol');
        const interval = searchParams.get('interval') || '1h';
        if (!symbol) return NextResponse.json({ error: 'Symbol is required' }, { status: 400 });
        if (!chartTimeframes.includes(interval as ChartTimeframe)) {
            return NextResponse.json({ error: 'Unsupported candle interval' }, { status: 400 });
        }
        const { seconds, lookbackBars } = CHART_TIMEFRAMES[interval as ChartTimeframe];
        const now = Date.now();
        const db = searchParams.get('isTestnet') === 'true' ? marketDbTest : marketDbMain;
        const step = seconds * 1000;
        const lookback = lookbackBars * step;
        const before = searchParams.get('before');
        const after = searchParams.get('after');
        let end = Number(searchParams.get('end') ?? now);
        let requestedStart = Number(searchParams.get('start') ?? 0);

        if (before !== null || after !== null) {
            const boundary = Number(before ?? after);
            if ((before !== null && after !== null) || searchParams.has('start') || searchParams.has('end') ||
                !Number.isFinite(boundary) || boundary <= 0 || boundary > now) {
                return NextResponse.json({ error: 'Invalid candle cursor' }, { status: 400 });
            }
            const cursor = new Date(boundary);
            const older = before !== null;
            const nearest = await db.marketCandle.findFirst({
                where: { symbol, timeframe: '1m', openTime: older ? { lt: cursor } : { gte: cursor, lte: new Date(now) } },
                orderBy: { openTime: older ? 'desc' : 'asc' },
                select: { openTime: true },
            });
            if (!nearest) return NextResponse.json([]);
            // Start the next page at the closest recorded bar so panning can cross gaps in history.
            const bucket = Math.floor(nearest.openTime.getTime() / step) * step;
            if (older) {
                end = Math.min(boundary - 1, bucket + step - 1);
            } else {
                requestedStart = bucket;
                end = Math.min(now, bucket + lookback - 1);
            }
        }
        if (!Number.isFinite(end) || end <= 0 || end > now ||
            !Number.isFinite(requestedStart) || requestedStart < 0 || requestedStart >= end) {
            return NextResponse.json({ error: 'Invalid candle window' }, { status: 400 });
        }
        const startTime = new Date(Math.max(requestedStart, end - lookback + 1));
        const endTime = new Date(end);

        if (interval === '1m') {
            const candles = await db.marketCandle.findMany({
                where: { symbol, timeframe: '1m', openTime: { gte: startTime, lte: endTime } },
                orderBy: { openTime: 'asc' },
                select: { openTime: true, open: true, high: true, low: true, close: true, volume: true },
            });
            return NextResponse.json(candles.map(({ openTime, ...candle }) => ({
                ...candle, time: openTime.getTime() / 1000,
            })));
        }

        // Aggregate the one-minute source bars in PostgreSQL so long holdings
        // don't transfer months of minute candles through the web server.
        const candles = await db.$queryRaw<Candle[]>`
            SELECT extract(epoch FROM bucket)::double precision AS time,
                   (array_agg(open ORDER BY "openTime"))[1] AS open,
                   max(high) AS high, min(low) AS low,
                   (array_agg(close ORDER BY "openTime" DESC))[1] AS close,
                   sum(volume) AS volume
            FROM (
                SELECT "openTime", open, high, low, close, volume,
                       date_bin(make_interval(secs => ${seconds}::double precision),
                                "openTime", timestamp '1970-01-01') AS bucket
                FROM "MarketCandle"
                WHERE symbol = ${symbol} AND timeframe = '1m'
                  AND "openTime" >= ${startTime} AND "openTime" <= ${endTime}
            ) AS minutes
            GROUP BY bucket ORDER BY bucket`;
        return NextResponse.json(candles);
    } catch (error) {
        console.error('[API] Error in candles route:', error);
        return NextResponse.json({ error: 'Internal Server Error' }, { status: 500 });
    }
}
