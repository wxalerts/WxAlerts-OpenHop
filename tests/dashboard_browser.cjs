// Browser integration checks against the offline developer Repeater API.
// No radio, authenticated WxAlerts feed, external pages, or production credentials.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const net = require("node:net");
const path = require("node:path");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");

async function startServer() {
  const socket = net.createServer();
  socket.listen(0, "127.0.0.1");
  await once(socket, "listening");
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const child = spawn("python3", ["tools/ui_dev_server.py", "--port", String(port)], {
    cwd: root, stdio: ["ignore", "pipe", "pipe"]
  });
  let startup = "";
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Developer server did not start: " + startup)), 7000);
      child.once("error", error => { clearTimeout(timer); reject(error); });
      child.once("exit", code => { clearTimeout(timer); reject(new Error("Developer server exited: " + code + " " + startup)); });
      child.stderr.on("data", chunk => { startup += chunk; });
      child.stdout.on("data", chunk => {
        if (String(chunk).includes("http://127.0.0.1:")) { clearTimeout(timer); resolve(); }
      });
    });
  } catch (error) { child.kill(); throw error; }
  return { child, base: "http://127.0.0.1:" + port };
}

async function go(page, base, scenario) {
  await page.goto(base + "/?scenario=" + scenario + "&go=1");
  await page.waitForURL("**/plugins/wxalerts.alerts/");
  await page.locator(scenario === "setup" ? "#setup" : "#page").waitFor({ state: "visible" });
}

async function assertNoOverflow(page, width, theme) {
  await page.setViewportSize({ width, height: 900 });
  await page.emulateMedia({ colorScheme: theme });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    width + "px " + theme + " dashboard has horizontal overflow");
}

test("dashboard scenarios, preview, save, real test confirmation, and setup lifecycle", { timeout: 90000 }, async () => {
  const server = await startServer();
  let browser;
  try {
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1024, height: 900 }, colorScheme: "dark" });
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    await page.goto(server.base + "/plugins/wxalerts.alerts/");
    await page.locator("#signed-out").waitFor({ state: "visible" });
    assert.ok(await page.locator("#page").isHidden());
    const logo = page.getByRole("img", { name: "WxAlerts.org" });
    assert.ok(await logo.isVisible());
    assert.ok(await logo.evaluate(img => img.complete && img.naturalWidth === 500), "brand asset must load");

    await go(page, server.base, "ready");
    assert.equal(await page.locator("#readiness-title").innerText(), "Not relaying live warnings");
    assert.equal(await page.locator("#feed-state").innerText(), "Not configured");
    assert.equal(await page.locator("#companion-state").innerText(), "Connected");
    assert.equal(await page.locator("#type-count").innerText(), "9 of 9 enabled");
    assert.ok(await page.locator("#test-button").isEnabled());
    assert.ok(await page.locator("#history-body").innerText().then(s => s.includes("did not pass the message checks")));
    assert.ok(await page.locator("#history-body").innerText().then(s => s.includes("It does not end in a complete sentence.")));

    const artifacts = path.join(root, "test-results");
    await fs.mkdir(artifacts, { recursive: true });
    for (const theme of ["dark", "light"]) {
      for (const width of [1024, 768, 390, 320]) await assertNoOverflow(page, width, theme);
      await assertNoOverflow(page, 1024, theme);
      await page.screenshot({ path: path.join(artifacts, "dashboard-" + theme + ".png"), fullPage: true });
    }
    await assertNoOverflow(page, 390, "dark");
    await page.screenshot({ path: path.join(artifacts, "dashboard-mobile.png"), fullPage: true });
    await assertNoOverflow(page, 1024, "dark");

    const writes = [];
    page.on("request", request => {
      if (request.method() === "POST" && request.url().includes("/api/plugins/settings")) writes.push(request.postDataJSON().config);
    });
    await page.selectOption("#preview-type", "FF.W");
    const sample = await page.locator("#preview-text").innerText();
    assert.ok(sample.includes("Flash Flood Warning"));
    assert.equal(await page.locator("#preview-bytes").innerText(), Buffer.byteLength(sample, "utf8") + " / 136 bytes");
    assert.equal(writes.length, 0, "preview must never request a transmission");
    await page.uncheck("#type-TO-W");
    assert.equal(await page.locator("#type-count").innerText(), "8 of 9 enabled");
    assert.ok(await page.locator("#test-button").isDisabled(), "unsaved delivery settings block testing");
    await page.fill("#channel", "weather");
    await page.locator("#save").click();
    await page.waitForFunction(() => document.getElementById("save-status").textContent === "Saved.");
    assert.equal(writes[0].channel_name, "#weather");
    assert.ok(writes[0].dev_unknown_key.kept, "unknown settings must survive save");
    assert.ok(!writes[0].event_types.includes("TO.W"));
    await page.waitForFunction(() => !document.getElementById("test-button").disabled, undefined, { timeout: 15000 });
    await page.locator("#test-button").click();
    await page.locator("#confirm").waitFor({ state: "visible" });
    await page.locator("#confirm button[value='cancel']").click();
    assert.equal(writes.length, 1, "cancel must not send");
    await page.locator("#test-button").click();
    await page.locator("#confirm button[value='send']").click();
    await page.waitForFunction(() => document.getElementById("test-result").textContent.includes("Accepted by companion"));
    assert.equal(writes.length, 2);
    assert.ok(writes[1].test_request.id);
    assert.ok(!("mesh_text" in writes[1]), "the preview is never sent to the relay");
    assert.ok((await page.locator("#history-body").innerText()).includes("TEST ONLY:"));

    await go(page, server.base, "blocked");
    assert.equal(await page.locator("#readiness-title").innerText(), "Warning relay is blocked");
    assert.ok(await page.locator("#test-button").isDisabled());
    assert.ok(await page.locator("#config-errors").isVisible());
    await go(page, server.base, "disconnected");
    assert.equal(await page.locator("#readiness-title").innerText(), "Live warning status unavailable");
    assert.ok(await page.locator("#test-button").isDisabled());
    assert.ok((await page.locator("#activity-status").innerText()).includes("Last reported"));
    await go(page, server.base, "fresh");
    assert.equal(await page.locator("#readiness-title").innerText(), "Warning relay is turned off");
    assert.ok(await page.locator("#history-empty").isVisible());

    await go(page, server.base, "setup");
    await page.locator("#setup-button").click();
    await page.locator("#page").waitFor({ state: "visible", timeout: 35000 });
    assert.ok(await page.locator("#test-button").isDisabled());
    await page.locator("#advanced summary").click();
    await page.locator("#remove").click();
    await page.locator("#confirm-remove button[value='remove']").click();
    await page.locator("#setup").waitFor({ state: "visible" });
    await page.locator("#setup-button").click();
    await page.locator("#page").waitFor({ state: "visible", timeout: 35000 });
    assert.deepEqual(errors, []);
  } finally {
    if (browser) await browser.close();
    server.child.kill();
  }
});

test("sign in, return, refusals and sign out", { timeout: 90000 }, async () => {
  const server = await startServer();
  let browser;
  try {
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1024, height: 900 }, colorScheme: "dark" });
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    const requests = [];
    page.on("request", request => {
      if (request.method() !== "POST" || !request.url().includes("/api/plugins/settings")) return;
      const asked = request.postDataJSON().config.account_request;
      if (asked) requests.push(asked);
    });
    // Stands in for wxalerts.org: every sign-in comes straight back with `answer`.
    let answer = "";
    await page.route("https://auth.wxalerts.org/**", route => route.fulfill({
      status: 302, headers: { location: server.base + "/plugins/wxalerts.alerts/#state=s&" + answer }
    }));
    const artifacts = path.join(root, "test-results");
    await fs.mkdir(artifacts, { recursive: true });
    const state = text => page.waitForFunction(
      wanted => document.getElementById("account-state").textContent === wanted, text, { timeout: 20000 });
    const detail = text => page.waitForFunction(
      wanted => document.getElementById("account-detail").textContent.includes(wanted), text, { timeout: 20000 });

    await go(page, server.base, "ready");
    await state("Not connected");
    const box = await page.locator("#sign-in").boundingBox();
    assert.ok(box.y + box.height < 900 && box.height >= 44, "sign in is visible without scrolling");

    answer = "error=access_denied";
    await page.locator("#sign-in").click();
    await detail("was not finished");
    assert.ok(!page.url().includes("state="), "the result is cleared from the address bar");
    assert.equal(requests[0].action, "sign_in");
    assert.equal(requests[0].return_url, server.base + "/plugins/wxalerts.alerts/");
    assert.equal(requests[0].name, "Hilltop");
    assert.equal(requests[1].action, "finish");
    assert.equal(requests[1].code, "");

    answer = "code=plan";
    await page.locator("#sign-in:enabled").click();
    await detail("Personal or Family");
    assert.equal(await page.locator("#account-link").getAttribute("href"), "https://wxalerts.org/pricing/");

    answer = "code=good";
    await page.locator("#sign-in:enabled").click();
    await state("Connected");
    await page.locator("#sign-out:enabled").waitFor();
    assert.ok(await page.locator("#sign-in").isHidden());
    assert.equal(await page.evaluate(() => document.activeElement.id), "sign-out");
    for (const theme of ["dark", "light"]) {
      for (const width of [1024, 768, 390, 320]) await assertNoOverflow(page, width, theme);
    }
    await assertNoOverflow(page, 390, "light");
    await page.screenshot({ path: path.join(artifacts, "account-mobile.png") });
    await assertNoOverflow(page, 1024, "dark");

    // A later settings save must not repeat an old request.
    const before = requests.length;
    await page.fill("#channel", "weather");
    await page.locator("#save").click();
    await page.waitForFunction(() => document.getElementById("save-status").textContent === "Saved.");
    assert.equal(requests.length, before);

    await page.locator("#sign-out").click();
    await page.locator("#confirm-sign-out button[value='cancel']").click();
    assert.equal(requests.length, before);
    await page.locator("#sign-out").click();
    await page.locator("#confirm-sign-out button[value='sign-out']").click();
    await state("Not connected");
    assert.equal(requests.at(-1).action, "sign_out");
    assert.deepEqual(errors, []);
  } finally {
    if (browser) await browser.close();
    server.child.kill();
  }
});
