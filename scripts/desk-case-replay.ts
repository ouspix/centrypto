/** No production database or venue dependencies. Pass an archived export and an output directory. */
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, writeFile, rm, mkdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { PrismaClient } from "@prisma/client";
import { candidateHistory } from "../lib/desk/case-memory";
import { roleInstructions } from "../lib/desk/roles";

async function main() {
    const [archive, output, compare] = process.argv.slice(2);
    if (!archive || !output) throw new Error("Supply an archived zip and a new or empty output directory.");
    await mkdir(output, { recursive: true });
    const fixture = await mkdtemp(path.join(tmpdir(), "desk-case-replay-"));
    const db = new PrismaClient({ datasources: { db: { url: "file:" + path.join(fixture, "memory.db") } } });
    try {
        if (compare === "--compare-models") {
            const frozen = JSON.parse(await readFile(path.join(output, "joint-memory.input.json"), "utf8"));
            const prompt = frozen.instructions + "\n" + JSON.stringify(frozen.input);
            const { runFrozenInference } = await import("./desk-replay-model");
            for (const [model, effort] of [["gpt-6.1-sol", "medium"], ["gpt-6.2-sol", "high"]]) {
                const result = await runFrozenInference(process.env.CODEX_CLI_PATH || "codex", fixture, prompt, model, effort);
                await writeFile(path.join(output, `compare-${model}-${effort}.result.json`), JSON.stringify(result, null, 2), { flag: "wx", mode: 0o600 });
                console.log(model, effort, result.status, result.wallMs);
            }
            return;
        }
        execFileSync("python3", [path.join(__dirname, "desk-replay-input.py"), path.resolve(archive), fixture]);
        const facts = JSON.parse(await readFile(path.join(fixture, "facts.json"), "utf8"));
        const retrievalStart = performance.now();
        const histories = await Promise.all(facts.assets.map((asset: {instrumentId: string}) =>
            candidateHistory(db, facts.bookId, asset, new Date(facts.asOf), facts.shiftId)));
        await writeFile(path.join(output,"retrieval.json"), JSON.stringify({ assetCount:facts.assets.length, archivedSqliteMs:performance.now()-retrievalStart, sourceIds:histories.map(h => h.sources.map(s => s.sourceId)) }), { flag:"wx" });
        const prefix = roleInstructions("lead", {live:false, consult:false}) +
            "\nFrozen historical review. Compare the available cases against cash as of the supplied cutoff. All quotes are dated. Produce a short economic judgment for each assigned instrument. Cite source IDs and reconcile prior research when applicable. Explain the strongest countercase, horizon, future costs and what changes the choice. No tools or orders.";
        const common = { asOf: facts.asOf, priorLeadSummaries: facts.notes };
        const processInstruction = "Review this archived entry using only evidence in its decision record as of the timestamp. Evaluate factual accuracy, assumptions, horizon, alternative explanation, future costs and evidence needed to change the allocation. Distinguish process quality and uncertainty. The financial outcome is withheld. Use fewer than 160 words.";
        const cases = [
            { name: "joint-recent", input: { ...common, assets: facts.assets } },
            { name: "joint-memory", input: { ...common, assets: facts.assets, candidateHistory: histories } },
            ...facts.assets.map((a: { instrumentId: string }, i: number) => ({ name: "single-" + a.instrumentId.split(":").pop(),
                input: { ...common, assets: [a], candidateHistory: [histories[i]] } })),
        ];
        for (const c of facts.processCases) cases.push({ name: "quality-" + c.sourceId, input: c });
        const binary = process.env.CODEX_CLI_PATH || "codex";
        for (const run of cases) {
            if (compare?.startsWith("--only=") && compare.slice(7) !== run.name) continue;
            const instructions = run.name.startsWith("quality-") ? processInstruction : prefix;
            const prompt = instructions + "\n" + JSON.stringify(run.input);
            await writeFile(path.join(output, run.name + ".input.json"), JSON.stringify({ instructions, input: run.input }), { flag: "wx", mode: 0o600 });
            if (process.env.DESK_REPLAY_INPUTS_ONLY === "1") continue;
            const { runFrozenInference } = await import("./desk-replay-model");
            const result = await runFrozenInference(binary, fixture, prompt);
            await writeFile(path.join(output, run.name + ".result.json"), JSON.stringify(result, null, 2), { flag: "wx", mode: 0o600 });
            console.log(run.name, result.status, result.wallMs, result.usage);
            if (result.status !== "completed") throw new Error(result.error);
        }
    } finally {
        await db.$disconnect();
        await rm(fixture, { recursive: true, force: true });
    }
}
main().catch(e => { console.error(e.message); process.exitCode = 1; });
