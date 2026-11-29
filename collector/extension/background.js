import { parseBithumbNotices } from "./bithumb-notices.mjs";

const BRIDGE = "http://127.0.0.1:4318";
const pollingLanes = new Set();
let initializing = false;
let foregroundQueue = Promise.resolve();
let creatingFeedParser = null;
async function request(route, method = "GET", body) {
    const { bridgeToken } = await chrome.storage.local.get("bridgeToken");
    if (!bridgeToken) throw new Error("Collector is not paired");
    const response = await fetch(BRIDGE + route, { method, headers: { Authorization: `Bearer ${bridgeToken}`, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(15000) });
    if (!response.ok) throw new Error(`Bridge ${response.status}`);
    return response.json();
}
async function collect(task) {
    const url = new URL(task.source.url);
    const telegramPreview = task.source.adapter === "telegram" && url.hostname === "t.me" && url.pathname.startsWith("/s/");
    if (task.source.adapter === "rss" || telegramPreview) return collectMarkup(task, telegramPreview);
    const foreground = task.source.adapter === "telegram" && url.hostname === "web.telegram.org";
    if (!foreground) return collectSource(task, false);
    const pending = foregroundQueue.then(() => collectSource(task, true));
    foregroundQueue = pending.catch(() => {});
    return pending;
}
async function collectMarkup(task, telegramPreview) {
    let stage = "navigation";
    try {
        const url = new URL(task.source.url);
        if (url.protocol !== "https:" || url.username || url.password || url.port) throw new Error("Invalid feed URL");
        if (!(await chrome.permissions.contains({ origins: [url.origin + "/*"] }))) return await request("/v1/captures", "POST", { taskId: task.id, status: "permission_required", captures: [] });
        // CoinDesk canonicalized this path to a slashless URL (308). Keep
        // redirects rejected, request the known same-origin feed directly.
        if(url.hostname==="www.coindesk.com"&&url.pathname==="/arc/outboundfeeds/rss/")url.pathname="/arc/outboundfeeds/rss";
        const bithumbNotices = task.source.feedFormat === "bithumb-notices";
        const accept = telegramPreview ? "text/html" : bithumbNotices ? "application/json" : "application/rss+xml, application/atom+xml, application/xml, text/xml";
        const timeout = telegramPreview ? 25000 : 15000;
        const response = await fetch(url.href, { credentials: "omit", redirect: "error", headers: { Accept: accept }, signal: AbortSignal.timeout(timeout) });
        if (!response.ok) {
            const status = !telegramPreview && [401, 403].includes(response.status) ? "inaccessible" : "parser_failed";
            return await request("/v1/captures", "POST", { taskId: task.id, status, captures: [], failureStage: stage, httpStatus: response.status });
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let bytes = 0;
        let feedBody = "";
        try {
            for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                bytes += value.byteLength;
                if (bytes > 5_000_000) throw new Error("Feed too large");
                feedBody += decoder.decode(value, { stream: true });
            }
            feedBody += decoder.decode();
        } finally { await reader.cancel().catch(() => {}); }
        stage = "extract";
        if (bithumbNotices) {
            const result = parseBithumbNotices(task.source, feedBody);
            stage = "submit";
            return await request("/v1/captures", "POST", { taskId: task.id, ...result });
        }
        const parserUrl = chrome.runtime.getURL("rss-parser.html");
        const contexts = await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"], documentUrls: [parserUrl] });
        if (!contexts.length) {
            if (!creatingFeedParser) creatingFeedParser = chrome.offscreen.createDocument({ url: "rss-parser.html", reasons: ["DOM_PARSER"], justification: "Parse registered public feeds and Telegram previews without tabs or media." }).finally(() => { creatingFeedParser = null; });
            await creatingFeedParser;
        }
        const markup = telegramPreview ? { telegramHtml: feedBody } : { feedXml: feedBody };
        const result = await chrome.runtime.sendMessage({ target: "rss-parser", source: { ...task.source, ...markup, seenIds: task.seenIds || [] } });
        if (!result) throw new Error("Feed parser unavailable");
        stage = "submit";
        await request("/v1/captures", "POST", { taskId: task.id, ...result, ...(result.status === "parser_failed" ? { failureStage: "extract" } : {}) });
    } catch (error) {
        await request("/v1/captures", "POST", { taskId: task.id, status: "parser_failed", captures: [], failureStage: stage, errorName: error?.name || "Error" }).catch(() => {});
    }
}
async function collectSource(task, foreground) {
    let tab;
    let previousTabId;
    let stage = "navigation";
    try {
        const permitted = await chrome.permissions.contains({ origins: [new URL(task.source.url).origin + "/*"] });
        if (!permitted) return await request("/v1/captures", "POST", { taskId: task.id, status: "permission_required", captures: [] });
        if (foreground) previousTabId = (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0]?.id;
        tab = await chrome.tabs.create({ url: "about:blank", active: false });
        await chrome.storage.session.set({ [`collectorTab:${tab.id}`]: task.id });
        // Telegram intentionally opens unread history in background tabs. Briefly
        // foreground the selected group so its normal client loads the live end.
        await chrome.tabs.update(tab.id, { url: task.source.url, ...(foreground ? { active: true } : {}) });
        const expected = new URL(task.source.url);
        for (let attempt = 0; ; attempt++) {
            const state = await chrome.tabs.get(tab.id);
            if (state.status === "complete" && !state.pendingUrl && state.url?.startsWith("https:")) {
                const actual = new URL(state.url);
                if (!(await chrome.permissions.contains({ origins: [actual.origin + "/*"] }))) {
                    return await request("/v1/captures", "POST", { taskId: task.id, status: "inaccessible", captures: [] });
                }
                if (actual.origin === expected.origin || task.source.adapter !== "telegram") break;
                return await request("/v1/captures", "POST", { taskId: task.id, status: "inaccessible", captures: [] });
            }
            if (attempt === 39) throw new DOMException("Source did not finish navigating", "TimeoutError");
            await new Promise(resolve => setTimeout(resolve, 500));
        }
        // Every capture is initiated by a leased, allowlisted source task. Normal browsing is never captured.
        stage = "inject";
        await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["extractor.js"] });
        stage = "extract";
        const results = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: async source => globalThis.CentryptoExtract(source), args: [{ ...task.source, seenIds: task.seenIds || [] }] });
        const result = results[0]?.result;
        if (!result) throw new Error("No extraction result");
        stage = "submit";
        await request("/v1/captures", "POST", { taskId: task.id, ...result });
    } catch (error) {
        // No page contents, account details, or tokens enter diagnostic logs.
        await request("/v1/captures", "POST", { taskId: task.id, status: "parser_failed", captures: [], failureStage: stage, errorName: error?.name || "Error" }).catch(() => {});
    } finally { if (tab?.id) {
        if (foreground && previousTabId) {
            const active = (await chrome.tabs.query({ active: true, lastFocusedWindow: true }).catch(() => []))[0]?.id;
            if (active === tab.id) await chrome.tabs.update(previousTabId, { active: true }).catch(() => {});
        }
        await chrome.tabs.remove(tab.id).catch(() => {});
        await chrome.storage.session.remove(`collectorTab:${tab.id}`);
    } }
}
async function poll() {
    await Promise.allSettled([drain("feeds", 3), drain("telegram", 2), drain("browser", 2)]);
}
async function drain(lane, concurrency) {
    if (pollingLanes.has(lane)) return;
    pollingLanes.add(lane);
    // Isolate slow Telegram responses and browser navigations from feed leases.
    try {
        for (let batch = 0; batch < 6; batch++) {
            const { tasks } = await request(`/v1/tasks/${lane}`);
            await chrome.storage.local.set({ lastBridgeSuccess: new Date().toISOString() }).catch(() => {});
            if (!tasks.length) break;
            await Promise.allSettled(tasks.slice(0, concurrency).map(collect));
        }
    } finally {
        pollingLanes.delete(lane);
    }
}
async function initialize() {
    if (initializing) return;
    initializing = true;
    const stored = await chrome.storage.local.get(null);
    // Tab IDs are only valid for one browser session. Discard old local markers
    // without closing tabs that may now belong to a human sign-in session.
    for (const key of Object.keys(stored).filter(key => key.startsWith("collectorTab:"))) {
        await chrome.storage.local.remove(key);
    }
    const currentSession = await chrome.storage.session.get(null);
    for (const key of Object.keys(currentSession).filter(key => key.startsWith("collectorTab:"))) {
        await chrome.tabs.remove(Number(key.split(":")[1])).catch(() => {});
        await chrome.storage.session.remove(key);
    }
    if (!(await chrome.alarms.get("collector"))) await chrome.alarms.create("collector", { periodInMinutes: 0.5 });
    initializing = false;
    await poll();
}
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === "collector") void poll(); });
chrome.runtime.onInstalled.addListener(() => { void initialize(); });
chrome.runtime.onStartup.addListener(() => { void initialize(); });
void initialize();
