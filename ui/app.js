(function () {
  "use strict";

  const { TYPES, OUTCOMES, $, setText, setOptional, element,
    normalizeChannel, channelError, renderChannelNames, renderStatus, renderHistory,
    transportBlocker, initPreview } = window.WxView;
  const { api, isObject, unwrap, findCompanion, setUp, removeCompanion } = window.WxSetup;
  const PLUGIN_ID = "wxalerts.alerts";
  const POLL_MS = 5000;
  const STALE_SECONDS = 45;
  const WAIT_MS = 30000;
  const CODES = Object.keys(TYPES);
  const DEFAULTS = {
    companion_host: "127.0.0.1",
    companion_port: 5050,
    transmit_enabled: false,
    relay_nws_tests: false,
    channel_name: null,
    path_hash_mode: null,
    event_types: CODES,
    min_seconds_between_sends: 30,
    send_jitter_seconds: 8,
    stale_after_seconds: 300,
    log_level: "INFO",
    test_request: null,
    account_request: null
  };
  const NUMBERS = ["min_seconds_between_sends", "send_jitter_seconds", "stale_after_seconds"];
  const FIELDS = ["channel", ...NUMBERS];
  let saved = null;       // settings object as last loaded or saved
  let storedPort = null;  // companion_port as stored, null if never saved
  let snapshot = "";      // form values matching `saved`
  let view = null;        // "setup" or "page" once the companion has been checked
  let runtime = null;
  let running = false;
  let busy = false;       // setting up or removing
  let saving = false;
  let testing = false;
  let confirmedChannel = null;
  let pollTimer = 0;
  let account = null;     // the account panel
  let returned = window.WxAccount.readReturn(location.hash, location.search);
  if (returned) history.replaceState(null, "", location.pathname);

  // Accepts {config}, {data: {config}} or a bare settings object.
  function storedSettings(body) {
    const outer = unwrap(body);
    const config = isObject(outer) && "config" in outer ? outer.config : outer;
    return isObject(config) ? config : {};
  }

  function show(signedOut) {
    $("signed-out").hidden = !signedOut;
    $("setup").hidden = signedOut || view !== "setup";
    $("page").hidden = signedOut || view !== "page";
    $("settings").hidden = $("test").hidden = !saved;
    if (!signedOut) return;
    for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close("cancel");
  }

  async function loadSettings(force) {
    const { body } = await api("/api/plugins/settings?id=" + PLUGIN_ID);
    if (!force && (busy || saving || (saved && isDirty()))) return;
    const stored = storedSettings(body);
    storedPort = "companion_port" in stored ? stored.companion_port : null;
    saved = Object.assign({}, DEFAULTS, stored);
    delete saved.channel_index; // replaced by channel_name
    saved.account_request = null; // each request is written once
    fillForm();
  }

  async function saveSettings(config) {
    await api("/api/plugins/settings", { method: "POST", payload: { id: PLUGIN_ID, restart: false, config } });
    saved = Object.assign({}, config, { account_request: null });
    storedPort = config.companion_port;
  }

  async function loadRuntime() {
    const { body, now } = await api("/api/plugins/runtime?id=" + PLUGIN_ID);
    const outer = isObject(body.data) ? body.data : body;
    const data = outer.exists !== false && isObject(outer.runtime) && Object.keys(outer.runtime).length ? outer.runtime : null;
    runtime = data;
    const age = data ? now - data.updated_at : Infinity;
    running = Boolean(data) && Number.isFinite(age) && age >= -5 && age <= STALE_SECONDS;
    renderChannelNames(runtime);
    renderHistory(runtime);
    updateControls();
  }

  // The companion is where the Repeater says it is, whatever the settings held.
  async function adoptPort(own) {
    const port = own && own.settings ? Number(own.settings.tcp_port) : NaN;
    if (!saved || !Number.isInteger(port) || saved.companion_port === port) return;
    await saveSettings(Object.assign({}, saved, { companion_host: "127.0.0.1", companion_port: port }));
  }

  async function checkCompanion() {
    try {
      const { own } = await findCompanion();
      view = own ? "page" : "setup";
      await adoptPort(own);
      setOptional("setup-notice", own && own.registered === false
        ? "Restart the Repeater to start the WxAlerts companion." : "");
    } catch (error) {
      if (error.signedOut) throw error;
      if (view !== null) return;
      view = "page";
      setOptional("setup-notice", "The WxAlerts companion could not be checked.");
    }
  }

  async function refresh() {
    clearTimeout(pollTimer);
    if (!busy) {
      try {
        if (!saved) await loadSettings();
        if (view !== "page") await checkCompanion();
        if (view === "page") await loadRuntime();
        show(false);
        setOptional("load-error", "");
        if (returned && view === "page" && saved) {
          const result = returned;
          returned = null;
          await account.finish(result);
        }
      } catch (error) {
        if (!error.signedOut) {
          running = false;
          setOptional("load-error", error.message);
          updateControls();
        }
        show(Boolean(error.signedOut));
      }
    }
    schedule();
  }

  function schedule() {
    clearTimeout(pollTimer);
    if (!document.hidden) pollTimer = setTimeout(refresh, POLL_MS);
  }

  function fillForm() {
    $("transmit").checked = saved.transmit_enabled === true;
    $("relay_nws_tests").checked = saved.relay_nws_tests === true;
    $("channel").value = typeof saved.channel_name === "string" ? saved.channel_name : "";
    const types = Array.isArray(saved.event_types) ? saved.event_types : DEFAULTS.event_types;
    for (const box of $("types").querySelectorAll("input")) box.checked = types.includes(box.value);
    for (const key of NUMBERS) $(key).value = saved[key];
    for (const key of FIELDS) markField(key, "");
    snapshot = JSON.stringify(readForm());
    updateControls();
  }

  function readForm() {
    const values = {
      transmit_enabled: $("transmit").checked,
      relay_nws_tests: $("relay_nws_tests").checked,
      channel: $("channel").value,
      types: Array.from($("types").querySelectorAll("input:checked"), (box) => box.value)
    };
    for (const key of NUMBERS) values[key] = $(key).value.trim();
    return values;
  }

  const isDirty = () => Boolean(saved) && JSON.stringify(readForm()) !== snapshot;

  // The whole settings object, keeping keys and warning codes this page does not know.
  function buildConfig(values) {
    const others = (Array.isArray(saved.event_types) ? saved.event_types : []).filter((code) => !CODES.includes(code));
    const config = Object.assign({}, saved, {
      transmit_enabled: values.transmit_enabled,
      relay_nws_tests: values.relay_nws_tests,
      channel_name: values.channel || null,
      event_types: values.types.concat(others)
    });
    for (const key of NUMBERS) config[key] = Number(values[key]);
    return config;
  }

  function fieldError(key) {
    const input = $(key);
    const text = input.value.trim();
    if (key === "channel") return channelError(normalizeChannel(text));
    const label = input.labels[0].textContent.replace(" (seconds)", "");
    const value = Number(text);
    const valid = text !== "" && Number.isInteger(value) && value >= Number(input.min) && value <= Number(input.max);
    return valid ? "" : label + ": enter a whole number from " + input.min + " to " + input.max + ".";
  }

  function markField(key, message) {
    const input = $(key);
    setOptional(key + "-error", message);
    const hint = key === "channel" ? "channel-hint" : "";
    if (message) {
      input.setAttribute("aria-invalid", "true");
      input.setAttribute("aria-describedby", [hint, key + "-error"].filter(Boolean).join(" "));
    } else {
      input.removeAttribute("aria-invalid");
      if (hint) input.setAttribute("aria-describedby", hint);
      else input.removeAttribute("aria-describedby");
    }
  }

  function validate() {
    let first = null;
    for (const key of FIELDS) {
      const message = fieldError(key);
      markField(key, message);
      if (message && !first) first = $(key);
    }
    if (first) {
      if (NUMBERS.includes(first.id)) $("advanced").open = true;
      first.focus();
      setText("save-error", "Not saved. " + $(first.id + "-error").textContent);
    }
    return !first;
  }

  async function onSave(event) {
    event.preventDefault();
    if (busy || saving || testing || !isDirty()) return;
    $("channel").value = normalizeChannel($("channel").value);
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
      if (error.signedOut) show(true);
    }
    saving = false;
    updateControls();
  }

  function testBlocker() {
    if (!saved) return "Waiting for settings.";
    if (isDirty()) return "Save your settings before sending a test.";
    if (saved.transmit_enabled !== true) return "Turn on transmission and save.";
    if (!saved.channel_name) return "Choose a channel and save.";
    const blocker = transportBlocker(runtime, running);
    if (blocker) return blocker;
    if (runtime.transmit.channel_name !== saved.channel_name) return "Waiting for the service to apply the selected channel.";
    return "";
  }

  function updateControls() {
    if (!saved) return;
    renderStatus(runtime, running, saved);
    account.render(runtime, running);
    const dirty = isDirty();
    const values = readForm();
    setText("transmit-label", values.transmit_enabled ? "On" : "Off");
    setText("type-count", values.types.length + " of " + CODES.length + " enabled");
    if (saving) setText("save-status", "Saving settings.");
    else if (dirty) setText("save-status", "Unsaved changes");
    else if ($("save-status").textContent !== "Saved.") setText("save-status", "All settings saved");
    $("save").disabled = busy || saving || testing || !dirty;
    $("remove").disabled = busy || saving || testing;
    setText("test-description", saved.channel_name
      ? "Send a clearly labeled test to " + saved.channel_name + " to check mesh transmission."
      : "Choose a mesh channel to send a clearly labeled test message.");
    const blocker = testBlocker();
    $("test-button").disabled = busy || testing || saving || Boolean(blocker);
    setOptional("test-reason", testing ? "" : blocker);
  }

  function newId() {
    // randomUUID needs HTTPS; many repeaters are reached over plain HTTP.
    if (crypto.randomUUID) return crypto.randomUUID();
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  function askToSend() {
    if (busy || saving || testing || testBlocker()) return;
    confirmedChannel = saved.channel_name;
    setText("confirm-text", "Send one test message to " + confirmedChannel +
      "? Everyone on that channel will see it.");
    $("confirm").returnValue = "cancel";
    $("confirm").showModal();
  }

  async function sendTest() {
    const channel = confirmedChannel;
    confirmedChannel = null;
    if ($("confirm").returnValue !== "send") return;
    if (busy || saving || testing || testBlocker() || !saved || saved.channel_name !== channel) {
      setText("test-result", "Test message not sent. Check the current channel and status, then try again.");
      return;
    }
    const id = newId();
    testing = true;
    updateControls();
    setText("test-result", "Sending test message.");
    try {
      await saveSettings(Object.assign({}, saved, { test_request: { id } }));
      setText("test-result", await awaitResult(id));
    } catch (error) {
      setText("test-result", "Test message not sent. " + error.message);
      if (error.signedOut) show(true);
    }
    testing = false;
    updateControls();
  }

  // Reads the status every second until `check` answers or time runs out.
  async function waitFor(check) {
    const deadline = Date.now() + WAIT_MS;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      // A failed read is retried until the deadline.
      await loadRuntime().catch(() => {
        running = false;
        updateControls();
      });
      const result = check();
      if (result) return result;
    }
    return null;
  }

  async function awaitResult(id) {
    const entry = await waitFor(() => ((runtime && runtime.history) || []).find((item) => item.request_id === id));
    return entry ? "Test message: " + (OUTCOMES[entry.outcome] || "Unknown outcome") + "."
      : "No result after 30 seconds. Check Recent activity.";
  }

  async function onSetUp() {
    busy = true;
    $("setup-button").disabled = true;
    setText("setup-error", "");
    setText("setup-status", "Setting up.");
    try {
      await loadSettings(true);
      const port = await setUp({ settings: saved, storedPort, save: saveSettings });
      setText("setup-status", "Connecting to the companion.");
      await waitFor(() => running && runtime.companion.state === "connected" && runtime.companion.port === port);
      fillForm();
      view = "page";
      await checkCompanion();
      busy = false;
      setText("setup-status", "");
      show(false);
      updateControls();
      $("transmit").focus();
    } catch (error) {
      busy = false;
      setText("setup-status", "");
      setText("setup-error", "Setup failed. " + error.message);
      if (error.signedOut) show(true);
    }
    $("setup-button").disabled = false;
    if (view === "setup") $("setup-button").focus();
  }

  async function onRemove() {
    if ($("confirm-remove").returnValue !== "remove") return;
    busy = true;
    updateControls();
    setText("remove-error", "");
    let off = false;
    try {
      await saveSettings(Object.assign({}, saved, { transmit_enabled: false, account_request: { id: newId(), action: "sign_out" } }));
      off = true;
      fillForm();
      await removeCompanion();
      view = "setup";
      $("advanced").open = false;
      for (const id of ["save-status", "save-error", "test-result", "setup-error"]) setText(id, "");
      show(false);
      setText("setup-status", "Removed.");
      $("setup-button").focus();
    } catch (error) {
      setText("remove-error", "Not removed. " + (off ? "Transmission is off." : error.message));
      if (error.signedOut) show(true);
    }
    busy = false;
    updateControls();
  }

  async function nodeName() {
    try {
      const { body } = await api("/api/stats");
      const stats = isObject(body.config) ? body : unwrap(body);
      return String(stats.config.node_name || "").slice(0, 100);
    } catch {
      return "";
    }
  }

  function startAccount() {
    account = window.WxAccount.init({
      newId,
      waitFor,
      name: nodeName,
      request: (fields) => saveSettings(Object.assign({}, saved, { account_request: fields })),
      account: () => (running && runtime && runtime.account) || {},
      isBlocked: () => !saved || busy || saving || testing,
      setBusy: (on) => { busy = on; },
      changed: updateControls,
      failed: (error) => { if (error.signedOut) show(true); }
    });
  }

  function start() {
    initPreview();
    startAccount();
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
    $("channel").addEventListener("blur", () => {
      $("channel").value = normalizeChannel($("channel").value);
      markField("channel", fieldError("channel"));
      updateControls();
    });
    $("setup-button").addEventListener("click", onSetUp);
    $("remove").addEventListener("click", () => {
      $("confirm-remove").returnValue = "cancel";
      $("confirm-remove").showModal();
    });
    $("confirm-remove").addEventListener("close", onRemove);
    $("test-button").addEventListener("click", askToSend);
    $("confirm").addEventListener("close", sendTest);
    window.addEventListener("beforeunload", (event) => {
      if (!isDirty()) return;
      event.preventDefault();
      event.returnValue = "";
    });
    // Back from wxalerts.org without signing in: the browser may restore this page as it was.
    window.addEventListener("pageshow", (event) => { if (event.persisted) refresh(); });
    document.addEventListener("visibilitychange", async () => {
      clearTimeout(pollTimer);
      if (document.hidden) return;
      // Pick up changes made elsewhere, unless there are edits here.
      if (saved && !busy && !isDirty() && !testing) {
        await loadSettings().catch(() => {});
        await checkCompanion().catch(() => {});
      }
      refresh();
    });
    refresh();
  }

  start();
}());
