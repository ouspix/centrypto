"use strict";
var __create = Object.create;
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __getProtoOf = Object.getPrototypeOf;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toESM = (mod, isNodeMode, target) => (target = mod != null ? __create(__getProtoOf(mod)) : {}, __copyProps(
  // If the importer is in node compatibility mode or this is not an ESM
  // file that has been converted to a CommonJS file using a Babel-
  // compatible transform (i.e. "__esModule" has not been set), then set
  // "default" to the CommonJS "module.exports" for node compatibility.
  isNodeMode || !mod || !mod.__esModule ? __defProp(target, "default", { value: mod, enumerable: true }) : target,
  mod
));
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// lib/desk/runtime.ts
var runtime_exports = {};
__export(runtime_exports, {
  DESK_CODEX_VERSION: () => DESK_CODEX_VERSION,
  assertDeskProtocolVersion: () => assertDeskProtocolVersion,
  codexDeskTransport: () => codexDeskTransport,
  codexPublicTransport: () => codexPublicTransport,
  deskModelJson: () => deskModelJson,
  deskProbeCoolingDown: () => deskProbeCoolingDown,
  toolSchemaError: () => toolSchemaError,
  verifyDeskRuntime: () => verifyDeskRuntime
});
module.exports = __toCommonJS(runtime_exports);
var import_node_child_process = require("node:child_process");
var import_node_util = require("node:util");
var import_node_crypto = require("node:crypto");
var import_promises = require("node:fs/promises");
var import_node_os = require("node:os");
var import_node_path = __toESM(require("node:path"));
var import_ajv2 = __toESM(require("ajv"));

// lib/llm/codex-runner.ts
var import_child_process = require("child_process");
var import_util = require("util");
var import_ajv = __toESM(require("ajv"));
var execute = (0, import_util.promisify)(import_child_process.execFile);
function codexEnvironment() {
  const env = { NODE_ENV: "production" };
  for (const key of ["PATH", "HOME", "USERPROFILE", "CODEX_HOME", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"]) {
    if (process.env[key]) env[key] = process.env[key];
  }
  return env;
}

// offline:meter
var deskModel = "gpt-6.1-sol";
async function beginTokenMeter(start) {
  const meter = { ...start };
  (globalThis.__offlineMeters ??= []).push(meter);
  return {
    snapshot: async (turnId, usage) => {
      meter.turnId = turnId;
      meter.usage = usage;
    },
    finish: async (status, turnId) => {
      meter.status = status;
      meter.turnId = turnId;
    }
  };
}

// lib/desk/turn-deadline.ts
function turnDeadline(modelMs, wallMs, fail) {
  let remaining = modelMs, runningSince = performance.now(), waiting = 0, disposed = false;
  let modelTimer;
  const expire = (reason) => {
    if (disposed) return;
    dispose();
    fail(reason);
  };
  const arm = () => {
    runningSince = performance.now();
    modelTimer = setTimeout(() => expire("model"), Math.max(0, remaining));
  };
  const wallTimer = setTimeout(() => expire("wall"), wallMs);
  const dispose = () => {
    disposed = true;
    clearTimeout(modelTimer);
    clearTimeout(wallTimer);
  };
  arm();
  return {
    pause() {
      if (disposed) return () => {
      };
      if (waiting++ === 0) {
        remaining -= performance.now() - runningSince;
        clearTimeout(modelTimer);
      }
      let released = false;
      return () => {
        if (released || disposed) return;
        released = true;
        if (--waiting === 0) arm();
      };
    },
    dispose
  };
}

// lib/desk/runtime.ts
var DESK_CODEX_VERSION = "0.166.0";
var defaultModel = deskModel;
var exec = (0, import_node_util.promisify)(import_node_child_process.execFile);
var schemaValidator = new import_ajv2.default({ strict: false, addUsedSchema: false });
function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  void promise.catch(() => void 0);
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
var versionProbe;
function assertDeskProtocolVersion() {
  versionProbe ??= exec(binary(), ["--version"], { env: childEnvironment(), timeout: 1e4, maxBuffer: 16384 }).then(({ stdout }) => {
    if (stdout.trim() !== `codex-cli ${DESK_CODEX_VERSION}`)
      throw new Error(
        `Desk requires codex-cli ${DESK_CODEX_VERSION}; dynamic tool protocol has not been verified for this version.`
      );
  }).catch((error) => {
    versionProbe = void 0;
    throw error;
  });
  return versionProbe;
}
var privateField = /^(privateKey|apiKey|walletKey|apiWalletAddress|walletAddress|ownerAddress|accountAddress|vaultAddress|subAccountAddress|secret|signature|cookie|authorization|accessToken|refreshToken|credential)$/i;
function redact(text) {
  return text.replace(/\b0x[a-f\d]{40,}\b/gi, "[private identifier]").replace(/\b(?:sk-[\w-]{16,}|Bearer\s+[\w./+=-]+)\b/gi, "[credential]");
}
function deskModelJson(value) {
  return JSON.stringify(value, (key, item) => {
    if (privateField.test(key)) return void 0;
    if (typeof item === "string") return redact(item);
    return typeof item === "bigint" ? String(item) : item;
  }) ?? "null";
}
function record(value) {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
function secureCliFlags(web) {
  const flags = [
    "-c",
    `web_search="${web ? "live" : "disabled"}"`,
    "-c",
    "project_doc_max_bytes=0",
    "-c",
    "mcp_servers={}",
    "-c",
    "analytics.enabled=false"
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
    "request_permissions_tool"
  ])
    flags.push("-c", `features.${feature}=false`);
  return flags;
}
var AppServerRpc = class {
  constructor(child, dispatch, failed) {
    this.child = child;
    this.dispatch = dispatch;
    this.failed = failed;
    this.seq = 0;
    this.closed = false;
    this.pending = /* @__PURE__ */ new Map();
    this.buffer = "";
    child.stdout.setEncoding("utf8");
    child.stderr.resume();
    child.stdout.on("data", (chunk) => {
      this.buffer += chunk;
      let end;
      try {
        while ((end = this.buffer.indexOf("\n")) >= 0) {
          if (end > 2e6) throw new Error("Oversize Codex protocol frame");
          const line = this.buffer.slice(0, end).trim();
          this.buffer = this.buffer.slice(end + 1);
          if (line) this.receive(JSON.parse(line));
        }
        if (this.buffer.length > 2e6) throw new Error("Oversize Codex protocol frame");
      } catch {
        this.fail(new Error("Invalid Codex protocol frame"));
      }
    });
    child.once("error", () => this.fail(new Error("Codex App Server unavailable")));
    child.once("close", () => this.fail(new Error("Codex App Server disconnected")));
    child.stdin.on("error", () => this.fail(new Error("Codex App Server input closed")));
  }
  receive(msg) {
    if (this.closed) return;
    if (msg.method) {
      void this.dispatch(msg).catch(
        (error) => this.fail(error instanceof Error ? error : new Error("Codex tool dispatch failed"))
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
  write(msg) {
    if (this.closed) throw new Error("Codex App Server closed");
    this.child.stdin.write(JSON.stringify(msg) + "\n");
  }
  request(method, params) {
    const id = ++this.seq;
    const p = deferred();
    this.pending.set(id, p);
    this.write({ id, method, params });
    return p.promise;
  }
  fail(error) {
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
};
function toolSchemaError(errors) {
  const details = errors?.slice(0, 3).map((e) => `${e.instancePath || "/"}: ${e.message} (${JSON.stringify(e.params)})`).join("; ") || "expected an object";
  return "Arguments do not match tool schema: " + details.slice(0, 420) + ". Correct these fields and retry.";
}
function checkedToolRegistry(tools) {
  const registry = /* @__PURE__ */ new Map();
  for (const tool of tools) {
    if (!/^[a-zA-Z][\w-]{0,63}$/.test(tool.name) || registry.has(tool.name))
      throw new Error("Invalid or duplicate desk tool name");
    registry.set(tool.name, { tool, validate: schemaValidator.compile(tool.inputSchema) });
  }
  return registry;
}
async function callAppServer(turn, web) {
  if (turn.signal?.aborted) throw new Error("Desk turn cancelled");
  if (turn.input.length > 2e5) throw new Error("Desk brief exceeds 200000 characters");
  if (turn.budget && (turn.input.length + turn.instructions.length > turn.budget.inputCharacters || turn.tools.length))
    throw new Error("Bounded inference requires compact input and no tools");
  const registry = checkedToolRegistry(turn.tools);
  await assertDeskProtocolVersion();
  const directory = await (0, import_promises.mkdtemp)(import_node_path.default.join((0, import_node_os.tmpdir)(), "centrypto-desk-"));
  const controller = new AbortController();
  let meter;
  let status = "failed";
  let turnId;
  let rpc;
  let deadline;
  const stop = () => rpc?.fail(new Error("Desk turn cancelled"));
  try {
    const child = (0, import_node_child_process.spawn)(binary(), ["app-server", "--stdio", ...secureCliFlags(!!web)], {
      cwd: directory,
      env: childEnvironment(),
      detached: process.platform !== "win32",
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"]
    });
    const completed = deferred();
    let threadId, final = "", count = 0;
    const seenCalls = /* @__PURE__ */ new Set();
    rpc = new AppServerRpc(
      child,
      async (msg) => {
        const p = msg.params ?? {};
        if (msg.id !== void 0) {
          if (msg.method !== "item/tool/call" || !threadId || p.threadId !== threadId || p.turnId !== turnId || p.namespace != null || typeof p.callId !== "string" || !p.callId || seenCalls.has(p.callId) || ++count > 32)
            throw new Error("Unexpected Codex tool request");
          const entry = registry.get(p.tool);
          if (!entry) throw new Error("Unregistered desk capability");
          seenCalls.add(p.callId);
          let text, success = false;
          try {
            if (!record(p.arguments) || !entry.validate(p.arguments)) {
              const error = toolSchemaError(entry.validate.errors);
              await entry.tool.onValidationError?.(p.arguments, {
                role: turn.role,
                shiftId: turn.shiftId,
                callId: turnId + ":" + p.callId,
                signal: controller.signal
              }, error);
              throw new Error(error);
            }
            const resume = deadline.pause();
            let result2;
            try {
              result2 = await entry.tool.run(p.arguments, {
                role: turn.role,
                shiftId: turn.shiftId,
                callId: p.callId,
                signal: controller.signal
              });
            } finally {
              resume();
            }
            text = deskModelJson(result2);
            if (text.length > 48e3)
              text = JSON.stringify({
                truncated: true,
                preview: text.slice(0, 46e3),
                hint: "Narrow the query for additional results."
              });
            success = true;
          } catch (error) {
            text = redact(error instanceof Error ? error.message : "Desk tool failed").slice(0, 500);
          }
          if (!controller.signal.aborted)
            rpc.write({ id: msg.id, result: { contentItems: [{ type: "inputText", text }], success } });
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
        if (![
          "userMessage",
          "agentMessage",
          "reasoning",
          "dynamicToolCall",
          "contextCompaction",
          "plan"
        ].includes(item?.type))
          throw new Error(`Unexpected Codex item: ${String(item?.type).slice(0, 60)}`);
        if (item.type === "agentMessage" && msg.method === "item/completed" && item.phase !== "commentary") {
          if (typeof item.text !== "string" || item.text.length > 64e3)
            throw new Error("Invalid desk response");
          final = item.text;
        }
      },
      (error) => {
        controller.abort();
        completed.reject(error);
      }
    );
    deadline = turnDeadline(turn.budget?.wallMs ?? (web ? 9e4 : 21e4), turn.budget?.wallMs ?? (web ? 9e4 : 6e5), (reason) => rpc.fail(new Error(reason === "wall" ? "Codex desk turn exceeded its wall-time limit" : "Codex desk turn timed out")));
    turn.signal?.addEventListener("abort", stop, { once: true });
    if (turn.signal?.aborted) stop();
    await rpc.request("initialize", {
      clientInfo: { name: "centrypto_desk", version: "1.0", title: "Centrypto desk" },
      capabilities: { experimentalApi: true, requestAttestation: false }
    });
    rpc.write({ method: "initialized" });
    const effective = await rpc.request("config/read", { cwd: directory });
    if (Object.values(effective?.config?.mcp_servers ?? {}).some(
      (server) => record(server) && server.enabled !== false
    ))
      throw new Error(
        "Desk Codex home has active external MCP servers; configure an isolated CENTRYPT_DESK_CODEX_HOME"
      );
    const started = await rpc.request("thread/start", {
      model: defaultModel,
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
        deferLoading: false
      }))
    });
    if (!started?.thread?.id || started.model !== defaultModel || started.modelProvider !== "openai")
      throw new Error("Codex desk model mismatch");
    threadId = started.thread.id;
    meter = await beginTokenMeter({
      threadId: started.thread.id,
      bookId: turn.meter?.bookId,
      shiftId: turn.meter?.kind === "probe" ? void 0 : turn.shiftId,
      kind: turn.meter?.kind ?? "role",
      role: turn.role,
      model: started.model
    });
    const response = await rpc.request("turn/start", {
      threadId,
      effort: turn.effort ?? "medium",
      outputSchema: turn.schema,
      input: [{ type: "text", text: turn.input, text_elements: [] }]
    });
    if (!response?.turn?.id || turnId && turnId !== response.turn.id) throw new Error("Codex desk turn mismatch");
    turnId = response.turn.id;
    const result = await completed.promise;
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
      await (0, import_promises.rm)(directory, { recursive: true, force: true });
    }
  }
}
var codexDeskTransport = (turn) => callAppServer(turn);
var codexPublicTransport = (turn, seen) => callAppServer({ ...turn, tools: [] }, { seen });
var healthy;
var probeRetryAt = 0;
function deskProbeCoolingDown(now = Date.now()) {
  return now < probeRetryAt;
}
function verifyDeskRuntime(signal, bookId) {
  if (healthy) return healthy;
  if (deskProbeCoolingDown()) return Promise.reject(new Error("Codex capability probe is cooling down"));
  const proof = (0, import_node_crypto.randomUUID)();
  let called = false;
  healthy = codexDeskTransport({
    role: "lead",
    shiftId: "capability-probe",
    meter: { kind: "probe", bookId },
    signal,
    instructions: "Call the provided desk_handshake tool once, then return its proof unmodified in the JSON object.",
    input: "Verify local desk tool dispatch.",
    schema: {
      type: "object",
      required: ["proof"],
      additionalProperties: false,
      properties: { proof: { type: "string" } }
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
        }
      }
    ]
  }).then((raw) => {
    if (!called || JSON.parse(raw).proof !== proof) throw new Error("Codex desk capability probe failed");
  }).catch((error) => {
    healthy = void 0;
    if (!signal?.aborted) probeRetryAt = Date.now() + 5 * 6e4;
    throw error;
  });
  return healthy;
}
// Annotate the CommonJS export names for ESM import in node:
0 && (module.exports = {
  DESK_CODEX_VERSION,
  assertDeskProtocolVersion,
  codexDeskTransport,
  codexPublicTransport,
  deskModelJson,
  deskProbeCoolingDown,
  toolSchemaError,
  verifyDeskRuntime
});
