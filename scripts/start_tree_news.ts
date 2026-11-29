import { setTimeout as delay } from "node:timers/promises";
import { readTreeNews } from "../collector/tree-news";
import { newsAccountAddress } from "../lib/news/account";
import { newsDb } from "../lib/news-db";
import { TREE_NEWS_INSTANCE, TREE_NEWS_URL } from "../lib/news/source-catalog";
import { hashText, storyFingerprint, validateCapture } from "../lib/news/validation";
import type { NewsCapture } from "../types/news";

const stop = new AbortController();
process.on("SIGINT", () => stop.abort());
process.on("SIGTERM", () => stop.abort());

async function main() {
    const ownerAddress = newsAccountAddress();
    const apiKey = process.env.TREE_NEWS_API_KEY?.trim();
    const configuredSource = {
        ownerAddress,
        url: TREE_NEWS_URL,
        adapter: "tree-news" as const,
        enabled: true,
        collector: { instanceId: TREE_NEWS_INSTANCE, enabled: true },
    };

    async function saveCapture(sourceId: string, raw: NewsCapture) {
        const capture = validateCapture(raw, { id: sourceId, ...configuredSource });
        const now = new Date();
        return newsDb.$transaction(async tx => {
            const updated = await tx.newsSource.updateMany({
                where: { ...configuredSource, id: sourceId },
                data: { status: "healthy", lastSuccessAt: now, lastError: null },
            });
            if (!updated.count) return false;

            await tx.newsDocument.createMany({
                data: [{
                    ownerAddress,
                    sourceId,
                    externalId: capture.externalId,
                    revisionHash: hashText(capture.text),
                    storyHash: storyFingerprint(capture.text),
                    canonicalUrl: capture.canonicalUrl,
                    author: capture.author,
                    text: capture.text,
                    publishedAt: capture.publishedAt ? new Date(capture.publishedAt) : null,
                    collectedAt: new Date(capture.collectedAt),
                    completeness: capture.completeness,
                    mediaLinksJson: "[]",
                    expiresAt: new Date(now.getTime() + 30 * 86_400_000),
                }],
                skipDuplicates: true,
            });
            return true;
        });
    }

    let retryDelay = 5_000;
    while (!stop.signal.aborted) {
        try {
            const source = await newsDb.newsSource.findFirst({ where: configuredSource, select: { id: true, status: true } });
            if (!source || !apiKey) {
                if (source && source.status !== "login_required") {
                    await newsDb.newsSource.updateMany({
                        where: { ...configuredSource, id: source.id },
                        data: { status: "login_required", lastError: "Configure TREE_NEWS_API_KEY and restart the stream worker" },
                    });
                }
                await delay(30_000, undefined, { signal: stop.signal });
                continue;
            }

            try {
                await readTreeNews(apiKey, source.id, stop.signal, async capture => {
                    const active = await saveCapture(source.id, capture);
                    if (active) retryDelay = 5_000;
                    return active;
                });
            } catch {
                if (!stop.signal.aborted) console.warn("Tree News connection interrupted; retrying.");
            }
            if (!stop.signal.aborted) {
                await newsDb.newsSource.updateMany({
                    where: { ...configuredSource, id: source.id },
                    data: { status: "partial", lastError: "Tree News stream disconnected or stopped delivering headlines" },
                });
            }
        } catch {
            if (!stop.signal.aborted) console.warn("Tree News stream or database unavailable; retrying.");
        }
        if (stop.signal.aborted) break;
        await delay(retryDelay, undefined, { signal: stop.signal }).catch(() => {});
        retryDelay = Math.min(retryDelay * 2, 60_000);
    }
}

void main().catch(() => {
    console.error("Tree News collector configuration is unavailable.");
    process.exitCode = 1;
}).finally(() => newsDb.$disconnect());
