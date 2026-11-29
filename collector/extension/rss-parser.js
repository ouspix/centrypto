chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (sender.id !== chrome.runtime.id || sender.tab || message?.target !== "rss-parser") return false;
    const source = message.source;
    const isFeed = source?.adapter === "rss" && typeof source.feedXml === "string";
    const isPreview = source?.adapter === "telegram" && typeof source.telegramHtml === "string";
    if (!isFeed && !isPreview) return false;
    // Text is parsed into detached documents only. No remote scripts, media,
    // frames, links or instructions from a feed are activated.
    globalThis.CentryptoExtract(source).then(respond).catch(() => respond({ status: "parser_failed", captures: [] }));
    return true;
});
