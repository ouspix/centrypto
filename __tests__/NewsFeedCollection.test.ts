import fs from "fs";
import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => { vi.unstubAllGlobals(); });

describe("extension feed collection", () => {
    it("fetches public previews and feeds without tabs while the browser lane is waiting", async () => {
        const tasks = [
            { id: "1", source: { id: "1", adapter: "rss", url: "https://example.com/rss/1" } },
            { id: "2", source: { id: "2", adapter: "telegram", url: "https://t.me/s/TreeNewsFeed" } }
        ];
        const chrome = {
            storage: { local: { get: vi.fn(async key => key === "bridgeToken" ? { bridgeToken: "paired" } : {}), set: vi.fn(async () => {}), remove: vi.fn() }, session: { get: vi.fn(async () => ({})) } },
            permissions: { contains: vi.fn(async () => true) },
            tabs: { create: vi.fn() },
            offscreen: { createDocument: vi.fn(async () => new Promise(resolve => setTimeout(resolve, 10))) },
            runtime: { getURL: vi.fn(file => `chrome-extension://collector/${file}`), getContexts: vi.fn(async () => []), sendMessage: vi.fn(async (_message: unknown) => ({ status: "healthy", captures: [] })), onInstalled: { addListener: vi.fn() }, onStartup: { addListener: vi.fn() } },
            alarms: { get: vi.fn(async () => ({})), onAlarm: { addListener: vi.fn() } }
        };
        const served = new Set<string>();
        const fetch = vi.fn(async (url, options) => {
            if (tasks.some(task => task.source.url === url)) {
                expect(options).toMatchObject({ credentials: "omit", redirect: "error" });
                const markup = url === tasks[0].source.url ? "<rss><channel/></rss>" : "<div class='tgme_widget_message'></div>";
                let read = false;
                return { ok: true, status: 200, body: { getReader: () => ({ read: async () => read ? { done: true } : (read = true, { done: false, value: Buffer.from(markup) }), cancel: vi.fn(async () => {}) }) } };
            }
            if (String(url).endsWith("/v1/tasks/browser")) await browserLane;
            const task = String(url).endsWith("/v1/tasks/feeds") ? tasks[0] : String(url).endsWith("/v1/tasks/telegram") ? tasks[1] : null;
            return { ok: true, json: async () => {
                if (!task || served.has(task.id)) return { tasks: [] };
                served.add(task.id);
                return { tasks: [task] };
            } };
        });
        let releaseBrowser!: () => void;
        const browserLane = new Promise<void>(resolve => { releaseBrowser = resolve; });
        vi.stubGlobal("chrome", chrome);
        vi.stubGlobal("fetch", fetch);
        await import("../collector/extension/background.js");
        await waitFor(() => expect(chrome.runtime.sendMessage).toHaveBeenCalledTimes(2));
        expect(chrome.offscreen.createDocument).toHaveBeenCalledTimes(1);
        expect(chrome.offscreen.createDocument).toHaveBeenCalledWith(expect.objectContaining({ reasons: ["DOM_PARSER"] }));
        expect(chrome.tabs.create).not.toHaveBeenCalled();
        expect(chrome.runtime.sendMessage.mock.calls.map(([message]) => message)).toEqual(expect.arrayContaining([
            expect.objectContaining({ target: "rss-parser", source: expect.objectContaining({ feedXml: "<rss><channel/></rss>" }) }),
            expect.objectContaining({ target: "rss-parser", source: expect.objectContaining({ telegramHtml: "<div class='tgme_widget_message'></div>" }) }),
        ]));
        await waitFor(() => expect(fetch.mock.calls.filter(([url]) => String(url).endsWith("/v1/captures"))).toHaveLength(2));
        for (const [, options] of fetch.mock.calls.filter(([url]) => String(url).endsWith("/v1/captures"))) expect(options.body).not.toMatch(/feedXml|telegramHtml/);
        const taskRequests = (lane: string) => fetch.mock.calls.filter(([url]) => String(url).endsWith(`/v1/tasks/${lane}`));
        await waitFor(() => expect(taskRequests("feeds")).toHaveLength(2));
        const onAlarm = chrome.alarms.onAlarm.addListener.mock.calls[0][0];
        onAlarm({ name: "collector" });
        await waitFor(() => expect(taskRequests("feeds")).toHaveLength(3));
        expect(taskRequests("browser")).toHaveLength(1);
        releaseBrowser();
    });
    it("refuses feed-parser messages from other extensions or web tabs", () => {
        const addListener = vi.fn();
        new Function("chrome", fs.readFileSync("collector/extension/rss-parser.js", "utf8"))({ runtime: { id: "collector", onMessage: { addListener } } });
        const handler = addListener.mock.calls[0][0];
        const message = { target: "rss-parser", source: { adapter: "rss", feedXml: "<rss/>" } };
        const respond = vi.fn();
        expect(handler(message, { id: "foreign" }, respond)).toBe(false);
        expect(handler(message, { id: "collector", tab: { id: 1 } }, respond)).toBe(false);
        expect(respond).not.toHaveBeenCalled();
    });
});
