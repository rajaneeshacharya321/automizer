import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { setImmediate as yieldTurn } from "node:timers/promises";
import { runInNewContext } from "node:vm";
import test from "node:test";

const source = await readFile(new URL("./background.js", import.meta.url), "utf8");

function eventHook() {
  let listener;
  return {
    addListener(fn) { listener = fn; },
    fire(...args) { return listener?.(...args); },
  };
}

function makeHarness({ deferIdentity = false, failFirstFetch = false, failFirstInjection = false, deferFetch = false } = {}) {
  const sockets = [];
  let fetchCalls = 0;
  let resolveFetch;
  let reloadCalls = 0;
  let resolveIdentity;
  const identity = deferIdentity
    ? new Promise(resolve => { resolveIdentity = resolve; })
    : Promise.resolve({ email: "same-profile@example.com" });
  const message = eventHook();
  const removed = eventHook();
  const alarm = eventHook();
  const installed = eventHook();
  const updatedTabs = [];
  const tabQueries = [];
  const injectedScripts = [];
  const intervals = [];
  let injectionCalls = 0;

  class FakeWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      this.sent = [];
      sockets.push(this);
    }
    send(value) { this.sent.push(value); }
    open() {
      this.readyState = 1;
      this.onopen?.();
    }
    ready() {
      this.onmessage?.({ data: JSON.stringify({ type: "ready" }) });
    }
    disconnect() {
      this.readyState = 3;
      this.onclose?.();
    }
  }

  const chrome = {
    identity: {
      getProfileUserInfo: () => identity,
    },
    runtime: {
      onMessage: message,
      onRemoved: undefined,
      onInstalled: installed,
      getURL: name => `chrome-extension://test/${name}`,
      getManifest: () => ({
        version: "0.3.14",
        host_permissions: ["https://claude.ai/*", "https://chatgpt.com/*"],
        content_scripts: [
          { matches: ["https://claude.ai/*", "https://chatgpt.com/*"], js: ["reset_hook.js"], world: "MAIN" },
          { js: ["content.js"] },
        ],
      }),
      reload() { reloadCalls += 1; },
    },
    tabs: {
      onRemoved: removed,
      update: async (id, options) => updatedTabs.push({ id, options }),
      query: async options => {
        tabQueries.push(options);
        return [{ id: 801 }, { id: 802 }];
      },
    },
    scripting: {
      executeScript: async options => {
        injectedScripts.push(options);
        injectionCalls += 1;
        if (failFirstInjection && injectionCalls === 1) throw new Error("simulated injection failure");
      },
    },
    alarms: { create() {}, onAlarm: alarm },
  };

  runInNewContext(source, {
    chrome,
    fetch: async () => {
      fetchCalls += 1;
      if (deferFetch) {
        return await new Promise(resolve => {
          resolveFetch = () => resolve({ text: async () => "test-token 8767" });
        });
      }
      if (failFirstFetch && fetchCalls === 1) throw new Error("simulated token fetch failure");
      return { text: async () => "test-token 8767" };
    },
    WebSocket: FakeWebSocket,
    setInterval(callback, delay) {
      intervals.push({ callback, delay });
      return intervals.length;
    },
    console: { warn() {} },
    Number,
    Map,
    Set,
    JSON,
    Promise,
  });

  return {
    sockets,
    message,
    removed,
    alarm,
    updatedTabs,
    installed,
    tabQueries,
    injectedScripts,
    intervals,
    resolveIdentity: () => resolveIdentity?.({ email: "same-profile@example.com" }),
    fetchCalls: () => fetchCalls,
    resolveFetch: () => resolveFetch?.(),
    reloadCalls: () => reloadCalls,
  };
}

async function waitFor(predicate) {
  for (let i = 0; i < 30; i += 1) {
    if (predicate()) return;
    await yieldTurn();
  }
  assert.fail("timed out waiting for the stubbed extension event");
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
}

function sent(socket) {
  return socket.sent.map(value => JSON.parse(value));
}

test("per-tab reports use trusted sender IDs, replay on reconnect, and retry exact removals", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/one", state: "replying", tab_id: 999 } },
    { tab: { id: 101 } },
  );
  h.message.fire(
    { report: { url: "https://chatgpt.com/c/two", state: "approval", tab_id: 999 } },
    { tab: { id: 202 } },
  );

  const first = h.sockets[0];
  first.open();
  first.ready();
  await settle();

  const firstReports = sent(first).filter(item => item.type === "report");
  assert.deepEqual(firstReports.map(item => item.tab_id).sort(), [101, 202]);
  assert.deepEqual(firstReports.map(item => item.email), [
    "same-profile@example.com",
    "same-profile@example.com",
  ]);
  assert.equal(firstReports.some(item => item.tab_id === 999), false);
  assert.deepEqual(
    h.updatedTabs.map(item => item.id).sort(),
    [101, 202],
  );

  // A new websocket receives both still-open tabs again.
  first.disconnect();
  h.alarm.fire({ name: "link" });
  await waitFor(() => h.sockets.length === 2);
  const second = h.sockets[1];
  second.open();
  second.ready();
  await settle();

  const replayed = sent(second).filter(item => item.type === "report");
  assert.deepEqual(replayed.map(item => item.tab_id).sort(), [101, 202]);

  // A live close is reported immediately and only for that tab.
  h.removed.fire(101);
  await settle();
  assert.deepEqual(
    sent(second).filter(item => item.type === "remove").map(item => item.tab_id),
    [101],
  );

  // If another tab closes while disconnected, its tombstone is retried after ready.
  second.disconnect();
  h.removed.fire(202);
  await waitFor(() => h.sockets.length === 3);
  const third = h.sockets[2];
  third.open();
  third.ready();
  await settle();

  assert.deepEqual(
    sent(third).filter(item => item.type === "remove").map(item => item.tab_id),
    [202],
  );
  assert.equal(sent(third).some(item => item.type === "report" && item.tab_id === 101), false);
  assert.equal(sent(third).some(item => item.type === "report" && item.tab_id === 202), false);
});

test("late identity resolution cannot send an old-socket report onto the replacement socket", async () => {
  const h = makeHarness({ deferIdentity: true });
  await waitFor(() => h.sockets.length === 1);

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/late-report", state: "replying" } },
    { tab: { id: 303 } },
  );
  const first = h.sockets[0];
  first.open();
  first.ready(); // replay begins and waits for profile identity
  await settle();

  first.disconnect();
  h.alarm.fire({ name: "link" });
  await waitFor(() => h.sockets.length === 2);
  const second = h.sockets[1];
  second.open();
  second.ready(); // replacement replay waits for the same identity promise
  h.resolveIdentity();
  await settle();

  assert.equal(sent(first).filter(item => item.type === "report").length, 0);
  const currentReports = sent(second).filter(item => item.type === "report");
  assert.equal(currentReports.length, 1);
  assert.equal(currentReports[0].tab_id, 303);
});

test("late identity resolution cannot send an old-socket removal onto the replacement socket", async () => {
  const h = makeHarness({ deferIdentity: true });
  await waitFor(() => h.sockets.length === 1);

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/late-removal", state: "quiet" } },
    { tab: { id: 404 } },
  );
  const first = h.sockets[0];
  first.open();
  first.ready();
  await settle();

  h.removed.fire(404); // immediate removal send waits for profile identity
  first.disconnect();
  h.alarm.fire({ name: "link" });
  await waitFor(() => h.sockets.length === 2);
  const second = h.sockets[1];
  second.open();
  second.ready(); // tombstone replay waits for the same identity promise
  h.resolveIdentity();
  await settle();

  assert.equal(sent(first).filter(item => item.type === "remove").length, 0);
  const currentRemovals = sent(second).filter(item => item.type === "remove");
  assert.equal(currentRemovals.length, 1);
  assert.equal(currentRemovals[0].tab_id, 404);
});

test("invalid sender tab IDs are ignored without tab updates or reports", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);

  const report = { report: { url: "https://chatgpt.com/c/invalid", state: "replying" } };
  h.message.fire(report, {});
  for (const id of [-1, "505", 5.5, Number.MAX_SAFE_INTEGER + 1]) {
    h.message.fire(report, { tab: { id } });
  }

  const socket = h.sockets[0];
  socket.open();
  socket.ready();
  await settle();

  assert.deepEqual(h.updatedTabs, []);
  assert.deepEqual(sent(socket).filter(item => item.type === "report"), []);
});

test("a reused Chrome tab ID clears its stale removal tombstone", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);
  const first = h.sockets[0];
  first.open();
  first.ready();

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/old-tab", state: "quiet" } },
    { tab: { id: 505 } },
  );
  await settle();
  assert.equal(sent(first).filter(item => item.type === "report").length, 1);

  first.disconnect();
  h.removed.fire(505); // removal is queued because the socket is disconnected
  await waitFor(() => h.sockets.length === 2);

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/reused-tab", state: "approval" } },
    { tab: { id: 505 } },
  );
  const second = h.sockets[1];
  second.open();
  second.ready();
  await settle();

  const reports = sent(second).filter(item => item.type === "report");
  assert.equal(reports.length, 1);
  assert.equal(reports[0].tab_id, 505);
  assert.equal(reports[0].url, "https://chatgpt.com/c/reused-tab");
  assert.deepEqual(sent(second).filter(item => item.type === "remove"), []);
});

test("extension installation injects declared scripts into tabs matching host permissions", async () => {
  const h = makeHarness();
  await h.installed.fire();

  assert.deepEqual(JSON.parse(JSON.stringify(h.tabQueries)), [{
    url: ["https://claude.ai/*", "https://chatgpt.com/*"],
  }]);
  assert.deepEqual(
    JSON.parse(JSON.stringify(h.injectedScripts.map(item => ({ tabId: item.target.tabId, files: item.files, world: item.world })))),
    [
      { tabId: 801, files: ["reset_hook.js"], world: "MAIN" },
      { tabId: 801, files: ["content.js"], world: "ISOLATED" },
      { tabId: 802, files: ["reset_hook.js"], world: "MAIN" },
      { tabId: 802, files: ["content.js"], world: "ISOLATED" },
    ],
  );
});

test("alarm reconnects a closed websocket and replays the latest report", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);
  const first = h.sockets[0];

  h.message.fire(
    { report: { url: "https://chatgpt.com/c/alarm-replay", state: "replying" } },
    { tab: { id: 606 } },
  );
  first.open();
  first.ready();
  await settle();
  assert.equal(sent(first).filter(item => item.type === "report").length, 1);

  first.disconnect();
  h.alarm.fire({ name: "link" });
  await waitFor(() => h.sockets.length === 2);
  const second = h.sockets[1];
  second.open();
  second.ready();
  await settle();

  const replayed = sent(second).filter(item => item.type === "report");
  assert.equal(replayed.length, 1);
  assert.equal(replayed[0].tab_id, 606);
});

test("alarm retries the initial token fetch failure and replays a retained report", async () => {
  const h = makeHarness({ failFirstFetch: true });
  h.message.fire(
    { report: { url: "https://chatgpt.com/c/fetch-retry", state: "replying" } },
    { tab: { id: 707 } },
  );

  await waitFor(() => h.fetchCalls() === 1);
  await settle();
  assert.equal(h.sockets.length, 0);

  h.alarm.fire({ name: "link" });
  await waitFor(() => h.sockets.length === 1);
  assert.equal(h.fetchCalls(), 2);

  const socket = h.sockets[0];
  socket.open();
  socket.ready();
  await settle();

  const reports = sent(socket).filter(item => item.type === "report");
  assert.equal(reports.length, 1);
  assert.equal(reports[0].tab_id, 707);
  assert.equal(reports[0].url, "https://chatgpt.com/c/fetch-retry");
});

test("websocket sends one hello with the token and manifest version only after open", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);

  const socket = h.sockets[0];
  assert.deepEqual(sent(socket), []);
  socket.open();

  assert.deepEqual(sent(socket), [{
    type: "hello",
    token: "test-token",
    version: "0.3.14",
  }]);
});

test("a mismatched server version requests reload and does not process ready replay", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);
  h.message.fire(
    { report: { url: "https://chatgpt.com/c/version-mismatch", state: "replying" } },
    { tab: { id: 808 } },
  );

  const socket = h.sockets[0];
  socket.open();
  socket.onmessage({ data: JSON.stringify({ type: "ready", version: "0.3.15" }) });
  await settle();

  assert.equal(h.reloadCalls(), 1);
  assert.equal(sent(socket).filter(item => item.type === "report").length, 0);
});

test("matching and versionless ready messages do not request reload", async () => {
  for (const version of ["0.3.14", undefined]) {
    const h = makeHarness();
    await waitFor(() => h.sockets.length === 1);
    h.message.fire(
      { report: { url: "https://chatgpt.com/c/version-ok", state: "replying" } },
      { tab: { id: 809 } },
    );

    const socket = h.sockets[0];
    socket.open();
    const ready = { type: "ready" };
    if (version) ready.version = version;
    socket.onmessage({ data: JSON.stringify(ready) });
    await settle();

    assert.equal(h.reloadCalls(), 0);
    const reports = sent(socket).filter(item => item.type === "report");
    assert.equal(reports.length, 1);
    assert.equal(reports[0].tab_id, 809);
  }
});

test("keepalive is registered at 20 seconds and pings only an open ready socket", async () => {
  const h = makeHarness();
  await waitFor(() => h.sockets.length === 1);
  assert.equal(h.intervals.length, 1);
  assert.equal(h.intervals[0].delay, 20_000);

  const socket = h.sockets[0];
  h.intervals[0].callback();
  assert.deepEqual(sent(socket), []);

  socket.open();
  socket.ready();
  h.intervals[0].callback();
  assert.deepEqual(
    sent(socket).filter(item => item.type === "ping"),
    [{ type: "ping" }],
  );

  socket.disconnect();
  h.intervals[0].callback();
  assert.equal(sent(socket).filter(item => item.type === "ping").length, 1);
});

test("concurrent link alarms do not start parallel token fetches or websockets", async () => {
  const h = makeHarness({ deferFetch: true });
  await waitFor(() => h.fetchCalls() === 1);

  h.alarm.fire({ name: "link" });
  h.alarm.fire({ name: "link" });
  h.alarm.fire({ name: "link" });
  await settle();
  assert.equal(h.fetchCalls(), 1);
  assert.equal(h.sockets.length, 0);

  h.resolveFetch();
  await waitFor(() => h.sockets.length === 1);
  assert.equal(h.fetchCalls(), 1);

  const socket = h.sockets[0];
  socket.open();
  socket.ready();
  await settle();
  assert.equal(h.sockets.length, 1);
  assert.equal(sent(socket).filter(item => item.type === "hello").length, 1);
});

test("unknown tab-close events are ignored while websocket is ready or disconnected", async () => {
  const readyHarness = makeHarness();
  await waitFor(() => readyHarness.sockets.length === 1);
  const readySocket = readyHarness.sockets[0];
  readySocket.open();
  readySocket.ready();
  readyHarness.removed.fire(9001);
  await settle();
  assert.deepEqual(sent(readySocket).filter(item => item.type === "remove"), []);
  assert.equal(readyHarness.sockets.length, 1);

  const disconnectedHarness = makeHarness();
  await waitFor(() => disconnectedHarness.sockets.length === 1);
  disconnectedHarness.sockets[0].disconnect();
  disconnectedHarness.removed.fire(9002);
  await settle();
  assert.equal(disconnectedHarness.sockets.length, 1);
  assert.equal(disconnectedHarness.fetchCalls(), 1);
});

test("one failed content-script injection does not abort remaining install injections", async () => {
  const h = makeHarness({ failFirstInjection: true });
  await h.installed.fire();
  await settle();

  assert.deepEqual(
    JSON.parse(JSON.stringify(h.injectedScripts.map(item => ({ tabId: item.target.tabId, files: item.files, world: item.world })))),
    [
      { tabId: 801, files: ["reset_hook.js"], world: "MAIN" },
      { tabId: 801, files: ["content.js"], world: "ISOLATED" },
      { tabId: 802, files: ["reset_hook.js"], world: "MAIN" },
      { tabId: 802, files: ["content.js"], world: "ISOLATED" },
    ],
  );
});
