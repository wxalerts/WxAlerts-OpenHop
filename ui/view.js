// Constants and read-only rendering: status and recent activity.
(function () {
  "use strict";

  const TYPES = {
    "TO.W": "Tornado Warning",
    "SV.W": "Severe Thunderstorm Warning",
    "FF.W": "Flash Flood Warning",
    "EW.W": "Extreme Wind Warning",
    "HU.W": "Hurricane Warning",
    "BZ.W": "Blizzard Warning",
    "IS.W": "Ice Storm Warning",
    "SQ.W": "Snow Squall Warning",
    "TS.W": "Tsunami Warning"
  };
  const OUTCOMES = {
    sent: "Accepted by companion",
    dry_run: "Not sent: transmission is off",
    heard_on_mesh: "Not sent: another repeater already sent it",
    stale: "Not sent: too old",
    too_long: "Not sent: does not fit in one message",
    rejected: "Not sent: did not pass the message checks",
    transmit_off: "Not sent: transmission disabled or blocked",
    failed: "Failed"
  };
  const FEED = { not_configured: "Not configured", connecting: "Connecting", connected: "Connected", disconnected: "Disconnected" };
  const PREVIEW_BUDGET = 136;
  // Illustrations only. Compare against the editorial contract in the dashboard tests.
  const EXAMPLES = Object.freeze({
    "TO.W": "NWS Tornado Warning: parts of Sedgwick County, KS until 6:45 PM CDT. Shelter now in a sturdy building's lowest-floor interior room.",
    "SV.W": "NWS Severe Thunderstorm Warning until 7:15 PM CDT for parts of Harvey County, KS. Get inside and stay away from windows.",
    "FF.W": "NWS Flash Flood Warning until 9:30 PM CDT for parts of Reno County, KS. Move to higher ground. Never drive through floodwater.",
    "SQ.W": "NWS Snow Squall Warning until 4 PM CST for parts of Ellis County, KS. Sudden whiteouts and icy roads. Delay travel.",
    "BZ.W": "NWS Blizzard Warning for parts of Sherman, Wallace and Thomas counties, KS until 8 PM CST. Whiteout conditions likely. Avoid travel.",
    "IS.W": "NWS Ice Storm Warning until 6 AM CST for parts of Saline County, KS. Dangerous ice on roads and power lines. Avoid travel.",
    "EW.W": "NWS Extreme Wind Warning until 2 AM EDT for parts of Monroe County, FL. Shelter now in an interior room away from windows.",
    "HU.W": "NWS Hurricane Warning for parts of coastal Florida until 8 PM EDT Tue. Follow local officials' instructions and evacuation orders.",
    "TS.W": "NWS Tsunami Warning for coastal Example County until 8 PM PDT. If in a tsunami hazard zone, move inland or to higher ground now."
  });

  const $ = (id) => document.getElementById(id);
  let historyKey = "";

  function setText(id, text) {
    const node = $(id);
    if (node.textContent !== text) node.textContent = text;
  }

  // Shows the element only when it has something to say.
  function setOptional(id, text) {
    setText(id, text || "");
    $(id).hidden = !text;
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  const HASHTAG = /^#[a-z0-9-]{1,30}$/;
  const isChannel = (name) => name === "Public" || HASHTAG.test(name);
  let channelsKey = "";

  // "weather" and "#Weather" become "#weather"; "public" becomes "Public".
  function normalizeChannel(text) {
    const name = text.trim();
    if (!name) return "";
    if (name.toLowerCase() === "public") return "Public";
    return "#" + name.replace(/^#/, "").toLowerCase();
  }

  function channelError(name) {
    return !name || isChannel(name) ? ""
      : "Destination channel: enter Public, or # and up to 30 letters, numbers or hyphens.";
  }

  function renderChannelNames(runtime) {
    const list = (runtime && runtime.companion && runtime.companion.channels) || [];
    const names = [...new Set(["Public", ...list.map((channel) => channel.name).filter(isChannel)])];
    if (names.join() === channelsKey) return;
    channelsKey = names.join();
    $("channel-names").replaceChildren(...names.map((name) => new Option(name)));
  }

  // Only the service's current report describes live operational state. Do not
  // infer readiness from the editor's saved or unsaved settings.
  function feedSource(feed) {
    return feed.source || (feed.detail === "Developer file feed." ? "developer" : "unknown");
  }

  // A verified channel and connected companion are required even for tests.
  // Tests are not weather warnings and do not need a connected weather feed.
  function transportBlocker(runtime, running) {
    if (!runtime || !running) return "The service has no current status report.";
    const companion = runtime.companion || {};
    const tx = runtime.transmit || {};
    const errors = runtime.config_errors || [];
    if (errors.length) return "Correct the settings errors first.";
    if (tx.enabled !== true) return "Transmission is off.";
    if (tx.blocked_reason) return tx.blocked_reason;
    if (companion.state !== "connected") return "The companion is not connected.";
    if (!tx.channel_name) return "Choose a channel.";
    if (!Number.isInteger(tx.channel_index) || tx.channel_index < 0) return "The channel is being set up.";
    if (!Number.isFinite(tx.text_budget_bytes) || tx.text_budget_bytes < PREVIEW_BUDGET) {
      return "The companion does not have the required message byte budget.";
    }
    return "";
  }

  function readiness(runtime, running, saved) {
    if (!runtime || !running) return {
      title: "Live warning status unavailable",
      detail: runtime ? "The service has no current report. The status and activity below are last reported."
        : "The WxAlerts service has not reported its status yet.",
      label: "Status unavailable", tone: "caution"
    };
    const tx = runtime.transmit || {};
    const feed = runtime.feed || {};
    const source = feedSource(feed);
    const errors = runtime.config_errors || [];
    // The API can accept a settings save before the service reloads it. Do
    // not show a green readiness state for the old configuration in that gap.
    if (saved && !errors.length && (
      tx.enabled !== (saved.transmit_enabled === true) ||
      (tx.channel_name || null) !== (saved.channel_name || null) ||
      (Array.isArray(saved.event_types) && Number.isInteger(tx.warning_types_enabled) &&
        tx.warning_types_enabled !== new Set(saved.event_types).size)
    )) return {
      title: "Waiting for settings to take effect",
      detail: "Settings were saved. Waiting for the service to report that it has applied them.",
      label: "Applying settings", tone: "caution"
    };
    if (tx.enabled === false) return {
      title: "Warning relay is turned off",
      detail: "Enable warning relay and save to allow warnings to be transmitted.",
      label: "Relay off", tone: "neutral"
    };
    const blocker = transportBlocker(runtime, running);
    if (blocker) return {
      title: "Warning relay is blocked",
      detail: blocker,
      label: "Not ready", tone: "caution"
    };
    if (source === "developer") return {
      title: "Not relaying live warnings",
      detail: "The repeater is connected to a developer file feed, not an official live warning feed.",
      label: "Test feed only", tone: "caution"
    };
    if (feed.state === "not_configured") return {
      title: "Not relaying live warnings",
      detail: feed.detail || "The WxAlerts weather feed is not available.",
      label: "No live feed", tone: "caution"
    };
    if (feed.state !== "connected") return {
      title: "Not relaying live warnings",
      detail: feed.state === "connecting" ? "Waiting for the weather feed to connect."
        : "There is no current connection to the weather feed.",
      label: "Feed unavailable", tone: "caution"
    };
    if (source !== "live") return {
      title: "Live warning source not verified",
      detail: "A feed is connected, but the service has not identified it as an official live warning feed.",
      label: "Source unverified", tone: "caution"
    };
    if (!Number.isInteger(tx.warning_types_enabled) || tx.warning_types_enabled < 1) return {
      title: tx.warning_types_enabled === 0 ? "No warning types selected" : "Warning selection not verified",
      detail: "Select the warnings to relay and wait for the service to apply the settings.",
      label: "Not ready", tone: "caution"
    };
    return {
      title: "Ready to relay warnings",
      detail: "The weather feed, repeater companion, and mesh channel are ready. Reception on individual radios is not guaranteed.",
      label: "Operational", tone: "ready"
    };
  }

  function renderStatus(runtime, running, saved) {
    const summary = readiness(runtime, running, saved);
    $("readiness").dataset.tone = summary.tone;
    setText("readiness-title", summary.title);
    setText("readiness-detail", summary.detail);
    setText("readiness-label", summary.label);
    $("readiness-icon").setAttribute("href", summary.tone === "ready" ? "#i-check" : summary.tone === "neutral" ? "#i-info" : "#i-alert");

    const companion = (runtime && runtime.companion) || {};
    const feed = (runtime && runtime.feed) || {};
    const tx = (runtime && runtime.transmit) || {};
    const fresh = Boolean(runtime && running);
    const source = feedSource(feed);

    const feedText = source === "developer" ? "Developer feed" : FEED[feed.state] || "Unknown";
    setText("feed-state", fresh ? feedText : runtime ? "Last: " + feedText : "Unknown");
    $("feed-state").className = "state " + (fresh && feed.state === "connected" && source === "live" ? "ready" : fresh ? "caution" : "");
    setOptional("feed-detail", feed.detail);

    const companionText = companion.state === "connected" ? "Connected"
      : companion.state === "connecting" ? "Connecting"
      : companion.state === "disconnected" ? "Disconnected" : "Unknown";
    setText("companion-state", fresh ? companionText : runtime ? "Last: " + companionText : "Unknown");
    $("companion-state").className = "state " + (fresh && companion.state === "connected" ? "ready" : fresh ? "caution" : "");
    setOptional("companion-detail", companion.node_name || "");
    setOptional("companion-error", companion.state === "connected" ? "" : companion.last_error);

    setText("tx-state", tx.channel_name || "Not configured");
    $("tx-state").className = "state " + (fresh && !transportBlocker(runtime, running) ? "accent" : "");
    let txDetail = "No current status";
    if (!fresh && runtime) txDetail = "Last reported destination · status unavailable";
    else if (fresh && tx.enabled === false) txDetail = "Relay turned off";
    else if (fresh && tx.enabled === true) {
      const reason = transportBlocker(runtime, running);
      txDetail = reason ? "Relay enabled · blocked: " + reason
        : source === "live" && feed.state === "connected" ? "Relay enabled · channel ready"
        : source === "developer" ? "Relay enabled · test feed only" : "Relay enabled · waiting for live feed";
    }
    setOptional("tx-detail", txDetail);
    setOptional("tx-budget", Number.isFinite(tx.text_budget_bytes) && tx.text_budget_bytes < PREVIEW_BUDGET
      ? "Companion name leaves " + tx.text_budget_bytes + " bytes; warnings need 136. Shorten the name." : "");

    const errors = (runtime && runtime.config_errors) || [];
    const list = $("config-error-list");
    const items = errors.map((error) => typeof error === "string" ? error : JSON.stringify(error));
    if (list.textContent !== items.join("")) list.replaceChildren(...items.map((text) => element("li", text)));
    $("config-errors").hidden = !items.length;

    setText("activity-status", fresh ? "Warnings and test transmissions"
      : runtime ? "Last reported activity · status unavailable" : "No current service report");
    setText("history-empty-title", fresh ? "No warnings received yet" : "No current activity available");
    setText("history-empty-detail", !fresh ? "Waiting for a current service report."
      : source === "live" && feed.state === "connected" ? "New warnings and test results will appear here."
      : "Warnings will appear here once the live weather feed is connected.");
  }

  function renderPreview() {
    const text = EXAMPLES[$("preview-type").value] || "";
    const bytes = new TextEncoder().encode(text).length;
    setText("preview-text", text);
    setText("preview-bytes", bytes + " / " + PREVIEW_BUDGET + " bytes");
    $("preview-meter").value = bytes;
  }

  function initPreview() {
    const select = $("preview-type");
    select.replaceChildren(...Object.entries(TYPES).map(([code, name]) => new Option(name, code)));
    select.addEventListener("change", renderPreview);
    renderPreview();
  }

  const DETAILED = new Set(["failed", "too_long", "rejected", "transmit_off"]);

  function historyRow(entry) {
    const row = element("tr");
    row.setAttribute("role", "row");
    const time = element("th", new Date(entry.at * 1000).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" }));
    time.scope = "row";
    time.setAttribute("role", "rowheader");
    let type = TYPES[entry.event_type] || entry.event_type || "";
    if (entry.kind === "test") type = "Test";
    else if (entry.kind === "nws_test") type = "NWS weekly test";
    else if (entry.kind === "upgrade") type += " (upgrade)";
    const outcome = element("td", undefined, "outcome-" + entry.outcome);
    const cue = element("span", entry.outcome === "sent" ? "\u2713" : entry.outcome === "failed" ? "\u2715" : "\u25CB", "cue");
    cue.setAttribute("aria-hidden", "true");
    outcome.append(cue, OUTCOMES[entry.outcome] || "Unknown outcome");
    if (entry.detail && DETAILED.has(entry.outcome)) {
      const detail = element("span", entry.detail, "detail outcome-detail");
      outcome.append(detail);
    }
    const cells = [element("td", type), element("td", entry.text, "message"), outcome];
    for (const cell of cells) cell.setAttribute("role", "cell");
    row.append(time, ...cells);
    return row;
  }

  function renderHistory(runtime) {
    const history = (runtime && runtime.history) || [];
    const key = JSON.stringify(history);
    if (key === historyKey) return;
    historyKey = key;
    $("history-body").replaceChildren(...history.map(historyRow));
    $("history").hidden = !history.length;
    $("history-empty").hidden = history.length > 0;
  }

  window.WxView = { TYPES, OUTCOMES, $, setText, setOptional, element,
    normalizeChannel, channelError, renderChannelNames, renderStatus, renderHistory,
    readiness, transportBlocker, initPreview, EXAMPLES, PREVIEW_BUDGET };
}());
