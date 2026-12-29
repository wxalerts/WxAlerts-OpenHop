// The WxAlerts account: starting a sign-in, finishing it on return, and signing out.
(function () {
  "use strict";

  const PAGE_PATH = "/plugins/wxalerts.alerts/";
  const AUTHORIZE = "https://auth.wxalerts.org/application/o/authorize/?";
  const TITLES = { signed_out: "Not connected", signing_in: "Connecting", signed_in: "Connected", paused: "Paused" };
  const LINKS = {
    plan_required: { text: "See plans", href: "https://wxalerts.org/pricing/" },
    instance_limit: { text: "Manage Repeaters", href: "https://wxalerts.org/account/" },
    still_listed: { text: "Manage Repeaters", href: "https://wxalerts.org/account/" }
  };

  // What the sign-in service handed back, or null. The fragment never reaches a server.
  function readReturn(hash, search) {
    for (const text of [hash.replace(/^#/, ""), search.replace(/^\?/, "")]) {
      const params = new URLSearchParams(text);
      const state = params.get("state");
      const code = params.get("code") || "";
      if (!state || (!code && !params.get("error"))) continue;
      return { state, code: params.get("error") ? "" : code };
    }
    return null;
  }

  function describe(runtime, running) {
    const account = (runtime && runtime.account) || null;
    if (!account || !running) return { title: "Status unavailable", detail: "", action: "", link: null, tone: "" };
    const connected = account.state === "signed_in" || account.state === "paused";
    const link = (account.state === "signed_in" && runtime.connection) || {};
    const down = link.state === "disconnected";
    return {
      title: down ? "Connection lost" : link.state === "connecting" ? "Connecting" : TITLES[account.state] || "Status unavailable",
      detail: (down && link.detail) || account.detail || (account.state === "signed_out" ? "Sign in to connect this Repeater to your account." : ""),
      action: connected ? "sign_out" : account.state === "signed_out" ? "sign_in" : "",
      link: LINKS[account.code] || null,
      tone: account.state === "signed_in" && !down && link.state !== "connecting" ? "ready" : down || account.state === "paused" ? "caution" : ""
    };
  }

  const canOpen = (url) => typeof url === "string" && url.startsWith(AUTHORIZE);

  // host: { newId, name, request(fields), waitFor(check), account(), isBlocked(), setBusy(on), changed(), failed(error) }
  function init(host) {
    const { $, setText, setOptional } = window.WxView;
    let working = false;

    function render(runtime, running) {
      const view = describe(runtime, running);
      setText("account-state", view.title);
      $("account-state").className = "state " + view.tone;
      setOptional("account-detail", view.detail);
      $("account-link").hidden = !view.link;
      if (view.link) {
        setText("account-link", view.link.text);
        $("account-link").href = view.link.href;
      }
      const held = working || host.isBlocked();
      $("sign-in").hidden = view.action !== "sign_in" && !(working && !view.action);
      $("sign-out").hidden = view.action !== "sign_out";
      $("sign-in").disabled = $("sign-out").disabled = held;
    }

    async function act(progress, fields) {
      working = true;
      host.setBusy(true);
      setText("account-error", "");
      setText("account-progress", progress);
      host.changed();
      try {
        const id = host.newId();
        await host.request(Object.assign({ id }, fields));
        const done = await host.waitFor(() => host.account().request_id === id);
        if (!done) throw new Error("The service did not answer. Try again.");
        return true;
      } catch (error) {
        setText("account-error", error.message);
        host.failed(error);
        return false;
      } finally {
        working = false;
        host.setBusy(false);
        setText("account-progress", "");
        host.changed();
      }
    }

    async function signIn() {
      if (working || host.isBlocked()) return;
      const fields = { action: "sign_in", return_url: location.origin + PAGE_PATH, name: await host.name() };
      if (!await act("Opening wxalerts.org.", fields)) return;
      const url = host.account().authorize_url;
      if (canOpen(url)) location.assign(url);
      else if (!host.account().detail) setText("account-error", "Sign-in could not be started. Try again.");
    }

    async function finish(result) {
      await act("Connecting to your account.", Object.assign({ action: "finish" }, result));
      const target = $("sign-out").hidden ? $("sign-in") : $("sign-out");
      if (!target.hidden && !target.disabled) target.focus();
    }

    async function signOut() {
      if ($("confirm-sign-out").returnValue !== "sign-out" || working || host.isBlocked()) return;
      if (await act("Signing out.", { action: "sign_out" })) $("sign-in").focus();
    }

    $("sign-in").addEventListener("click", signIn);
    $("sign-out").addEventListener("click", () => {
      $("confirm-sign-out").returnValue = "cancel";
      $("confirm-sign-out").showModal();
    });
    $("confirm-sign-out").addEventListener("close", signOut);
    return { render, finish };
  }

  window.WxAccount = { init, readReturn, describe, canOpen };
}());
