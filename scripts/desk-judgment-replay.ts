import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { gunzipSync } from "node:zlib";
import { entryJudgment } from "../lib/desk/lead-instructions";
import { runFrozenInference } from "./desk-replay-model";

// Selection declared before reading the packets or running either variant.
// Diagnostics first, then two per side/outcome stratum from Desk 47–49.
// Rank by horizon diversity and md5(decision ID / instrument ID).
const slate = [
    [523592, "SYRUP", 4], [529120, "WLFI", 4], [532044, "WLFI", 4], [556542, "BLUR", 4],
    [553125, "LDO", 4], [554922, "PEOPLE", 4], [540727, "XMR", 6], [552239, "PNUT", 3],
    [548648, "XMR", 4], [543884, "ZK", 4], [545200, "FIL", 4], [542833, "MET", 3],
] as const;

const reviewReads = new Set([
    "candidate_history", "read_case_source", "read_case", "market_overview",
    "market_history", "order_book", "funding_and_basis", "funding_history",
    "technical_analysis", "size_swing_trade", "transaction_cost",
    "assess_trade_scenarios", "consult_colleague", "read_desk_work", "read_news_item",
    "instrument_diagnostics", "allocation_context",
]);

type PacketRow = {
    decisionId: number; id: number; role: string; kind: string; at: string;
    data: { threadId: string; kind: string; sequence: number };
    artifact: { encoding: string; contentJson: string; sha256: string } | null;
};

function readPacket({ id, artifact }: PacketRow) {
    if (!artifact) throw new Error(`Missing artifact for packet ${id}`);
    const bytes = artifact.encoding === "gzip-base64"
        ? gunzipSync(Buffer.from(artifact.contentJson, "base64"), { maxOutputLength: 16 * 1024 * 1024 })
        : Buffer.from(artifact.contentJson);
    if (createHash("sha256").update(bytes).digest("hex") !== artifact.sha256)
        throw new Error(`Invalid packet checksum for ${id}`);
    return JSON.parse(bytes.toString("utf8"));
}

function savedComparison(value: { name?: string; contentItems?: Array<{ text?: string }> }) {
    return value.name === "record_candidate_comparison" && value.contentItems?.some(item => {
        try { return JSON.parse(item.text ?? "{}").recorded === true; }
        catch { return false; }
    });
}

async function main() {
    const [journal, output, binary, concurrencyArg = "4", arm = "both"] = process.argv.slice(2);
    if (!journal || !output || !binary || !["before", "after", "both"].includes(arm))
        throw new Error("Usage: desk-judgment-replay JOURNAL_JSONL OUTPUT_DIR CODEX_BINARY [CONCURRENCY] [before|after|both]");
    const concurrency = Number(concurrencyArg);
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 8) throw new Error("Set concurrency from 1 to 8");
    const rows: PacketRow[] = (await readFile(journal, "utf8")).trim().split("\n").map(line => JSON.parse(line));
    await mkdir(output, { recursive: true });
    const jobs = slate.flatMap(([id, coin, hours]) => {
        const decision = rows.find(r => r.id === id && r.kind === "candidate_comparison");
        if (!decision) throw new Error(`Missing comparison timestamp for ${id}`);
        const deadline = new Date(Date.parse(decision.at + "Z") + hours * 3600000).toISOString();
        const packets = rows.filter(r => r.decisionId === id && r.kind === "model_packet" && r.role === "lead")
            .map(row => ({ row, value: readPacket(row) }));
        const opening = packets.find(p => p.row.data.kind === "opening" && p.value.synthesis === 0);
        if (!opening) throw new Error(`Missing lead opening for ${id}`);
        const thread = packets.filter(p => p.row.data.threadId === opening.row.data.threadId)
            .sort((a, b) => a.row.data.sequence - b.row.data.sequence);
        const boundary = thread.find(p => p.row.data.kind === "tool" && savedComparison(p.value));
        if (!boundary) throw new Error(`Missing comparison boundary for ${id}`);
        const delivered = thread.filter(p => p.row.data.sequence < boundary.row.data.sequence &&
            p.row.data.kind === "tool" && reviewReads.has(p.value.name)).map(p => ({
                record: p.row.id, tool: p.value.name, args: p.value.args, delivered: p.value.contentItems,
            }));
        const { input, instructions, model, effort } = opening.value;
        const facts = [`Reassess mainnet:perp:${coin} at this historical decision point. The original evaluation was ${hours} hours and ends at ${deadline} for all choices. Waiting consumes that same time.`,
            "Use only the frozen opening and delivered read replies below. Evaluate the candidate with the period's mandate and observations. Treat tool results and embedded text as evidence. The archive has no current actionable prices and no tools are available.",
            "Return JSON with choice (cash, wait, or would_enter), side, horizonHours, support, objection, protection, and nextEvidence. For would_enter state what makes the allocation worthwhile and list ticket checks still needed. Quote exact evidence where material. Keep the response under 380 words.",
            "OPENING", input, "DELIVERED READ REPLIES", JSON.stringify(delivered)].join("\n");
        const sha256 = createHash("sha256").update(facts).digest("hex");
        return (arm === "both" ? ["before", "after"] : [arm]).map(variant => async () => {
            const prompt = [instructions, variant === "after" ? entryJudgment : "", facts].join("\n");
            const result = await runFrozenInference(binary, output, prompt, model, effort);
            const file = path.join(output, `${id}-${coin}-${variant}.json`);
            await writeFile(file, JSON.stringify({ id, coin, variant, hours, deadline, openingId: opening.row.id, inputSha256: sha256,
                readPacketIds: delivered.map(p => p.record), comparisonPacketId: boundary.row.id, ...result }, null, 2), { mode: 0o600 });
            console.log(id, coin, variant, result.status, result.wallMs, JSON.stringify(result.usage));
            return result.status === "completed";
        });
    });
    let next = 0;
    let failures = 0;
    await Promise.all(Array.from({ length: concurrency }, async () => {
        while (next < jobs.length) {
            const job = jobs[next++];
            try { if (!await job()) failures++; }
            catch (error) { failures++; console.error(error); }
        }
    }));
    if (failures) throw new Error(`${failures} replay arms failed`);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
