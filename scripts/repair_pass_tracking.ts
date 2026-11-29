// Recover observations from the desk-45 rollout. Default is a read-only report.
import Module from "module";
const loader = Module as typeof Module & { _load: (...args: any[]) => unknown };
const originalLoad = loader._load;
loader._load = function (request, ...args) {
    if (request === "server-only") return {};
    return originalLoad.call(this, request, ...args);
};

async function main() {
    const { prisma: db } = await import("../lib/db");
    const { marketDbMain, marketDbTest } = await import("../lib/market-db");
    const { saveObservation, linkSampleReference, observationKey } = await import("../lib/desk/pass-tracking");
    const { decodeDeskArtifact } = await import("../lib/desk/artifacts");
    const apply = process.argv.includes("--apply");
    let missing = 0, linked = 0, added = 0;
    try {
        const shifts = await db.deskShift.findMany({ where: {
            briefJson: { contains: '"roleVersion":"desk-45-case-memory"' }, status: "completed",
        }, select: { id: true, version: true, mode: true, bookId: true, book: { select: { isTestnet: true } } } });
        for (const shift of shifts) {
            const bookId = shift.bookId;
            const comparison = await db.deskRecord.findUnique({ where: { bookId_key: { bookId, key: "candidate-comparison:" + shift.id + ":lead" } } });
            if (!comparison) continue;
            const at = comparison.createdAt;
            const passes = (JSON.parse(comparison.dataJson) as import("../lib/desk/candidate-comparison").CandidateComparison).candidates.filter(c => c.disposition === "pass");
            for (const c of passes) {
                const id = c.instrumentId;
                const watches = await db.deskWatch.findMany({ where: { bookId, mode: shift.mode, kind: "pass", instrumentId: id,
                    OR: [{ key: { endsWith: ":" + shift.id } }, { key: observationKey(shift.id, id) },
                        { outcomeJson: { contains: '"sourceShiftId":"' + shift.id + '"' } }] }, orderBy: { createdAt: "asc" } });
                // A coalesced watch can have a reference from another decision. Only use
                // an actual observation from this decision window to price its sample.
                const watch = watches.find(w => (!c.entrySide || w.side === c.entrySide) && w.referencePrice &&
                    Date.parse(JSON.parse(w.outcomeJson ?? "{}").referenceAt) >= +at - 5000 &&
                    Date.parse(JSON.parse(w.outcomeJson ?? "{}").referenceAt) <= +at + 180_000);
                const seed = await db.deskRecord.findUnique({ where: { bookId_key: { bookId, key: "pass-case:" + shift.id + ":" + id } } });
                const needsPrice = !!seed && JSON.parse(seed.dataJson).reference == null;
                if (watch) {
                    if (needsPrice) {
                        if (apply) await db.$transaction(tx => linkSampleReference(tx, bookId, shift.id, watch));
                        linked++;
                    }
                    continue;
                }
                if (watches.length && !needsPrice) continue;
                if (!c.entrySide) { missing++; continue; }
                const deadline = new Date(+at + (c.evaluationHours ?? 2) * 3600000);
                let reference: import("../lib/desk/pass-tracking").PassReference | null = null;
                const books: { price: number; time: number; source: string }[] = [];
                // Only host observations. Model citations and candle closes cannot establish a fillable side.
                const tools = await db.deskRecord.findMany({ where: { bookId, shiftId: shift.id, kind: "tool_result",
                    createdAt: { gte: new Date(+at - 4 * 60000), lte: new Date(+at + 2 * 60000) } } });
                for (const row of tools) {
                    const result = JSON.parse(row.dataJson);
                    if (!["market_history","market_overview"].includes(result.name) || !result.artifactId) continue;
                    const artifact = await db.deskArtifact.findUnique({ where: { id: result.artifactId } });
                    if (!artifact) continue;
                    const full = decodeDeskArtifact(artifact);
                    for (const quote of full.observations ?? [full.current]) {
                        if (quote?.instrumentId !== id || !(quote.bid > 0 && quote.ask >= quote.bid)) continue;
                        const time = Number(quote.time ?? quote.priceEvidenceId?.split("@").pop()?.split(":")[0]);
                        if (time >= +at - 5000 && time <= +at + 60000) books.push({ time, price: c.entrySide === "buy" ? quote.ask : quote.bid,
                            source: "historical host book from tool receipt " + row.id });
                    }
                }
                if (!books.length && id.includes(":perp:")) {
                    const market = shift.book.isTestnet ? marketDbTest : marketDbMain;
                    const rows = await market.marketTick.findMany({ where: { symbol: { in: [id.split(":").pop()!, id.split(":").pop() + "-PERP"] },
                        ts: { gte: new Date(+at - 5000), lte: new Date(+at + 65000) }, bookBidSz: { gt: 0 }, bookAskSz: { gt: 0 } },
                        select: { bookEventAt: true, bookBidPx: true, bookAskPx: true }, orderBy: { ts: "asc" } });
                    for (const r of rows) {
                        const time = r.bookEventAt?.getTime();
                        if (time && time >= +at - 5000 && time <= +at + 60000 && r.bookBidPx && r.bookAskPx && r.bookAskPx >= r.bookBidPx)
                            books.push({ time, price: c.entrySide === "buy" ? r.bookAskPx : r.bookBidPx, source: "historical collector order book" });
                    }
                }
                reference = books.filter(q => q.time <= +at).sort((a,b) => b.time-a.time)[0] ??
                    books.filter(q => q.time > +at).sort((a,b) => a.time-b.time)[0] ?? null;
                if (apply) await db.$transaction(async tx => {
                    const saved = await saveObservation(tx, bookId, shift.id, shift.mode, c, at, deadline, reference, shift.version);
                    if (needsPrice) await linkSampleReference(tx, bookId, shift.id, saved);
                });
                if (!watches.some(w=>w.key===observationKey(shift.id,id))) added++;
                if (!reference) missing++;
                console.log(id, "comparison", comparison.id, "reference", reference?.source ?? "no contemporary book");
            }
        }
        console.log({ apply, added, existingReferencesForSamples: linked, missing });
    } finally { await Promise.all([db.$disconnect(),marketDbMain.$disconnect(),marketDbTest.$disconnect()]); }
}
main().catch(e => { console.error(e.message); process.exitCode = 1; });
