import { spawn, execFileSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import path from "node:path";

export async function runFrozenInference(binary: string, fixture: string, prompt: string, model = "gpt-6.1-sol", effort = "high") {
    if (execFileSync(binary, ["--version"], {encoding:"utf8"}).trim() !== "codex-cli 0.166.0") throw new Error("Replay needs the pinned desk CLI.");
    const cwd = await mkdtemp(path.join(fixture, "empty-"));
    const args = ["exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "--json",
        "-m", model, "-c", `model_reasoning_effort="${effort}"`, "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "-c", "project_doc_max_bytes=0"];
    for (const feature of ["shell_tool", "unified_exec", "shell_snapshot", "apps", "plugins", "hooks", "multi_agent", "workspace_dependencies", "browser_use", "computer_use", "js_repl", "view_image", "image_generation", "memories", "code_mode", "tool_suggest", "apply_patch_freeform", "sleep_tool", "request_permissions_tool"])
        args.push("-c", `features.${feature}=false`);
    const started = Date.now();
    try {
        const child = spawn(binary, [...args, "-"], { cwd, timeout: 210000, stdio: ["pipe","pipe","pipe"] });
        let out = "", err = "";
        child.stdout.on("data", d => out += d);
        child.stderr.on("data", d => err = (err + d).slice(-4000));
        child.stdin.end(prompt);
        const status = await new Promise<number | null>((ok,fail) => { child.on("error",fail); child.on("close",ok); });
        const events = out.trim().split("\n").filter(Boolean).map(s => JSON.parse(s));
        const answer = events.filter(e => e.type === "item.completed" && e.item?.type === "agent_message").at(-1)?.item.text;
        return { status: status === 0 && answer ? "completed" : "failed", model, effort, promptChars:prompt.length,
            wallMs:Date.now()-started, usage:events.find(e=>e.type==="turn.completed")?.usage ?? null, answer,
            error:status === 0 && answer ? undefined : String(events.find(e=>e.type==="error")?.message ?? err).slice(-550) };
    } finally { await rm(cwd, {recursive:true, force:true}); }
}
