const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const context = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(root, "ui/view.js"), "utf8"), context);
const { TYPES, EXAMPLES, PREVIEW_BUDGET, readiness, transportBlocker } = context.window.WxView;

function report(overrides = {}) {
  return {
    companion: { state: "connected", node_name: "WxAlerts" },
    feed: { state: "connected", source: "live" },
    transmit: { enabled: true, blocked_reason: null, warning_types_enabled: 9,
      channel_name: "#wx", channel_index: 0, text_budget_bytes: 150 },
    config_errors: [],
    ...overrides
  };
}

test("preview contains all nine documented example warnings, each fitting 136 UTF-8 bytes", () => {
  const docs = fs.readFileSync(path.join(root, "docs/mesh-narratives.md"), "utf8");
  assert.equal(PREVIEW_BUDGET, 136);
  assert.deepEqual(Object.keys(EXAMPLES).sort(), Object.keys(TYPES).sort());
  for (const [code, text] of Object.entries(EXAMPLES)) {
    assert.ok(docs.includes("| `" + code + "` | new | " + text + " |"), code);
    assert.ok(text.startsWith("NWS " + TYPES[code]), code);
    assert.ok(Buffer.byteLength(text, "utf8") <= PREVIEW_BUDGET, code);
    assert.ok(text.endsWith("."), code);
  }
});

test("only a current, identified live feed and prepared, enabled transport can be ready", () => {
  const current = report();
  assert.equal(readiness(current, true).tone, "ready");
  assert.equal(readiness(current, true).title, "Ready to relay warnings");
  for (const bad of [
    report({ feed: { state: "not_configured", source: "none" } }),
    report({ feed: { state: "connected", source: "developer" } }),
    report({ feed: { state: "connected", detail: "Developer file feed." } }),
    report({ feed: { state: "connected" } }),
    report({ feed: { state: "connecting", source: "live" } }),
    report({ feed: { state: "disconnected", source: "live" } }),
    report({ companion: { state: "disconnected" } }),
    report({ config_errors: ["Invalid configuration"] }),
    report({ transmit: { ...current.transmit, enabled: false } }),
    report({ transmit: { ...current.transmit, channel_name: null } }),
    report({ transmit: { ...current.transmit, channel_index: null } }),
    report({ transmit: { ...current.transmit, text_budget_bytes: 128 } }),
    report({ transmit: { ...current.transmit, blocked_reason: "Channel key mismatch." } }),
    report({ transmit: { ...current.transmit, warning_types_enabled: 0 } }),
    report({ transmit: { ...current.transmit, warning_types_enabled: undefined } }),
  ]) assert.notEqual(readiness(bad, true).tone, "ready", JSON.stringify(bad));
  assert.equal(readiness(current, false).title, "Live warning status unavailable");
  assert.equal(readiness(current, true, { transmit_enabled: false, channel_name: "#wx" }).title,
    "Waiting for settings to take effect");
  assert.equal(readiness(current, true, { transmit_enabled: true, channel_name: "#other" }).tone, "caution");
  assert.notEqual(readiness(null, false).tone, "ready");
});

test("operator test transport can be ready without a live feed, but not without a current report or prepared channel", () => {
  const current = report({ feed: { state: "not_configured", source: "none" } });
  assert.equal(transportBlocker(current, true), "");
  assert.ok(transportBlocker(current, false));
  assert.ok(transportBlocker(report({ transmit: { ...current.transmit, channel_index: null } }), true));
  assert.ok(transportBlocker(report({ transmit: { ...current.transmit, enabled: false } }), true));
  assert.ok(transportBlocker(report({ config_errors: ["Invalid settings"] }), true));
  assert.ok(transportBlocker(report({ transmit: { ...current.transmit, blocked_reason: "Wrong key" } }), true));
});

const account = { window: {}, URLSearchParams };
vm.runInNewContext(fs.readFileSync(path.join(root, "ui/account.js"), "utf8"), account);
const { readReturn, describe, canOpen } = account.window.WxAccount;

test("a sign-in result is read from the fragment, then the query, and nothing else", () => {
  const plain = (value) => value && { ...value };
  assert.deepEqual(plain(readReturn("#code=c&state=s", "")), { code: "c", state: "s" });
  assert.deepEqual(plain(readReturn("", "?code=c&state=s")), { code: "c", state: "s" });
  assert.deepEqual(plain(readReturn("#error=access_denied&state=s&code=c", "")), { code: "", state: "s" });
  for (const hash of ["", "#", "#section", "#code=c", "#state=s"]) assert.equal(readReturn(hash, ""), null);
});

test("the account panel offers one action and only opens the WxAlerts sign-in page", () => {
  const show = (state, extra) => describe({ account: { state, ...extra } }, true);
  assert.equal(show("signed_out").action, "sign_in");
  assert.equal(show("signed_in").action, "sign_out");
  assert.equal(show("paused", { code: "plan_required" }).action, "sign_out");
  assert.equal(show("signing_in").action, "");
  assert.equal(show("signed_out", { code: "instance_limit" }).link.href, "https://wxalerts.org/account/");
  const linked = (state, detail) => describe({ account: { state: "signed_in" }, connection: { state, detail } }, true);
  assert.deepEqual([linked("connected").title, linked("connected").tone], ["Connected", "ready"]);
  assert.deepEqual([linked("connecting").title, linked("connecting").tone], ["Connecting", ""]);
  const lost = linked("disconnected", "Lost.");
  assert.deepEqual([lost.title, lost.detail, lost.tone, lost.action], ["Connection lost", "Lost.", "caution", "sign_out"]);
  assert.equal(describe({}, true).action, "");
  assert.equal(describe({ account: { state: "signed_in" } }, false).action, "");
  assert.ok(canOpen("https://auth.wxalerts.org/application/o/authorize/?x=1"));
  for (const url of [null, "javascript:alert(1)", "https://auth.wxalerts.org.evil.example/application/o/authorize/?"]) {
    assert.ok(!canOpen(url));
  }
});
