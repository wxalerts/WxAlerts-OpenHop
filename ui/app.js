(function () {
  "use strict";

  const { TYPES, OUTCOMES, $, setText, setOptional, element, channelName, renderStatus, renderHistory } = window.WxView;
  const PLUGIN_ID = "wxalerts.alerts";
  const POLL_MS = 5000;
  const STALE_SECONDS = 45;
  const REQUEST_TIMEOUT_MS = 10000;
  const TEST_WAIT_MS = 30000;
  const CODES = Object.keys(TYPES);
  const DEFAULTS = {
    companion_host: "127.0.0.1",
    companion_port: 5050,
    transmit_enabled: false,
    channel_index: null,
    event_types: CODES,
    max_sends_per_hour: 12,
    min_seconds_between_sends: 30,
    send_jitter_seconds: 8,
    stale_after_seconds: 300,
    log_level: "INFO",
    test_request: null
  };
  const NUMBERS = ["companion_port", "max_sends_per_hour", "min_seconds_between_sends",
    "send_jitter_seconds", "stale_after_seconds"];
  let saved = null;       // settings object as last loaded or saved
  let snapshot = "";      // form values matching `saved`
  let runtime = null;
  let running = false;
  let saving = false;
  let testing = false;
  let channelKey = "";
  let pollTimer = 0;

  const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

  // Accepts {config}, {data: {config}} or a bare settings object.
  function unwrapSettings(body) {
    const outer = isObject(body) && isObject(body.data) ? body.data : body;
    const config = isObject(outer) && "config" in outer ? outer.config : outer;
    return Object.assign({}, DEFAULTS, isObject(config) ? config : {});
  }

  async function api(path, payload) {
    const token = localStorage.getItem("pymc_jwt_token");
    if (!token) throw Object.assign(new Error("signed out"), { signedOut: true });
    const options = { headers: { Authorization: "Bearer " + token }, cache: "no-store" };
    if (payload) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(payload);
    }
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), REQUEST_TIMEOUT_MS);
    let response;
    let body = null;
    try {
      response = await fetch(path, Object.assign(options, { signal: abort.signal }));
      body = await response.json().catch(() => null);
    } catch {
      throw new Error("The Repeater could not be reached.");
    } finally {
      clearTimeout(timer);
    }
    if (response.status === 401 || response.status === 403) {
      throw Object.assign(new Error("Sign in to the Repeater dashboard."), { signedOut: true });
    }
    if (!response.ok || !body || body.success === false) {
      const reason = body && (body.error || body.message);
      throw new Error(typeof reason === "string" ? reason : "The Repeater answered with error " + response.status + ".");
    }
    // The Repeater's clock, so a wrong browser clock does not look like a stopped service.
    const now = Date.parse(response.headers.get("Date") || "") || Date.now();
    return { body, now: now / 1000 };
  }

  function showSignedOut(signedOut) {
    $("signed-out").hidden = !signedOut;
    $("page").hidden = signedOut;
    if (signedOut && $("confirm").open) $("confirm").close("cancel");
  }

  async function loadSettings() {
    const { body } = await api("/api/plugins/settings?id=" + PLUGIN_ID);
    if (saving || (saved && isDirty())) return;
    saved = unwrapSettings(body);
    fillForm();
  }

  async function saveSettings(config) {
    await api("/api/plugins/settings", { id: PLUGIN_ID, restart: false, config });
    saved = config;
  }

  async function loadRuntime() {
    const { body, now } = await api("/api/plugins/runtime?id=" + PLUGIN_ID);
    const outer = isObject(body.data) ? body.data : body;
    const data = outer.exists !== false && isObject(outer.runtime) && Object.keys(outer.runtime).length ? outer.runtime : null;
    runtime = data;
    running = Boolean(data) && now - data.updated_at <= STALE_SECONDS;
    renderStatus(runtime, running);
    renderChannels();
    renderHistory(runtime);
    updateControls();
  }

  async function refresh() {
    clearTimeout(pollTimer);
    try {
      if (!saved) await loadSettings();
      $("settings").hidden = $("test").hidden = false;
      await loadRuntime();
      showSignedOut(false);
      setOptional("load-error", "");
    } catch (error) {
      if (error.signedOut) {
        showSignedOut(true);
      } else {
        showSignedOut(false);
        running = false;
        setOptional("load-error", error.message);
        updateControls();
      }
    }
    schedule();
  }

  function schedule() {
    clearTimeout(pollTimer);
    if (!document.hidden) pollTimer = setTimeout(refresh, POLL_MS);
  }

  function renderChannels() {
    if (!saved) return;
    const select = $("channel");
    const companion = (runtime && runtime.companion) || {};
    const connected = companion.state === "connected";
    const options = [["", "Not chosen"]];
    for (const channel of (connected && companion.channels) || []) {
      options.push([String(channel.index), channel.index + ": " + channel.name]);
    }
    for (const value of [saved.channel_index === null ? "" : String(saved.channel_index), select.value]) {
      if (value !== "" && !options.some((option) => option[0] === value)) options.push([value, "Channel " + value]);
    }
    const key = JSON.stringify(options);
    if (key === channelKey) return;
    channelKey = key;
    const current = select.value;
    select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
    select.value = current;
  }

  function fillForm() {
    $("transmit").checked = saved.transmit_enabled === true;
    channelKey = "";
    const index = saved.channel_index === null ? "" : String(saved.channel_index);
    $("channel").replaceChildren(new Option(index === "" ? "Not chosen" : "Channel " + index, index));
    renderChannels();
    $("channel").value = index;
    const types = Array.isArray(saved.event_types) ? saved.event_types : DEFAULTS.event_types;
    for (const box of $("types").querySelectorAll("input")) box.checked = types.includes(box.value);
    for (const key of ["companion_host", ...NUMBERS]) $(key).value = saved[key];
    snapshot = JSON.stringify(readForm());
    updateControls();
  }

  function readForm() {
    const values = {
      transmit_enabled: $("transmit").checked,
      channel: $("channel").value,
      types: Array.from($("types").querySelectorAll("input:checked"), (box) => box.value)
    };
    for (const key of ["companion_host", ...NUMBERS]) values[key] = $(key).value.trim();
    return values;
  }

  const isDirty = () => Boolean(saved) && JSON.stringify(readForm()) !== snapshot;

  // The whole settings object, keeping keys and warning codes this page does not know.
  function buildConfig(values) {
    const others = (Array.isArray(saved.event_types) ? saved.event_types : []).filter((code) => !CODES.includes(code));
    const config = Object.assign({}, saved, {
      transmit_enabled: values.transmit_enabled,
      channel_index: values.channel === "" ? null : Number(values.channel),
      event_types: values.types.concat(others),
      companion_host: values.companion_host
    });
    for (const key of NUMBERS) config[key] = Number(values[key]);
    return config;
  }

  function fieldError(key) {
    const input = $(key);
    const text = input.value.trim();
    const label = input.labels[0].textContent.replace(" (seconds)", "");
    if (key === "companion_host") return text ? "" : "Enter the companion host.";
    const value = Number(text);
    const valid = text !== "" && Number.isInteger(value) && value >= Number(input.min) && value <= Number(input.max);
    return valid ? "" : label + ": enter a whole number from " + input.min + " to " + input.max + ".";
  }

  function markField(key, message) {
    const input = $(key);
    setOptional(key + "-error", message);
    if (message) {
      input.setAttribute("aria-invalid", "true");
      input.setAttribute("aria-describedby", key + "-error");
    } else {
      input.removeAttribute("aria-invalid");
      input.removeAttribute("aria-describedby");
    }
  }

  function validate() {
    let first = null;
    for (const key of ["companion_host", ...NUMBERS]) {
      const message = fieldError(key);
      markField(key, message);
      if (message && !first) first = $(key);
    }
    if (first) {
      $("advanced").open = true;
      first.focus();
      setText("save-error", "Not saved. " + $(first.id + "-error").textContent);
    }
    return !first;
  }

  async function onSave(event) {
    event.preventDefault();
    if (saving || testing || !isDirty()) return;
    setText("save-status", "");
    setText("save-error", "");
    if (!validate()) return;
    const values = readForm();
    saving = true;
    updateControls();
    try {
      await saveSettings(buildConfig(values));
      snapshot = JSON.stringify(values);
      setText("save-status", "Saved.");
    } catch (error) {
      setText("save-error", "Not saved. " + error.message);
      if (error.signedOut) showSignedOut(true);
    }
    saving = false;
    updateControls();
  }

  function testBlocker() {
    const companion = (runtime && runtime.companion) || {};
    const tx = (runtime && runtime.transmit) || {};
    if (!running) return "The service is not running.";
    if (companion.state !== "connected") return "The companion is not connected.";
    if (saved.transmit_enabled !== true) return "Turn on transmission and save.";
    if (saved.channel_index === null) return "Choose a channel and save.";
    return tx.blocked_reason || "";
  }

  function updateControls() {
    if (!saved) return;
    $("save").disabled = saving || testing || !isDirty();
    const blocker = testBlocker();
    $("test-button").disabled = testing || saving || Boolean(blocker);
    setOptional("test-reason", testing ? "" : blocker);
  }

  function newId() {
    // randomUUID needs HTTPS; many repeaters are reached over plain HTTP.
    if (crypto.randomUUID) return crypto.randomUUID();
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  function askToSend() {
    setText("confirm-text", "Send one test message to " + channelName(runtime, saved.channel_index) +
      "? Everyone on that channel will see it.");
    $("confirm").returnValue = "cancel";
    $("confirm").showModal();
  }

  async function sendTest() {
    if ($("confirm").returnValue !== "send" || testBlocker()) return;
    const id = newId();
    testing = true;
    updateControls();
    setText("test-result", "Sending test message.");
    try {
      await saveSettings(Object.assign({}, saved, { test_request: { id } }));
      setText("test-result", await awaitResult(id));
    } catch (error) {
      setText("test-result", "Test message not sent. " + error.message);
      if (error.signedOut) showSignedOut(true);
    }
    testing = false;
    updateControls();
  }

  async function awaitResult(id) {
    const deadline = Date.now() + TEST_WAIT_MS;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      // A failed read is retried until the deadline.
      await loadRuntime().catch(() => {});
      const entry = ((runtime && runtime.history) || []).find((item) => item.request_id === id);
      if (entry) return "Test message: " + (OUTCOMES[entry.outcome] || "Unknown outcome") + ".";
    }
    return "No result after 30 seconds. Check Recent activity.";
  }

  function start() {
    for (const code of CODES) {
      const label = element("label", undefined, "check");
      const box = element("input");
      box.type = "checkbox";
      box.id = "type-" + code.replace(".", "-");
      box.value = code;
      label.htmlFor = box.id;
      label.append(box, element("span", TYPES[code]));
      $("types").append(label);
    }
    const form = $("settings-form");
    form.addEventListener("submit", onSave);
    form.addEventListener("input", (event) => {
      if (event.target.getAttribute("aria-invalid")) markField(event.target.id, fieldError(event.target.id));
      setText("save-status", "");
      setText("save-error", "");
      updateControls();
    });
    $("test-button").addEventListener("click", askToSend);
    $("confirm").addEventListener("close", sendTest);
    window.addEventListener("beforeunload", (event) => {
      if (!isDirty()) return;
      event.preventDefault();
      event.returnValue = "";
    });
    document.addEventListener("visibilitychange", async () => {
      clearTimeout(pollTimer);
      if (document.hidden) return;
      // Pick up changes made elsewhere, unless there are edits here.
      if (saved && !isDirty() && !testing) await loadSettings().catch(() => {});
      refresh();
    });
    refresh();
  }

  start();
}());
