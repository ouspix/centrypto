import "server-only";
import { spawn, execFile, type ChildProcessWithoutNullStreams } from "node:child_process";
import { promisify } from "node:util";
import { randomUUID } from "node:crypto";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import Ajv from "ajv";
import { codexEnvironment } from "@/lib/llm/codex-runner";
import { deliverOverview } from "./market-overview";
import type { PacketEvent } from "./decision-packet";
import { ROLE_VERSION } from "./roles";
import type { DeskRole } from "./roles";
import { beginTokenMeter, deskModel, deskTriageModel, type UsageKind } from "./token-usage";
import { turnDeadline } from "./turn-deadline";

export const DESK_CODEX_VERSION = "0.166.0";
const exec = promisify(execFile);
const schemaValidator = new Ajv({ strict: false, addUsedSchema: false, allErrors: true });
type JsonObject = Record<string, unknown>;
export type ToolContext = { role: DeskRole; shiftId: string; callId: string; signal: AbortSignal; bookId?: string; invocationId?: string };
export type DeskTool = {
    name: string;
    description: string;
    inputSchema: JsonObject;
    access: "read" | "journal" | "lead" | "execution";
    run: (args: JsonObject, context: ToolContext) => Promise<unknown>;
    onValidationError?: (args:unknown,context:ToolContext,error:string)=>Promise<void>;
};
export type DeskTurn = {
    invocationId?: string;
    synthesis?: number;
    capture?: (event: PacketEvent) => Promise<void>;
    effort?: "low" | "medium" | "high";
    budget?: { inputCharacters: number; outputTokens: number; wallMs: number };
    meter?: { kind: UsageKind; bookId?: string };
    role: DeskRole;
    shiftId: string;
    instructions: string;
    input: string;
    schema: JsonObject;
    tools: DeskTool[];
    signal?: AbortSignal;
};
export type DeskTransport = (turn: DeskTurn) => Promise<string>;
type RpcMessage = { id?: string | number; method?: string; params?: any; result?: any; error?: { message?: string } };
type Pending = { resolve(value: any): void; reject(error: Error): void };

function deferred<T>() {
    let resolve!: (value: T) => void, reject!: (reason: Error) => void;
    const promise = new Promise<T>((ok, fail) => {
        resolve = ok;
        reject = fail;
    });
    // Also handle failure before the asynchronous protocol handshake completes.
    void promise.catch(() => undefined);
    return { promise, resolve, reject };
}

function childEnvironment() {
    const env = codexEnvironment();
    if (process.env.CENTRYPT_DESK_CODEX_HOME) env.CODEX_HOME = process.env.CENTRYPT_DESK_CODEX_HOME;
    return env;
}

function binary() {
    return process.env.CODEX_CLI_PATH || "codex";
}

let versionProbe: Promise<void> | undefined;
export function assertDeskProtocolVersion() {
    versionProbe ??= exec(binary(), ["--version"], { env: childEnvironment(), timeout: 10000, maxBuffer: 16384 })
        .then(({ stdout }) => {
            if (stdout.trim() !== `codex-cli ${DESK_CODEX_VERSION}`)
                throw new Error(
                    `Desk requires codex-cli ${DESK_CODEX_VERSION}; dynamic tool protocol has not been verified for this version.`,
                );
        })
        .catch((error) => {
            versionProbe = undefined;
            throw error;
        });
    return versionProbe;
}

const privateField =
    /^(privateKey|apiKey|walletKey|apiWalletAddress|walletAddress|ownerAddress|accountAddress|vaultAddress|subAccountAddress|secret|signature|cookie|authorization|accessToken|refreshToken|credential)$/i;
const maxToolCalls = 32;
function redact(text: string) {
    return text
        .replace(/\b0x[a-f\d]{40,}\b/gi, "[private identifier]")
        .replace(/\b(?:sk-[\w-]{16,}|Bearer\s+[\w./+=-]+)\b/gi, "[credential]");
}
export function deskModelJson(value: unknown) {
    return (
        JSON.stringify(value, (key, item: unknown) => {
            if (privateField.test(key)) return undefined;
            if (typeof item === "string") return redact(item);
            return typeof item === "bigint" ? String(item) : item;
        }) ?? "null"
    );
}

/** Reduce whole recoverable sections. Keep the selected historical sources,
 * dissent, current holdings, mandate and receipts intact in the wire payload. */
export function assembleDeskInput(packet: Record<string, any>, max = 195000) {
    let serialized = deskModelJson(packet);
    if (serialized.length <= max) return serialized;
    const brief = { ...packet.openingBrief }, omissions: string[] = [];
    const compact: Record<string, any> = { ...packet, openingBrief: brief, contextOmissions: omissions };
    for (const key of ["researchBacklog", "theses", "watches", "workLedger"]) {
        if (!(key in brief)) continue;
        delete brief[key];
        omissions.push("openingBrief." + key + " omitted for size. Read the work ledger or source records.");
        serialized = deskModelJson(compact);
        if (serialized.length <= max) return serialized;
    }
    compact.sharedProposals = (packet.sharedProposals ?? []).map((p: Record<string, unknown>) =>
        ({ key: p.key, revision: p.revision, status: p.status, thesis: p.thesis, horizon: p.horizon, legs: p.legs }));
    omissions.push("Shared proposal details compacted. Use trade_plan for the full revision.");
    for (const key of ["previousSpecialistJournals", "previousJournal", "decisionContext", "historicalProposalReviews"]) {
        serialized = deskModelJson(compact);
        if (serialized.length <= max) return serialized;
        if (key in compact) { delete (compact as Record<string, unknown>)[key]; omissions.push(key + " omitted for size"); }
    }
    serialized = deskModelJson(compact);
    if (serialized.length > max) throw new Error("Required desk context exceeds the model-input limit after bounded compression");
    return serialized;
}

function record(value: unknown): value is JsonObject {
    return !!value && typeof value === "object" && !Array.isArray(value);
}

function secureCliFlags(web: boolean): string[] {
    const flags = [
        "-c",
        `web_search="${web ? "live" : "disabled"}"`,
        "-c",
        "project_doc_max_bytes=0",
        "-c",
        "mcp_servers={}",
        "-c",
        "analytics.enabled=false",
    ];
    for (const feature of [
        "shell_tool",
        "unified_exec",
        "shell_snapshot",
        "apps",
        "plugins",
        "hooks",
        "multi_agent",
        "workspace_dependencies",
        "browser_use",
        "computer_use",
        "js_repl",
        "view_image",
        "image_generation",
        "memories",
        "code_mode",
        "tool_suggest",
        "apply_patch_freeform",
        "sleep_tool",
        "request_permissions_tool",
    ])
        flags.push("-c", `features.${feature}=false`);
    return flags;
}

class AppServerRpc {
    private seq = 0;
    private closed = false;
    private pending = new Map<number, Pending>();
    private buffer = "";
    constructor(
        private child: ChildProcessWithoutNullStreams,
        private dispatch: (msg: RpcMessage) => Promise<void>,
        private failed: (error: Error) => void,
    ) {
        child.stdout.setEncoding("utf8");
        child.stderr.resume(); // Never echo local config/credentials from stderr into a role journal.
        child.stdout.on("data", (chunk: string) => {
            this.buffer += chunk;
            let end: number;
            try {
                while ((end = this.buffer.indexOf("\n")) >= 0) {
                    if (end > 2_000_000) throw new Error("Oversize Codex protocol frame");
                    const line = this.buffer.slice(0, end).trim();
                    this.buffer = this.buffer.slice(end + 1);
                    if (line) this.receive(JSON.parse(line));
                }
                if (this.buffer.length > 2_000_000) throw new Error("Oversize Codex protocol frame");
            } catch {
                this.fail(new Error("Invalid Codex protocol frame"));
            }
        });
        child.once("error", () => this.fail(new Error("Codex App Server unavailable")));
        child.once("close", () => this.fail(new Error("Codex App Server disconnected")));
        child.stdin.on("error", () => this.fail(new Error("Codex App Server input closed")));
    }
    private receive(msg: RpcMessage) {
        if (this.closed) return;
        if (msg.method) {
            void this.dispatch(msg).catch((error) =>
                this.fail(error instanceof Error ? error : new Error("Codex tool dispatch failed")),
            );
            return;
        }
        if (typeof msg.id !== "number") return;
        const p = this.pending.get(msg.id);
        if (!p) return;
        this.pending.delete(msg.id);
        if (msg.error) p.reject(new Error(redact(String(msg.error.message ?? "Codex RPC rejected")).slice(0, 420)));
        else p.resolve(msg.result);
    }
    write(msg: RpcMessage) {
        if (this.closed) throw new Error("Codex App Server closed");
        this.child.stdin.write(JSON.stringify(msg) + "\n");
    }
    request(method: string, params: unknown): Promise<any> {
        const id = ++this.seq;
        const p = deferred<unknown>();
        this.pending.set(id, p);
        this.write({ id, method, params });
        return p.promise;
    }
    fail(error: Error) {
        if (this.closed) return;
        this.closed = true;
        for (const p of this.pending.values()) p.reject(error);
        this.pending.clear();
        this.failed(error);
        this.child.stdin.destroy();
        if (this.child.pid && process.platform !== "win32") {
            try {
                process.kill(-this.child.pid, "SIGKILL");
            } catch {
                this.child.kill("SIGKILL");
            }
        } else this.child.kill("SIGKILL");
    }
}

export function toolSchemaError(errors: import("ajv").ErrorObject[] | null | undefined) {
    const details = errors?.filter(e => e.keyword !== "if").slice(0, 8)
        .map(e => `${e.instancePath || "/"}: ${e.message} (${JSON.stringify(e.params)})`).join("; ") || "expected an object";
    return "Arguments do not match tool schema: " + details.slice(0, 900) + ". Correct these fields and retry.";
}

function checkedToolRegistry(tools: DeskTool[]) {
    const registry = new Map<string, { tool: DeskTool; validate: ReturnType<Ajv["compile"]> }>();
    for (const tool of tools) {
        if (!/^[a-zA-Z][\w-]{0,63}$/.test(tool.name) || registry.has(tool.name))
            throw new Error("Invalid or duplicate desk tool name");
        registry.set(tool.name, { tool, validate: schemaValidator.compile(tool.inputSchema) });
    }
    return registry;
}

// Each turn owns a subprocess and an ephemeral workspace. Persistent desk memory is scoped
// by the host, never by a shared Codex conversation or provider session.
async function callAppServer(turn: DeskTurn, web?: { seen: (item: JsonObject) => void }): Promise<string> {
    if (turn.signal?.aborted) throw new Error("Desk turn cancelled");
    if (turn.input.length > 200000) throw new Error("Desk brief exceeds 200000 characters");
    if (turn.budget && (turn.input.length + turn.instructions.length > turn.budget.inputCharacters || turn.tools.length))
        throw new Error("Bounded inference requires compact input and no tools");
    const registry = checkedToolRegistry(turn.tools);
    await assertDeskProtocolVersion();
    const directory = await mkdtemp(path.join(tmpdir(), "centrypto-desk-"));
    const controller = new AbortController();
    let meter: Awaited<ReturnType<typeof beginTokenMeter>> | undefined;
    let status: "completed" | "failed" | "cancelled" = "failed";
    let turnId: string | undefined;
    let rpc: AppServerRpc | undefined;
    let deadline: ReturnType<typeof turnDeadline> | undefined;
    const stop = () => rpc?.fail(new Error("Desk turn cancelled"));
    try {
        const child = spawn(binary(), ["app-server", "--stdio", ...secureCliFlags(!!web)], {
            cwd: directory,
            env: childEnvironment(),
            detached: process.platform !== "win32",
            windowsHide: true,
            stdio: ["pipe", "pipe", "pipe"],
        });
        const completed = deferred<string>();
        let threadId: string | undefined,
            final = "",
            count = 0;
        const deliveries: Promise<void>[] = [];
        const seenCalls = new Set<string>();
        let sequence = 0;
        const capture = (kind: PacketEvent["kind"], value: Record<string, unknown>) => turn.capture?.({ threadId: threadId!, sequence: sequence++, role: turn.role, kind, value });
        const seenArguments = new Set<string>();
        let repeatedCalls = 0, restoreEvidence = false;
        const modelStart = Date.now();
        rpc = new AppServerRpc(
            child,
            async (msg) => {
                const p = msg.params ?? {};
                if (msg.id !== undefined) {
                    if (
                        msg.method !== "item/tool/call" ||
                        !threadId ||
                        p.threadId !== threadId ||
                        p.turnId !== turnId ||
                        p.namespace != null ||
                        typeof p.callId !== "string" ||
                        !p.callId ||
                        seenCalls.has(p.callId)
                    )
                        throw new Error("Unexpected Codex tool request");
                    const entry = registry.get(p.tool);
                    if (!entry) throw new Error("Unregistered desk capability");
                    seenCalls.add(p.callId);
                    if (count >= maxToolCalls) {
                        const contentItems = [{ type: "inputText", text: "Tool budget exhausted. This call did not run. Return the final response now using existing evidence and identify unfinished work." }];
                        await capture("tool", { callId: p.callId, name: p.tool, args: JSON.parse(deskModelJson(p.arguments)), contentItems, success: false });
                        rpc!.write({ id: msg.id, result: { success: false, contentItems } });
                        return;
                    }
                    count++;
                    const startedAt = Date.now();
                    const signature = p.tool + deskModelJson(p.arguments);
                    if (seenArguments.has(signature)) repeatedCalls++;
                    seenArguments.add(signature);
                    let text: string,
                        success = false;
                    try {
                        if (!record(p.arguments) || !entry.validate(p.arguments)) {
                            const error = toolSchemaError(record(p.arguments) ? entry.validate.errors : null);
                            await entry.tool.onValidationError?.(p.arguments,{role:turn.role,shiftId:turn.shiftId,
                                callId:turnId+":"+p.callId,signal:controller.signal},error).catch(() =>
                                console.warn("[Trading desk] Could not record tool validation error"));
                            throw new Error(error);
                        }
                        const resume = deadline!.pause();
                        let result: unknown;
                        try {
                            result = await entry.tool.run(p.arguments, {
                                role: turn.role,
                                shiftId: turn.shiftId,
                                callId: p.callId,
                                signal: controller.signal,
                            });
                        } finally { resume(); }
                        text = deskModelJson(p.tool === "market_overview" ? deliverOverview(result) : result);
                        if (text.length > 48000)
                            text = JSON.stringify({
                                truncated: true,
                                preview: text.slice(0, 46000),
                                hint: "Narrow the query for additional results.",
                            });
                        success = true;
                    } catch (error) {
                        text = redact(error instanceof Error ? error.message : "Desk tool failed").slice(0, 1000);
                    }
                    if (!controller.signal.aborted) {
                        const contentItems = [{ type: "inputText", text }];
                        if (restoreEvidence) {
                            restoreEvidence = false;
                            const opening = JSON.parse(turn.input);
                            const retained = opening.candidateHistory?.map((p: { instrumentId: string; sources: Array<{sourceId:number; basis:string; limit:string}> }) =>
                                ({ instrumentId:p.instrumentId, sources:p.sources.map(({sourceId,basis,limit}) => ({sourceId,basis,limit})) }));
                            if (retained?.length) contentItems.push({ type:"inputText", text:deskModelJson({ historicalEvidenceAfterCompaction: retained }) });
                        }
                        if (count >= maxToolCalls - 8) contentItems.push({ type: "inputText", text:
                            `Tool calls remaining in this turn: ${maxToolCalls - count}. Finish from the evidence already gathered. Prioritize any required decision record and return the final response.` });
                        rpc!.write({ id: msg.id, result: { contentItems, success } });
                        const saved = capture("tool", { callId: p.callId, name: p.tool, args: JSON.parse(deskModelJson(p.arguments)), contentItems, success, latencyMs: Date.now() - startedAt });
                        if (saved) { deliveries.push(saved); await saved; }
                    }
                    return;
                }
                if (!threadId || p.threadId !== threadId) return;
                if (msg.method === "turn/started") {
                    turnId = p.turn?.id;
                    return;
                }
                if (msg.method === "thread/tokenUsage/updated") {
                    if (typeof p.turnId === "string" && (!turnId || p.turnId === turnId)) {
                        await meter?.snapshot(p.turnId, p.tokenUsage?.total).catch(() => {
                            console.warn("[Trading desk] Token usage write will retry at the next snapshot or finish.");
                        });
                        if (turn.budget && Number(p.tokenUsage?.total?.outputTokens) > turn.budget.outputTokens)
                            throw new Error("Bounded inference output budget exceeded");
                    }
                    return;
                }
                if (msg.method === "turn/completed") {
                    if (!turnId || p.turn?.id !== turnId) throw new Error("Wrong desk turn completed");
                    if (p.turn.status !== "completed" || !final)
                        throw new Error(redact(String(p.turn.error?.message ?? "Incomplete Codex turn")).slice(0, 400));
                    completed.resolve(final);
                    return;
                }
                if (msg.method !== "item/started" && msg.method !== "item/completed") return;
                const item = p.item;
                if (!turnId || p.turnId !== turnId) throw new Error("Unexpected desk item scope");
                if (web && item?.type === "webSearch") {
                    if (msg.method === "item/completed") web.seen(item);
                    return;
                }
                if (
                    ![
                        "userMessage",
                        "agentMessage",
                        "reasoning",
                        "dynamicToolCall",
                        "contextCompaction",
                        "plan",
                    ].includes(item?.type)
                )
                    throw new Error(`Unexpected Codex item: ${String(item?.type).slice(0, 60)}`);
                if (item.type === "contextCompaction" && msg.method === "item/completed") {
                    restoreEvidence = !!turn.capture && turn.input.startsWith("{");
                    await capture("compaction", { status: "provider_compacted", summaryAvailable: false });
                }
                if (item.type === "agentMessage" && msg.method === "item/completed" && item.phase !== "commentary") {
                    if (typeof item.text !== "string" || item.text.length > 64000)
                        throw new Error("Invalid desk response");
                    final = item.text;
                }
            },
            (error) => {
                controller.abort();
                completed.reject(error);
            },
        );
        deadline = turnDeadline(turn.budget?.wallMs ?? (web ? 90000 : 210000), turn.budget?.wallMs ?? (web ? 90000 : 600000), reason =>
            rpc!.fail(new Error(reason === "wall" ? "Codex desk turn exceeded its wall-time limit" : "Codex desk turn timed out")));
        turn.signal?.addEventListener("abort", stop, { once: true });
        if (turn.signal?.aborted) stop();
        await rpc.request("initialize", {
            clientInfo: { name: "centrypto_desk", version: "1.0", title: "Centrypto desk" },
            capabilities: { experimentalApi: true, requestAttestation: false },
        });
        rpc.write({ method: "initialized" });
        const effective = await rpc.request("config/read", { cwd: directory });
        if (
            Object.values(effective?.config?.mcp_servers ?? {}).some(
                (server) => record(server) && server.enabled !== false,
            )
        )
            throw new Error(
                "Desk Codex home has active external MCP servers; configure an isolated CENTRYPT_DESK_CODEX_HOME",
            );
        const model = turn.meter?.kind === "triage" ? deskTriageModel : deskModel;
        const started = await rpc.request("thread/start", {
            model,
            modelProvider: "openai",
            allowProviderModelFallback: false,
            cwd: directory,
            ephemeral: true,
            sandbox: "read-only",
            approvalPolicy: "never",
            environments: [],
            developerInstructions: turn.instructions,
            dynamicTools: turn.tools.map((t) => ({
                type: "function",
                name: t.name,
                description: t.description,
                inputSchema: t.inputSchema,
                deferLoading: false,
            })),
        });
        if (!started?.thread?.id || started.model !== model || started.modelProvider !== "openai")
            throw new Error("Codex desk model mismatch");
        threadId = started.thread.id;
        // Register each actual inference attempt before turn/start. A crash leaves a visible,
        // unresolved record. A retry opens a fresh thread and incurs its own usage.
        meter = await beginTokenMeter({
            threadId: started.thread.id,
            bookId: turn.meter?.bookId,
            shiftId: turn.meter?.kind === "probe" ? undefined : turn.shiftId,
            kind: turn.meter?.kind ?? "role",
            role: turn.role,
            model: started.model,
        });
        await capture("opening", { invocationId: turn.invocationId, synthesis: turn.synthesis, protocol: DESK_CODEX_VERSION, promptVersion: ROLE_VERSION, model: started.model, effort: turn.effort ?? "medium",
            instructions: turn.instructions, input: turn.input, outputSchema: turn.schema, inputCharacters: turn.input.length,
            tools: turn.tools.map(({ name, description, inputSchema }) => ({ name, description, inputSchema })), wallMs: turn.budget?.wallMs ?? (web ? 90000 : 600000) });
        const response = await rpc.request("turn/start", {
            threadId,
            effort: turn.effort ?? "medium",
            outputSchema: turn.schema,
            input: [{ type: "text", text: turn.input, text_elements: [] }],
        });
        if (!response?.turn?.id || (turnId && turnId !== response.turn.id)) throw new Error("Codex desk turn mismatch");
        turnId = response.turn.id;
        const result = await completed.promise;
        await Promise.all(deliveries);
        await capture("decision", { result, toolCalls: count, repeatedCalls, wallMs: Date.now() - modelStart });
        status = "completed";
        return result;
    } finally {
        deadline?.dispose();
        turn.signal?.removeEventListener("abort", stop);
        rpc?.fail(new Error("Desk turn finished"));
        controller.abort();
        try {
            await meter?.finish(turn.signal?.aborted && status !== "completed" ? "cancelled" : status, turnId).catch(() => {
                console.warn("[Trading desk] Token meter finalization unavailable; recovery will reconcile it.");
            });
        } finally {
            await rm(directory, { recursive: true, force: true });
        }
    }
}

export const codexDeskTransport: DeskTransport = (turn) => callAppServer(turn);
export const codexPublicTransport = (turn: DeskTurn, seen: (item: JsonObject) => void) =>
    callAppServer({ ...turn, tools: [] }, { seen });

let healthy: Promise<void> | undefined;
let probeRetryAt = 0;
export function deskProbeCoolingDown(now = Date.now()) {
    return now < probeRetryAt;
}
export function verifyDeskRuntime(signal?: AbortSignal, bookId?: string) {
    if (healthy) return healthy;
    if (deskProbeCoolingDown()) return Promise.reject(new Error("Codex capability probe is cooling down"));
    const proof = randomUUID();
    let called = false;
    healthy = codexDeskTransport({
        role: "lead",
        shiftId: "capability-probe",
        meter: { kind: "probe", bookId },
        signal,
        instructions:
            "Call the provided desk_handshake tool once, then return its proof unmodified in the JSON object.",
        input: "Verify local desk tool dispatch.",
        schema: {
            type: "object",
            required: ["proof"],
            additionalProperties: false,
            properties: { proof: { type: "string" } },
        },
        tools: [
            {
                name: "desk_handshake",
                description: "Read the startup challenge response.",
                inputSchema: { type: "object", properties: {}, additionalProperties: false },
                access: "read",
                run: async () => {
                    called = true;
                    return { proof };
                },
            },
        ],
    })
        .then((raw) => {
            if (!called || JSON.parse(raw).proof !== proof) throw new Error("Codex desk capability probe failed");
        })
        .catch((error) => {
            healthy = undefined;
            if (!signal?.aborted) probeRetryAt = Date.now() + 5 * 60_000;
            throw error;
        });
    return healthy;
}
