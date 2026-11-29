// Capture source evidence into a separate SQLite archive. All upstream DB reads
// occur in read-only transactions. The only HTTP request is public candle history.
const { createHash } = require('node:crypto');
const { mkdirSync } = require('node:fs');
const { dirname } = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { gzipSync } = require('node:zlib');
const { DatabaseSync } = require('node:sqlite');
const { PrismaClient: AppClient } = require('@prisma/app-postgres-client');
const { PrismaClient: MarketClient } = require('@prisma/market-client');

const minute = 60_000;
const hour = 60 * minute;
const day = 24 * hour;
// A 5,000-minute API window is approximately 83 hours. Leave room for the tail.
const recoveryLookback = 80 * hour;
const iso = time => new Date(time).toISOString();
const asMs = value => value == null ? null : +new Date(value);
const path = process.env.CENTRYPTO_HISTORY_DB || '/mnt/g/Backup/Centrypto-Backtest-History/history.sqlite3';
const contextInterval = 10_000;
const contextBacklog = 7 * day;
const app = new AppClient({ datasources: { db: { url: process.env.DATABASE_URL } } });
const market = new MarketClient({ datasources: { db: { url: process.env.MARKET_DATABASE_URL } } });
process.umask(0o077);
mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
const db = new DatabaseSync(path);
db.exec(`
  PRAGMA journal_mode=DELETE;
  PRAGMA busy_timeout=10000;
  PRAGMA temp_store=MEMORY;
  CREATE TABLE IF NOT EXISTS context (
    stream TEXT NOT NULL, source_key TEXT NOT NULL, revision TEXT NOT NULL,
    source_at INTEGER NOT NULL, captured_at INTEGER NOT NULL,
    payload_gzip BLOB NOT NULL, PRIMARY KEY(stream,source_key,revision)
  ) WITHOUT ROWID;
  CREATE INDEX IF NOT EXISTS context_time ON context(stream,source_at);
  CREATE TABLE IF NOT EXISTS candle (
    symbol TEXT NOT NULL, open_at INTEGER NOT NULL, origin TEXT NOT NULL,
    o REAL NOT NULL, h REAL NOT NULL, l REAL NOT NULL, c REAL NOT NULL, v REAL NOT NULL,
    received_at INTEGER, archived_at INTEGER NOT NULL, source TEXT,
    PRIMARY KEY(symbol,open_at,origin)
  ) WITHOUT ROWID;
  CREATE INDEX IF NOT EXISTS candle_time ON candle(open_at);
  CREATE VIEW IF NOT EXISTS best_candle AS SELECT * FROM candle AS c
    WHERE c.origin='collector' OR NOT EXISTS (
      SELECT 1 FROM candle AS n WHERE n.symbol=c.symbol AND n.open_at=c.open_at AND n.origin='collector'
    );
  CREATE TABLE IF NOT EXISTS candle_observation (
    id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, open_at INTEGER NOT NULL,
    close_at INTEGER NOT NULL, received_at INTEGER NOT NULL, recorded_at INTEGER NOT NULL,
    archived_at INTEGER NOT NULL, source TEXT NOT NULL,
    o REAL NOT NULL, h REAL NOT NULL, l REAL NOT NULL, c REAL NOT NULL, v REAL NOT NULL
  );
  CREATE INDEX IF NOT EXISTS observation_time ON candle_observation(symbol,open_at,received_at);
  CREATE TABLE IF NOT EXISTS gap_scan (
    scan_at INTEGER NOT NULL, symbol TEXT NOT NULL, from_at INTEGER NOT NULL, through_at INTEGER NOT NULL,
    missing_before INTEGER NOT NULL, recovered INTEGER NOT NULL, missing_after INTEGER NOT NULL,
    status TEXT NOT NULL, missing_ranges TEXT NOT NULL, PRIMARY KEY(scan_at,symbol)
  ) WITHOUT ROWID;
  CREATE TABLE IF NOT EXISTS recorder_status (
    stream TEXT PRIMARY KEY, updated_at INTEGER NOT NULL, detail TEXT NOT NULL
  ) WITHOUT ROWID;
  CREATE TABLE IF NOT EXISTS context_gap (
    from_at INTEGER PRIMARY KEY, through_at INTEGER NOT NULL
  ) WITHOUT ROWID;
`);

const storeContext = db.prepare('INSERT OR IGNORE INTO context VALUES (?,?,?,?,?,?)');
const knownContext = db.prepare('SELECT 1 FROM context WHERE stream=? AND source_key=? AND revision=?');
const latestContext = db.prepare('SELECT max(source_at) AS latest FROM context WHERE stream=?');
const status = db.prepare('INSERT INTO recorder_status VALUES (?,?,?) ON CONFLICT(stream) DO UPDATE SET updated_at=excluded.updated_at,detail=excluded.detail');
const statusRead = db.prepare('SELECT updated_at FROM recorder_status WHERE stream=?');
const statusDetail = db.prepare('SELECT detail FROM recorder_status WHERE stream=?');
const putCandle = db.prepare('INSERT OR IGNORE INTO candle VALUES (?,?,?,?,?,?,?,?,?,?,?)');
const putObservation = db.prepare('INSERT OR IGNORE INTO candle_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)');
const putScan = db.prepare('INSERT INTO gap_scan VALUES (?,?,?,?,?,?,?,?,?)');
const selectMinutes = db.prepare('SELECT open_at FROM best_candle WHERE symbol=? AND open_at>=? AND open_at<? ORDER BY open_at');
const markGap = db.prepare('INSERT OR IGNORE INTO context_gap VALUES (?,?)');
const scannedSymbols = db.prepare('SELECT symbol FROM gap_scan WHERE scan_at=?');
const scanTotals = db.prepare(`SELECT count(*) AS symbols, sum(missing_before) AS missingBefore,
  sum(recovered) AS recovered, sum(missing_after) AS remaining,
  sum(status GLOB 'venue_http_*' OR status='venue_unavailable') AS errors
  FROM gap_scan WHERE scan_at=?`);

function transaction(work) {
    db.exec('BEGIN IMMEDIATE');
    try {
        const result = work();
        db.exec('COMMIT');
        return result;
    } catch (error) {
        db.exec('ROLLBACK');
        throw error;
    }
}

async function read(client, query) {
    return client.$transaction(async tx => {
        await tx.$executeRawUnsafe('SET TRANSACTION READ ONLY');
        await tx.$executeRawUnsafe("SET LOCAL statement_timeout='20s'");
        return query(tx);
    }, { timeout: 25_000, maxWait: 4_000 });
}

function writeContext(stream, rows, timeField, mutable = false) {
    let copied = 0;
    const capturedAt = Date.now();
    transaction(() => {
        for (const row of rows) {
            const key = String(row.id);
            const content = JSON.stringify(row);
            const revision = mutable ? createHash('sha256').update(content).digest('hex') : '';
            if (knownContext.get(stream, key, revision)) continue;
            copied += storeContext.run(stream, key, revision, asMs(row[timeField]), capturedAt,
                gzipSync(content, { level: 3 })).changes;
        }
    });
    return copied;
}

let lastLog = 0;
let cycles = 0;
async function captureContext() {
    const now = Date.now();
    const previous = statusRead.get('context')?.updated_at;
    // Fetch the catalog first, keeping large payloads out of repeated reads.
    const ids = await read(app, tx => tx.deskMarketSnapshot.findMany({
        select: { id: true }, orderBy: [{ asOf: 'asc' }, { id: 'asc' }],
    }));
    const pending = ids.filter(row => !knownContext.get('market_snapshot', row.id, '')).map(row => row.id);
    let snapshots = 0;
    for (let i = 0; i < pending.length; i += 32) {
        const rows = await read(app, tx => tx.deskMarketSnapshot.findMany({ where: { id: { in: pending.slice(i, i + 32) } } }));
        snapshots += writeContext('market_snapshot', rows, 'asOf');
    }

    // Screen pages have cache retention. Read them independently of the durable
    // artifact backlog so an old export cannot delay them past expiry.
    const shortLived = await read(app, tx => tx.deskArtifact.findMany({
        where: { kind: 'market_screen_page', createdAt: { gte: new Date(now - hour) } },
        select: { id: true }, orderBy: { createdAt: 'asc' },
    }));
    const pages = await copyArtifacts(shortLived.map(row => row.id), 'screen_page');
    const totals = { snapshots, pages, snapshotRowsExpiredDuringCopy: pending.length - snapshots };
    if (previous != null && now - previous > 25 * minute) markGap.run(previous, now);
    status.run('context', Date.now(), JSON.stringify(totals));
    if (++cycles === 1 || Date.now() - lastLog >= 5 * minute) {
        console.log('Context recording', JSON.stringify(totals));
        lastLog = Date.now();
    }
}

async function captureDeskHistory() {
    const now = Date.now();
    const books = await read(app, tx => tx.deskBook.findMany({
        select: { id: true, isTestnet: true, kind: true, enabled: true, version: true, mandateJson: true,
            createdAt: true, updatedAt: true },
    }));
    const oldest = new Date(now - contextBacklog);
    const recordSince = new Date(Math.max(+oldest, (latestContext.get('desk_record').latest ?? +oldest) - 5 * minute));
    // Reread recent rows so restarts and revisions to active records are captured.
    const [records, shifts, wakes] = await read(app, async tx => {
        const records = await tx.deskRecord.findMany({
            where: { createdAt: { gte: recordSince } }, orderBy: [{ createdAt: 'asc' }, { id: 'asc' }], take: 4000,
        });
        const shifts = await tx.deskShift.findMany({
            where: { OR: [{ createdAt: { gte: oldest } }, { endedAt: null }] },
            select: { id: true, bookId: true, version: true, mode: true, status: true, attempts: true,
                briefJson: true, error: true, createdAt: true, endedAt: true },
        });
        const wakes = await tx.deskWake.findMany({
            where: { OR: [{ createdAt: { gte: oldest } }, { shiftId: null, dueAt: { lte: new Date(now + hour) } }] },
        });
        return [records, shifts, wakes];
    });
    const totals = {
        records: writeContext('desk_record', records, 'createdAt', true),
        shifts: writeContext('desk_shift', shifts, 'createdAt', true),
        wakes: writeContext('desk_wake', wakes, 'createdAt', true),
        books: writeContext('desk_book', books, 'updatedAt', true),
    };
    const artifactSince = new Date(Math.max(+oldest, (latestContext.get('desk_artifact').latest ?? +oldest) - hour));
    const allIds = await read(app, tx => tx.deskArtifact.findMany({
        where: { bookId: { in: books.map(book => book.id) }, createdAt: { gte: artifactSince }, kind: { not: 'market_screen_page' } },
        select: { id: true }, orderBy: [{ createdAt: 'asc' }, { id: 'asc' }],
    }));
    totals.artifacts = await copyArtifacts(allIds.map(row => row.id));
    status.run('desk_history', Date.now(), JSON.stringify(totals));
}

async function copyArtifacts(ids, stream = 'desk_artifact') {
    const unknown = ids.filter(id => !knownContext.get(stream, id, ''));
    const pending = stream === 'desk_artifact' ? unknown.slice(0, 1000) : unknown;
    let copied = 0;
    for (let i = 0; i < pending.length && !stopping; i += 32) {
        const rows = await read(app, tx => tx.deskArtifact.findMany({ where: { id: { in: pending.slice(i, i + 32) } } }));
        copied += writeContext(stream, rows, 'createdAt');
    }
    return copied;
}

function candleValues(row) {
    const v = ['open', 'high', 'low', 'close', 'volume'].map(k => Number(row[k]));
    if (!v.every(Number.isFinite) || !(v[0] > 0 && v[2] > 0 && v[3] > 0 && v[4] >= 0 &&
        v[1] >= Math.max(v[0], v[3]) && v[2] <= Math.min(v[0], v[3]))) return null;
    return v;
}

async function syncObservations() {
    // These observations have immutable IDs, source receipt times and recording
    // times. Replay a recent tail to catch rows that committed out of ID order.
    const highest = db.prepare('SELECT max(id) AS id FROM candle_observation').get().id ?? 0;
    let cursor = Math.max(0, highest - 5000);
    for (let page = 0; page < 4 && !stopping; page++) {
        const rows = await read(market, tx => tx.marketCandleObservation.findMany({
            where: { id: { gt: BigInt(cursor) }, timeframe: '1m' },
            orderBy: { id: 'asc' }, take: 5000,
        }));
        if (!rows.length) break;
        const now = Date.now();
        transaction(() => {
            for (const row of rows) {
                const values = candleValues(row);
                if (!values || +row.openTime % minute !== 0) continue;
                putObservation.run(Number(row.id), row.symbol, +row.openTime, +row.closeTime,
                    +row.receivedAt, +row.recordedAt, now, row.source, ...values);
            }
        });
        cursor = Number(rows.at(-1).id);
        if (rows.length < 5000) break;
    }
    status.run('market_observations', Date.now(), JSON.stringify({ throughId: cursor }));
}

async function collectorMinutes(symbol, from, to) {
    const rows = await read(market, tx => tx.marketCandle.findMany({
        where: { symbol, timeframe: '1m', openTime: { gte: new Date(from), lt: new Date(to) } },
        select: { openTime: true, open: true, high: true, low: true, close: true, volume: true, receivedAt: true, source: true },
    }));
    const now = Date.now();
    transaction(() => {
        for (const row of rows) {
            const values = candleValues(row);
            if (values && +row.openTime % minute === 0)
                putCandle.run(symbol, +row.openTime, 'collector', ...values, asMs(row.receivedAt), now, row.source);
        }
    });
}

function missingMinutes(symbol, from, to) {
    const present = new Set(selectMinutes.all(symbol, from, to).map(row => row.open_at));
    const missing = new Set();
    for (let at = from; at < to; at += minute) if (!present.has(at)) missing.add(at);
    return missing;
}

function gapRanges(points) {
    const ranges = [];
    for (const at of points) {
        const previous = ranges.at(-1);
        if (previous && previous[1] === at) previous[1] = at + minute;
        else ranges.push([at, at + minute]);
    }
    return JSON.stringify(ranges);
}

async function recoverCandles(symbol, missing, to) {
    // Hyperliquid's minute snapshot is bounded to recent candles. Limit request
    // size to the service's lookback and preserve the exchange's actual gaps.
    const startTime = missing.values().next().value;
    const response = await fetch('https://api.hyperliquid.xyz/info', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ type: 'candleSnapshot', req: {
            coin: symbol, interval: '1m', startTime, endTime: to - 1,
        } }),
        signal: AbortSignal.timeout(15_000),
    });
    if (!response.ok) throw new Error('venue_http_' + response.status);
    const rows = await response.json();
    if (!Array.isArray(rows)) throw new Error('invalid_venue_response');
    const now = Date.now();
    return transaction(() => {
        let count = 0;
        for (const row of rows) {
            const at = Number(row.t);
            if (!missing.has(at) || row.s !== symbol || row.i !== '1m' || Number(row.T) !== at + minute - 1) continue;
            const values = candleValues({ open: row.o, high: row.h, low: row.l, close: row.c, volume: row.v });
            if (values) count += putCandle.run(symbol, at, 'venue_backfill', ...values, now, now, 'hyperliquid_candleSnapshot').changes;
        }
        return count;
    });
}

async function repairMarket() {
    const initial = statusRead.get('market_initial_scan') == null;
    const now = Date.now();
    let saved = JSON.parse(statusDetail.get('active_market_scan')?.detail || 'null');
    if (!saved || saved.lookback !== recoveryLookback || now - saved.scanAt > hour) {
        const to = Math.floor((now - 2 * minute) / minute) * minute;
        const lastEnd = asMs(JSON.parse(statusDetail.get('market_backfill')?.detail || '{}').through);
        const from = initial ? to - recoveryLookback : Math.max(to - recoveryLookback, Math.min(to - 4 * hour, lastEnd ?? to));
        saved = { scanAt: now, from, to, lookback: recoveryLookback };
        status.run('active_market_scan', now, JSON.stringify(saved));
    }
    const { scanAt, from, to } = saved;
    // Current confirmed native candle universe. For a newly listed symbol, do
    // not invent a pre-listing range before its first observed native candle.
    const universe = await read(market, tx => tx.$queryRaw`
        SELECT symbol, min("openTime") AS first FROM "MarketCandle"
        WHERE timeframe='1m' AND "openTime">=${new Date(from - day)} AND "openTime"<${new Date(to)}
            AND symbol NOT LIKE '%:%' AND symbol NOT LIKE '%@%'
        GROUP BY symbol HAVING max("openTime")>=${new Date(to - 4 * hour)}
        ORDER BY symbol`);
    if (!universe.length) throw new Error('no_native_symbols');
    const completed = new Set(scannedSymbols.all(scanAt).map(row => row.symbol));
    let pauseVenue = false;
    let errorStreak = 0;
    for (const { symbol, first } of universe) {
        if (stopping) return;
        if (completed.has(symbol)) continue;
        const start = Math.max(from, +first);
        await collectorMinutes(symbol, start, to);
        const missing = missingMinutes(symbol, start, to);
        let added = 0;
        let outcome = missing.size ? 'venue_deferred' : 'complete';
        if (missing.size && !pauseVenue) {
            try {
                added = await recoverCandles(symbol, missing, to);
                outcome = added ? 'recovered' : 'no_venue_candles';
                errorStreak = 0;
            } catch (error) {
                outcome = /^venue_http_\d+$/.test(error.message) ? error.message : 'venue_unavailable';
                errorStreak++;
                pauseVenue = ['venue_http_429', 'venue_http_418'].includes(outcome) || errorStreak >= 5;
            }
            await sleep(1050);
        }
        const remaining = missingMinutes(symbol, start, to);
        putScan.run(scanAt, symbol, start, to, missing.size, added, remaining.size, outcome, gapRanges(remaining));
    }
    const totals = { ...scanTotals.get(scanAt), from: iso(from), through: iso(to) };
    const finishedAt = Date.now();
    transaction(() => {
        status.run('market_backfill', finishedAt, JSON.stringify(totals));
        if (initial && !pauseVenue) status.run('market_initial_scan', finishedAt, JSON.stringify(totals));
        status.run('active_market_scan', finishedAt, 'null');
    });
    console.log('Market backfill', JSON.stringify(totals));
}

let stopping = false;
process.once('SIGTERM', () => { stopping = true; });
process.once('SIGINT', () => { stopping = true; });
const errorCode = error => error.code || error.name || 'unknown';
async function loop(work, wait) {
    do {
        try { await work(); }
        catch (error) { console.error(work.name, errorCode(error)); }
        if (stopping) break;
        for (let elapsed = 0; elapsed < wait && !stopping; elapsed += 1000) await sleep(1000);
    } while (!stopping);
}

async function main() {
    if (process.argv.includes('--context-once')) {
        await captureContext();
        return;
    }
    await Promise.all([
        loop(captureContext, contextInterval),
        loop(captureDeskHistory, 30_000),
        loop(syncObservations, minute),
        loop(repairMarket, hour),
    ]);
}
main().catch(error => { console.error('Archive failed', errorCode(error)); process.exitCode = 1; })
    .finally(async () => { await Promise.allSettled([app.$disconnect(), market.$disconnect()]); db.close(); });
