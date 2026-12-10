// Loads the unpacked extension into Chromium and drives a mock claude.ai page.
// Run: node --test tests/extension/e2e.test.js
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

const ROOT = path.resolve(__dirname, "..", "..");
const EXT = path.join(ROOT, "extension");
const SHOTS = process.env.TS_SCREENSHOT_DIR; // set to save screenshots of the tip, toast and popup
const shot = (page, name) => (SHOTS ? page.screenshot({ path: path.join(SHOTS, name) }) : null);
const MOCK = fs.readFileSync(path.join(__dirname, "mock-claude.html"), "utf8");

async function launch() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "ts-profile-"));
  const ctx = await chromium.launchPersistentContext(profile, {
    channel: "chromium",
    headless: true,
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`],
    viewport: { width: 1100, height: 800 },
  });
  await ctx.route("https://claude.ai/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: MOCK }));
  const page = await ctx.newPage();
  await page.goto("https://claude.ai/new");
  return { ctx, page, profile };
}

const shadowText = (page, cls) => page.evaluate((c) => {
  const host = document.getElementById("token-steward-root");
  const el = host && host.shadowRoot.querySelector("." + c);
  return el && !el.hidden ? el.innerText : null;
}, cls);

async function waitFor(fn, ms = 8000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const v = await fn(); if (v) return v; await new Promise((r) => setTimeout(r, 150)); }
  return null;
}

// Chrome derives an unpacked extension's id from its path: sha256 -> first 32 hex digits -> a..p.
function extensionId() {
  const hex = require("node:crypto").createHash("sha256").update(EXT).digest("hex").slice(0, 32);
  return [...hex].map((c) => String.fromCharCode(97 + parseInt(c, 16))).join("");
}

async function readStorage(ctx) {
  const p = await ctx.newPage();
  await p.goto(`chrome-extension://${extensionId()}/popup/popup.html`);
  const data = await p.evaluate(() => new Promise((r) => chrome.storage.local.get(null, r)));
  await shot(p, "ts-popup.png");
  await p.close();
  return data;
}

async function type(page, text) {
  await page.click(".ProseMirror");
  await page.keyboard.type(text);
}

test("tip while typing, no block on send, thanks after switching", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    await waitFor(() => page.evaluate(() => !!document.getElementById("token-steward-root")));

    // A real piece of work first: no tip.
    await type(page, "Design the system architecture for the engagement data platform");
    await page.waitForTimeout(1200);
    assert.strictEqual(await shadowText(page, "ts-tip"), null);
    await page.keyboard.press("Enter");
    await page.waitForTimeout(2000);

    // Light request on Opus with thinking on: tip appears before sending.
    await type(page, "Rephrase this email to the client so it sounds more formal");
    const tip = await waitFor(() => shadowText(page, "ts-tip"));
    assert.ok(tip, "tip should appear");
    assert.match(tip, /polishing an email or message/);
    assert.match(tip, /pick Haiku in the model menu/);
    await shot(page, "ts-tip.png");

    // Inline mode never blocks: Enter sends as usual.
    await page.keyboard.press("Enter");
    assert.strictEqual((await page.evaluate(() => window.sent)).length, 2);
    await page.waitForTimeout(2000);

    // The person switches to Haiku with thinking off, sends two more light requests.
    await page.evaluate(() => {
      document.getElementById("model").textContent = "Haiku 5.5";
      document.getElementById("thinking").setAttribute("aria-pressed", "false");
    });
    await type(page, "ok");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(2000);
    await type(page, "Now shorten the second paragraph");
    await page.keyboard.press("Enter");
    const thanks = await waitFor(() => shadowText(page, "ts-toast"));
    assert.ok(thanks, "thank-you toast should appear");
    assert.match(thanks, /Thank/);
    assert.doesNotMatch(thanks, /about </);
    assert.match(thanks, /less of your usage limit than Opus 5\.5 at high effort/);
    assert.match(thanks, /tokens/);
    assert.doesNotMatch(thanks, /\$/);
    assert.match(thanks, /first tip acted on/i);
    const confetti = await page.evaluate(() =>
      !!document.getElementById("token-steward-root").shadowRoot.querySelector("canvas.ts-confetti"));
    assert.ok(confetti, "a small confetti burst marks the first tip acted on");
    await shot(page, "ts-thanks.png");

    // Savings were recorded, and nothing typed was stored.
    await page.waitForTimeout(2500);
    const local = await readStorage(ctx);
    assert.ok(local.totals.allTime.turns >= 4);
    assert.ok(local.totals.allTime.savings > 0);
    assert.strictEqual(local.totals.tipsAccepted, 1);
    const dump = JSON.stringify(local);
    assert.doesNotMatch(dump, /Rephrase|formal|paragraph/);
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});

test("two claude.ai tabs both count towards the same totals", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    const page2 = await ctx.newPage();
    await page2.goto("https://claude.ai/new");
    for (const p of [page, page2]) {
      await waitFor(() => p.evaluate(() => !!document.getElementById("token-steward-root")));
      await p.evaluate(() => { document.getElementById("model").textContent = "Sonnet 5.5"; });
    }
    // Both tabs are used; a tab only sends again once its previous reply has finished, as on claude.ai.
    const replyDone = (p) => waitFor(() => p.evaluate(() =>
      !document.querySelector('[data-is-streaming="true"]') && !document.querySelector('[aria-label="Stop response"]')), 20000);
    await page.bringToFront();
    await type(page, "Summarize these meeting notes for the partner");
    await page.keyboard.press("Enter");
    await page2.bringToFront();
    await type(page2, "Summarize this memo into key takeaways");
    await page2.keyboard.press("Enter");
    await page.bringToFront();
    await replyDone(page);  // then send straight away: a quick follow-up must not lose the previous reply
    await type(page, "Now translate the summary in french");
    await page.keyboard.press("Enter");
    // Background tabs throttle timers, so give the other tab's reply time to finish.
    const local = await waitFor(async () => {
      const l = await readStorage(ctx);
      return l.totals && l.totals.allTime.turns >= 3 ? l : null;
    }, 20000) || await readStorage(ctx);
    assert.strictEqual(local.totals.allTime.turns, 3);
    assert.strictEqual(local.ledger.length, 3);
    assert.strictEqual(local.state.messageCount, 3);
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});

test("complex work on a light setup gets an upgrade tip", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    await waitFor(() => page.evaluate(() => !!document.getElementById("token-steward-root")));
    await page.evaluate(() => {
      document.getElementById("model").textContent = "Haiku 5.5";
      document.getElementById("thinking").setAttribute("aria-pressed", "false");
    });
    await type(page, "Build an issue tree for why the client's margins fell 4 points");
    const tip = await waitFor(() => shadowText(page, "ts-tip"));
    assert.ok(tip, "upgrade tip should appear");
    assert.match(tip, /issue trees and hypotheses/);
    assert.match(tip, /pick Opus in the model menu/);
    await page.keyboard.press("Enter");
    assert.strictEqual((await page.evaluate(() => window.sent)).length, 1, "never blocks");
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});

test("a draft already in the box gets a tip, and 'Check this page' reports what it sees", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    await waitFor(() => page.evaluate(() => !!document.getElementById("token-steward-root")));
    // Text appears without any typing event (e.g. a restored draft), then the box gets focus.
    await page.evaluate(() => {
      const box = document.querySelector(".ProseMirror");
      box.innerText = "Rephrase your last answer so it's shorter";
      box.focus();
    });
    const tip = await waitFor(() => shadowText(page, "ts-tip"), 6000);
    assert.ok(tip, "tip should appear for a restored draft");

    // The tip must be inside the window.
    const onScreen = await page.evaluate(() => {
      const r = document.getElementById("token-steward-root").shadowRoot.querySelector(".ts-tip").getBoundingClientRect();
      return r.top >= 0 && r.bottom <= window.innerHeight && r.left >= 0 && r.right <= window.innerWidth;
    });
    assert.ok(onScreen, "tip should be fully on screen");

    // Diagnostics, as the popup's "Check this page" asks for them.
    const p = await ctx.newPage();
    await p.goto(`chrome-extension://${extensionId()}/popup/popup.html`);
    const d = await p.evaluate(() => new Promise((resolve) => chrome.tabs.query({}, (tabs) => {
      let pending = tabs.length, found = null;
      for (const t of tabs) chrome.tabs.sendMessage(t.id, { type: "token-steward-diagnose" }, (r) => {
        void chrome.runtime.lastError;
        if (r) found = r;
        if (--pending === 0) resolve(found);
      });
    })));
    await p.close();
    assert.ok(d, "content script should answer");
    assert.strictEqual(d.composer, true);
    assert.strictEqual(d.modelKey, "claude-opus-5-5");
    assert.match(d.tip, /rewording text/);
    assert.match(d.why, /should be showing/);
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});

test("'Show a tip every time' lifts the spacing rules", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    await waitFor(() => page.evaluate(() => !!document.getElementById("token-steward-root")));
    const light = "Rephrase this email to the client so it sounds more formal";

    // First light request gets a tip; send it anyway.
    await type(page, light);
    assert.ok(await waitFor(() => shadowText(page, "ts-tip")), "first tip");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(2000);

    // Right away, a second one is held back by the spacing rules...
    await type(page, "Proofread this paragraph please");
    await page.waitForTimeout(2000);
    assert.strictEqual(await shadowText(page, "ts-tip"), null, "spaced out by default");

    // ...until the person ticks "Show a tip every time" in the toolbar window.
    const p = await ctx.newPage();
    await p.goto(`chrome-extension://${extensionId()}/popup/popup.html`);
    await p.check("#every-tip");
    await p.waitForTimeout(300);
    await p.close();
    await page.bringToFront();
    await page.click(".ProseMirror");
    await page.keyboard.type(" now");
    assert.ok(await waitFor(() => shadowText(page, "ts-tip")), "tip shows with the switch on");
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});

test("effort shown inside the model button, including claude.ai's 'Extra'", { timeout: 60000 }, async () => {
  const { ctx, page, profile } = await launch();
  try {
    await waitFor(() => page.evaluate(() => !!document.getElementById("token-steward-root")));
    // Layout like claude.ai: one button reads "Opus 5.5 Extra", no separate thinking toggle.
    await page.evaluate(() => {
      document.getElementById("model").textContent = "Opus 5.5 Extra";
      document.getElementById("thinking").remove();
    });
    await type(page, "translate");
    assert.ok(await waitFor(() => shadowText(page, "ts-tip")), "a one-word light request on Opus gets a tip");
    const p = await ctx.newPage();
    await p.goto(`chrome-extension://${extensionId()}/popup/popup.html`);
    const d = await p.evaluate(() => new Promise((resolve) => chrome.tabs.query({}, (tabs) => {
      let pending = tabs.length, found = null;
      for (const t of tabs) chrome.tabs.sendMessage(t.id, { type: "token-steward-diagnose" }, (r) => {
        void chrome.runtime.lastError;
        if (r) found = r;
        if (--pending === 0) resolve(found);
      });
    })));
    await p.close();
    assert.strictEqual(d.modelKey, "claude-opus-5-5");
    assert.strictEqual(d.effort, "xhigh");
  } finally {
    await ctx.close();
    try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* best effort */ }
  }
});
