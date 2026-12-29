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
    sent: "Sent",
    dry_run: "Not sent: transmission is off",
    heard_on_mesh: "Not sent: another repeater already sent it",
    rate_limited: "Not sent: hourly limit reached",
    stale: "Not sent: too old",
    too_long: "Not sent: does not fit in one message",
    rejected: "Not sent: did not pass the message checks",
    transmit_off: "Not sent: transmission was turned off",
    failed: "Failed"
  };
  const FEED = { not_configured: "Not set up", connecting: "Connecting", connected: "Connected", disconnected: "Disconnected" };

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
      : "Channel: enter Public, or # and up to 30 letters, numbers or hyphens.";
  }

  function renderChannelNames(runtime) {
    const list = (runtime && runtime.companion && runtime.companion.channels) || [];
    const names = [...new Set(["Public", ...list.map((channel) => channel.name).filter(isChannel)])];
    if (names.join() === channelsKey) return;
    channelsKey = names.join();
    $("channel-names").replaceChildren(...names.map((name) => new Option(name)));
  }

  function renderStatus(runtime, running) {
    let notice = "";
    if (!runtime) notice = "The WxAlerts service has not started.";
    else if (!running) notice = "The WxAlerts service is not running. Status is from its last report.";
    setOptional("service-notice", notice);

    const companion = (runtime && runtime.companion) || {};
    const feed = (runtime && runtime.feed) || {};
    const tx = (runtime && runtime.transmit) || {};
    let companionText = "Unknown";
    if (companion.state === "connected") companionText = "Connected as " + (companion.node_name || "unnamed node");
    else if (companion.state === "connecting") companionText = "Connecting";
    else if (companion.state === "disconnected") companionText = "Disconnected";
    setText("companion-state", companionText);
    setOptional("companion-error", companion.state === "connected" ? "" : companion.last_error);
    setText("feed-state", FEED[feed.state] || "Unknown");
    setOptional("feed-detail", feed.detail);

    let txText = "Unknown";
    if (runtime && runtime.transmit) {
      if (!tx.enabled) txText = "Off";
      else if (tx.blocked_reason) txText = "Blocked: " + tx.blocked_reason;
      else txText = tx.channel_name ? "On to " + tx.channel_name : "On";
    }
    setText("tx-state", txText);
    setOptional("tx-sends", Number.isInteger(tx.sends_last_hour)
      ? tx.sends_last_hour + " of " + tx.max_sends_per_hour + " sends used this hour" : "");
    setOptional("tx-budget", tx.text_budget_bytes < 136
      ? "Companion name leaves " + tx.text_budget_bytes + " bytes; warnings need 136. Shorten the name." : "");

    const errors = (runtime && runtime.config_errors) || [];
    const list = $("config-error-list");
    const items = errors.map((error) => typeof error === "string" ? error : JSON.stringify(error));
    if (list.textContent !== items.join("")) list.replaceChildren(...items.map((text) => element("li", text)));
    $("config-errors").hidden = !items.length;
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
    normalizeChannel, channelError, renderChannelNames, renderStatus, renderHistory };
}());
