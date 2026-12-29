// The Repeater API, and adding or removing the WxAlerts companion.
(function () {
  "use strict";

  const COMPANION = "wxalerts";
  const FIRST_PORT = 5050;
  const REQUEST_TIMEOUT_MS = 10000;
  // Ports the Repeater refused while this page was open, so a retry moves on.
  const refused = new Set();

  const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
  const unwrap = (body) => isObject(body) && isObject(body.data) ? body.data : body;

  // Error messages are our own: the Repeater's may name keys.
  async function api(path, { method = "GET", payload } = {}) {
    const token = localStorage.getItem("pymc_jwt_token");
    if (!token) throw Object.assign(new Error("signed out"), { signedOut: true });
    const options = { method, headers: { Authorization: "Bearer " + token }, cache: "no-store" };
    if (payload) {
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
    if (!response.ok) throw new Error("The Repeater answered with error " + response.status + ".");
    if (!body || body.success === false) throw new Error("The Repeater refused the request.");
    // The Repeater's clock, so a wrong browser clock does not look like a stopped service.
    const now = Date.parse(response.headers.get("Date") || "") || Date.now();
    return { body, now: now / 1000 };
  }

  async function findCompanion() {
    const { body } = await api("/api/identities");
    const all = unwrap(body).configured_companions;
    if (!Array.isArray(all)) throw new Error("The companions could not be read.");
    return { all, own: all.find((companion) => companion.name === COMPANION) || null };
  }

  // A deleted companion's port stays busy until the Repeater restarts.
  function pickPort(all, storedPort) {
    const used = new Set(all.map((companion) => companion.settings && Number(companion.settings.tcp_port)));
    let port = FIRST_PORT;
    while (used.has(port) || port === storedPort || refused.has(port)) port += 1;
    return port;
  }

  async function readPathHashMode() {
    try {
      const { body } = await api("/api/stats");
      const stats = isObject(body.config) ? body : unwrap(body);
      const mode = stats.config.mesh.path_hash_mode;
      return [0, 1, 2].includes(mode) ? mode : null;
    } catch {
      return null;
    }
  }

  async function removeCompanion() {
    await api("/api/delete_identity?name=" + COMPANION + "&type=companion", { method: "DELETE" });
  }

  async function addCompanion(all, storedPort) {
    const port = pickPort(all, storedPort);
    const settings = { node_name: "WxAlerts", tcp_port: port, bind_address: "127.0.0.1" };
    try {
      await api("/api/create_identity", { method: "POST", payload: { name: COMPANION, type: "companion", settings } });
    } catch (error) {
      if (error.signedOut) throw error;
      refused.add(port);
      throw new Error("The Repeater could not add the companion.");
    }
    return port;
  }

  // Adds the companion and points the settings at it. Leaves no half state.
  async function setUp({ settings, storedPort, save }) {
    const { all, own } = await findCompanion();
    const port = own ? Number(own.settings.tcp_port) : await addCompanion(all, storedPort);
    const mode = await readPathHashMode();
    try {
      await save(Object.assign({}, settings, { companion_host: "127.0.0.1", companion_port: port, path_hash_mode: mode }));
    } catch (error) {
      if (own) throw new Error("The settings could not be saved.");
      try {
        await removeCompanion();
      } catch {
        throw new Error("The settings could not be saved. The companion is still on this Repeater.");
      }
      if (error.signedOut) throw error;
      throw new Error("The settings could not be saved, so the companion was removed.");
    }
    return port;
  }

  window.WxSetup = { api, isObject, unwrap, findCompanion, setUp, removeCompanion };
}());
