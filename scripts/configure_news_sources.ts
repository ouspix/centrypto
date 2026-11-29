import Module from "module";
import catalog from "../config/news-sources.json";

const loader = Module as typeof Module & { _load?: (...args: any[]) => unknown };
const original = loader._load;
if (original) loader._load = function (request: string, ...args: any[]) { return request === "server-only" ? {} : original.call(this, request, ...args); };

void main();
async function main() {
    const { NewsIntelligenceService } = await import("../services/NewsIntelligenceService");
    const { newsDb } = await import("../lib/news-db");
    const { prisma } = await import("../lib/db");
    try {
        const address = process.env.NEWS_COLLECTOR_OWNER_ADDRESS?.toLowerCase();
        if (!address || !/^0x[0-9a-f]{40}$/.test(address)) throw new Error("An authenticated collector pairing is required");
        const collector = await newsDb.newsCollector.findFirst({ where: { ownerAddress: address, instanceId: process.env.NEWS_COLLECTOR_INSTANCE_ID || "racknerd", enabled: true } });
        if (!collector) throw new Error("The paired collector is unavailable");
        const service = new NewsIntelligenceService();
        const existing = new Set((await service.sources(address)).map(source => source.url));
        const args = process.argv.slice(2);
        const requested = args.indexOf("--source-url");
        const arkham = args.indexOf("--arkham-group");
        if (requested >= 0 && arkham >= 0) throw new Error("Select one source per scoped run");
        let candidates: Array<{ name: string; url: string; adapter: string; priority: number; isPrivate?: boolean; enabled?: boolean }> = catalog;
        if (requested >= 0) {
            candidates = catalog.filter(source => source.url === args[requested + 1]);
            if (!candidates.length) throw new Error("Source URL is not in the catalog");
        }
        if (arkham >= 0) {
            const url = args[arkham + 1];
            if (!/^https:\/\/web\.telegram\.org\/a\/#-100\d+$/.test(url ?? "")) throw new Error("Use the exact Telegram Web A URL of the dedicated Arkham alert group");
            candidates = [{ name: "Arkham Alerts · Telegram", url, adapter: "telegram", priority: 1, isPrivate: true }];
        }
        const additions = candidates.filter(source => !existing.has(new URL(source.url).toString()));
        const apply = process.argv.includes("--apply");
        if (apply) for (const source of additions) await service.saveSource(address, source);
        console.log(JSON.stringify({ applied: apply, additions: additions.map(source => ({ name: source.name, adapter: source.adapter, ...(source.isPrivate ? {} : { url: source.url }) })), preservedExisting: existing.size }));
    } finally { await newsDb.$disconnect(); await prisma.$disconnect(); }
}
