(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var meta = null, state = null, ports = null, adapters = null;
  var lastId = 0, paused = false, liveRows = [], MAX_ROWS = 500;
  var editing = null, scanSource = null, pending = null;

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
  function when(ts) { return ts ? new Date(ts * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit"}) : "-"; }
  function clock(iso) { var d = new Date(iso); return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"}) + "." + String(d.getMilliseconds()).padStart(3, "0"); }
  function size(n) { return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : n >= 1024 ? (n / 1024).toFixed(1) + " KB" : n + " B"; }

  async function api(method, url, body, raw) {
    var opt = {method: method, cache: "no-store", headers: {}};
    if (body !== undefined) {
      if (raw) { opt.body = body; opt.headers["content-type"] = "application/octet-stream"; }
      else { opt.body = JSON.stringify(body); opt.headers["content-type"] = "application/json"; }
    }
    var r = await fetch(url, opt);
    var data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) {
      var err = new Error((data && (data.detail || data.error)) || (url + " answered " + r.status));
      err.fields = data && data.fields;
      err.status = r.status;
      throw err;
    }
    return data;
  }

  function showError(text) { var el = $("error"); el.hidden = !text; el.textContent = text || ""; }
  function badge(text, tone) { return "<span class='badge" + (tone ? " badge-" + tone : "") + "'>" + esc(text) + "</span>"; }
  var STATE_TONE = {running: "success", starting: "info", error: "danger", stopped: ""};
  var STATE_TEXT = {running: "Running", starting: "Pending", error: "Failed", stopped: "Stopped"};

  // Navigation -----------------------------------------------------------------

  function route() {
    var page = (location.hash || "#sources").slice(1);
    if (!document.querySelector("[data-page='" + page + "']")) page = "sources";
    document.querySelectorAll("[data-page]").forEach(function (s) { s.hidden = s.dataset.page !== page; });
    document.querySelectorAll("[data-nav]").forEach(function (a) {
      if (a.dataset.nav === page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    if (page === "maps") loadMaps();
    if (page === "frames") loadFrames();
    if (page === "adapters") loadAdapters();
    if (page === "faults") loadFaults();
    if (page === "live") loadCaptures();
  }
  window.addEventListener("hashchange", route);

  // State ----------------------------------------------------------------------

  function typeTitle(t) { return meta && meta.schema[t] ? meta.schema[t].title : t; }
  function connection(cfg) {
    if (!cfg) return "";
    if (cfg.port) return cfg.port.replace("/dev/serial/by-id/", "") + " " + cfg.baud + " " + cfg.bytesize + cfg.parity + cfg.stopbits;
    if (cfg.host) return cfg.host + ":" + cfg.tcp_port + (cfg.topic ? " " + cfg.topic : "");
    if (cfg.bind) return cfg.bind + ":" + cfg.tcp_port;
    if (cfg.interface) return cfg.interface + (cfg.fd ? " FD" : "");
    if (cfg.bus) return cfg.bus + (cfg.mode === "poll" ? " 0x" + Number(cfg.i2c_address).toString(16) : " scan");
    if (cfg.device) return cfg.device;
    return "/sys/bus/w1";
  }

  var configs = {};
  async function refreshState() {
    var s;
    try { s = await api("GET", "/api/state"); } catch (e) { showError("The bus monitor is not answering: " + e.message); return; }
    showError("");
    state = s;
    $("version").textContent = "v" + s.version;
    var w = s.writes || {};
    var wb = $("writes_badge"), ws = $("writes_state");
    [wb, ws].forEach(function (el) {
      el.textContent = w.on ? "Writes on" : "Read only";
      el.className = "badge " + (w.on ? "badge-warning" : "badge-success");
    });
    $("writes_since").textContent = w.on ? "since " + (w.since || "?") + (w.by ? ", by " + w.by : "") : "";
    $("w_on").textContent = w.on ? "On" : "Off";
    $("w_since").textContent = w.since || "-";
    $("w_by").textContent = w.by || "-";
    $("send_fields").disabled = !w.on;
    var probs = (s.problems || []);
    $("problems").hidden = !probs.length;
    $("problems").innerHTML = probs.map(function (p) { return "<div>" + esc(p) + "</div>"; }).join("");
    var total = 0;
    var rows = s.sources.map(function (src) {
      total += src.fault_total || 0;
      var cfg = configs[src.id];
      var c = src.counts || {};
      var acts = [];
      acts.push(src.enabled ? "<button class='btn btn-sm' data-act='stop' data-id='" + esc(src.id) + "'>Stop</button>"
        : "<button class='btn btn-sm' data-act='start' data-id='" + esc(src.id) + "'>Start</button>");
      acts.push("<button class='btn btn-sm' data-act='edit' data-id='" + esc(src.id) + "'>Edit</button>");
      if ((src.type === "modbus-rtu" || src.type === "modbus-tcp") && src.enabled)
        acts.push("<button class='btn btn-sm' data-act='scan' data-id='" + esc(src.id) + "'>Scan</button>");
      acts.push("<details class='confirm'><summary class='btn btn-sm btn-ghost'>Delete</summary><button class='btn btn-sm btn-danger' data-act='delete' data-id='" + esc(src.id) + "'>Delete " + esc(src.name) + "</button></details>");
      var status = badge(STATE_TEXT[src.state] || src.state, STATE_TONE[src.state]);
      if (src.error) status += "<div class='field-error'>" + esc(src.error) + "</div>";
      var scan = src.extra && src.extra.scan;
      if (scan && scan.found) status += "<div class='muted'>Scan: " + (scan.running ? "at unit " + scan.at + ", " : "") + "found " + (scan.found.map(function (f) { return f.unit; }).join(", ") || "none") + "</div>";
      if (src.extra && src.extra.present) status += "<div class='muted'>Found " + esc(src.extra.present.join(" ") || "nothing") + "</div>";
      if (src.extra && src.extra.clients && src.extra.clients.length) status += "<div class='muted'>" + esc(src.extra.clients.join(", ")) + "</div>";
      var notLogged = c.not_logged ? "<div class='muted'>" + c.not_logged + " not logged (rate limit)</div>" : "";
      return "<tr" + (src.state === "error" ? " class='bm-fault'" : "") + "><td>" + esc(src.name) + "<div class='muted mono'>" + esc(src.id) + "</div></td><td>" + esc(typeTitle(src.type)) +
        "</td><td class='mono'>" + esc(connection(cfg)) + "</td><td>" + status + "</td><td class='num'>" + (c.items || 0) + notLogged +
        "</td><td class='num'>" + (src.fault_total ? "<a href='#faults'>" + src.fault_total + "</a>" : "0") + "</td><td>" + (src.last_item ? when(src.last_item) : "-") +
        "</td><td class='actions-cell'><div class='actions'>" + acts.join("") + "</div></td></tr>";
    });
    $("sources_rows").innerHTML = rows.length ? rows.join("") : "<tr><td colspan='8' class='empty'>No sources yet. Add one to start reading a bus.</td></tr>";
    Object.keys(s.other_faults || {}).forEach(function (k) { total += s.other_faults[k]; });
    $("nav_faults").hidden = !total;
    $("nav_faults").textContent = total;
    fillSourceSelects(s.sources);
    fillSendSources(s.sources);
  }

  function fillSourceSelects(list) {
    ["f_source", "x_source"].forEach(function (id) {
      var el = $(id), cur = el.value;
      var ids = list.map(function (s) { return s.id; });
      Object.keys((state && state.other_faults) || {}).forEach(function (k) { if (ids.indexOf(k) < 0) ids.push(k); });
      var html = "<option value=''>All sources</option>" + ids.map(function (i) { return "<option" + (i === cur ? " selected" : "") + ">" + esc(i) + "</option>"; }).join("");
      if (el.innerHTML !== html) el.innerHTML = html;
    });
  }

  async function loadConfigs() {
    var d = await api("GET", "/api/sources");
    configs = {};
    d.sources.forEach(function (c) { configs[c.id] = c; });
  }

  document.addEventListener("click", async function (ev) {
    var b = ev.target.closest("[data-act]");
    if (!b) return;
    var id = b.dataset.id, act = b.dataset.act;
    try {
      if (act === "start" || act === "stop") await api("POST", "/api/sources/" + encodeURIComponent(id) + "/" + act);
      if (act === "delete") await api("DELETE", "/api/sources/" + encodeURIComponent(id));
      if (act === "edit") { openForm(configs[id]); return; }
      if (act === "scan") { scanSource = id; $("scan_card").hidden = false; $("scan_result").textContent = ""; $("scan_card").scrollIntoView({block: "nearest"}); return; }
      if (act === "view-map") { viewMap(id); return; }
      if (act === "delete-map") { await api("DELETE", "/api/maps/" + encodeURIComponent(id)); loadMaps(); await loadMeta(); return; }
      if (act === "view-frame") { viewFrame(id); return; }
      if (act === "delete-frame") { await api("DELETE", "/api/frames/" + encodeURIComponent(id)); loadFrames(); await loadMeta(); return; }
      await loadConfigs();
      refreshState();
    } catch (e) { showError(e.message); }
  });

  // Source form ----------------------------------------------------------------

  function options(list, cur, labels) {
    return list.map(function (o) {
      var v = String(o), sel = String(cur) === v ? " selected" : "";
      return "<option value='" + esc(v) + "'" + sel + ">" + esc(labels && labels[v] ? labels[v] : v) + "</option>";
    }).join("");
  }

  function fieldHtml(f, value) {
    var v = value === undefined || value === null ? f["default"] : value;
    var id = "sf_" + f.name, input;
    var hint = f.hint ? "<span class='hint'>" + esc(f.hint) + "</span>" : "";
    var dl = "";
    switch (f.kind) {
      case "bool":
        return "<label class='check'><input type='checkbox' id='" + id + "' name='" + f.name + "'" + (v ? " checked" : "") + "> " + esc(f.label) + "</label>" + (f.hint ? "<span class='hint bm-check-hint'>" + esc(f.hint) + "</span>" : "") + "<span class='field-error' data-err='" + f.name + "'></span>";
      case "choice":
        var labels = f.name === "parity" ? meta.parities : f.name === "table" ? meta.tables : f.name === "decoder" ? Object.assign({}, meta.decoders.can, meta.decoders.mqtt) : null;
        input = "<select id='" + id + "' name='" + f.name + "'>" + options(f.options, v, labels) + "</select>";
        break;
      case "decoder-stream":
      case "decoder-block":
        var dec = meta.decoders.stream, keys = Object.keys(dec).filter(function (k) { return f.kind === "decoder-stream" || k === "raw" || k.indexOf("custom:") === 0; });
        input = "<select id='" + id + "' name='" + f.name + "'>" + options(keys, v, dec) + "</select>";
        break;
      case "map":
        var mk = [""].concat(Object.keys(meta.maps)), ml = {"": "None (read a range)"};
        Object.keys(meta.maps).forEach(function (k) { ml[k] = k + " (" + meta.maps[k].title + ")"; });
        input = "<select id='" + id + "' name='" + f.name + "'>" + options(mk, v, ml) + "</select>";
        break;
      case "unit-maps":
        var text = typeof v === "object" ? Object.keys(v).map(function (k) { return k + "=" + v[k]; }).join(", ") : v;
        input = "<input id='" + id + "' name='" + f.name + "' maxlength='1000' value='" + esc(text) + "' placeholder='1=map-id, 2=other-map'>";
        hint = "<span class='hint'>" + esc((f.hint ? f.hint + " " : "") + "Maps: " + (Object.keys(meta.maps).join(", ") || "none loaded")) + "</span>";
        break;
      case "serial-port":
      case "i2c-bus":
      case "spi-dev":
      case "can-iface":
        var list = [];
        if (ports) {
          if (f.kind === "serial-port") list = ports.serial.map(function (p) { return [p.path, (p.product || p.device) + (p.usb ? " (" + p.usb + ")" : "")]; });
          if (f.kind === "i2c-bus") list = ports.i2c.map(function (p) { return [p, ""]; });
          if (f.kind === "spi-dev") list = ports.spi.map(function (p) { return [p, ""]; });
          if (f.kind === "can-iface") list = ports.can.map(function (p) { return [p.name, p.state]; });
        }
        dl = "<datalist id='dl_" + f.name + "'>" + list.map(function (p) { return "<option value='" + esc(p[0]) + "'>" + esc(p[1]) + "</option>"; }).join("") + "</datalist>";
        input = "<input id='" + id + "' name='" + f.name + "' list='dl_" + f.name + "' maxlength='240' value='" + esc(v) + "' autocomplete='off'>";
        break;
      case "byte":
        input = "<input id='" + id + "' name='" + f.name + "' maxlength='6' value='0x" + Number(v).toString(16).toUpperCase().padStart(2, "0") + "'>";
        break;
      case "int":
      case "float":
      case "port":
        input = "<input id='" + id + "' name='" + f.name + "' type='number'" + (f.kind === "float" ? " step='any'" : "") + (f.min != null ? " min='" + f.min + "'" : "") + (f.max != null ? " max='" + f.max + "'" : "") + " value='" + esc(v) + "'>";
        break;
      default:
        input = "<input id='" + id + "' name='" + f.name + "' maxlength='" + (f.max || 253) + "' value='" + esc(v) + "'>";
    }
    return "<label>" + esc(f.label) + " " + input + hint + "<span class='field-error' data-err='" + f.name + "'></span></label>" + dl;
  }

  function renderFields(type, cfg) {
    var spec = meta.schema[type];
    var html = meta.common.map(function (f) { return fieldHtml(f, cfg ? cfg[f.name] : undefined); }).join("");
    html += spec.fields.map(function (f) { return fieldHtml(f, cfg ? cfg[f.name] : undefined); }).join("");
    $("source_fields").innerHTML = html;
    var hints = adapters && adapters.types[type];
    $("source_adapters").innerHTML = hints && hints.length ? "Adapters for this on " + esc(adapters.tester_title) + ": " +
      hints.map(function (p) { return esc(p.title) + ": " + (p.adapters.slice(0, 3).map(function (a) { return esc(a.title) + (a.plugged ? " (plugged in)" : ""); }).join(", ") || "none"); }).join("; ") + ". <a href='#adapters'>All adapters</a>" : "";
  }

  function openForm(cfg) {
    editing = cfg ? cfg.id : null;
    $("source_form_title").textContent = cfg ? "Edit " + cfg.name : "Add source";
    var types = Object.keys(meta.schema);
    $("source_type").innerHTML = options(types, cfg ? cfg.type : "serial", Object.fromEntries(types.map(function (t) { return [t, meta.schema[t].title]; })));
    $("source_type").disabled = !!cfg;
    renderFields(cfg ? cfg.type : "serial", cfg);
    $("source_form_card").hidden = false;
    $("source_form_card").scrollIntoView({block: "nearest"});
  }

  $("add_source").addEventListener("click", function () { openForm(null); });
  $("source_cancel").addEventListener("click", function () { $("source_form_card").hidden = true; });
  $("source_type").addEventListener("change", function () { renderFields($("source_type").value, null); });

  $("source_form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var type = $("source_type").value, body = {type: type};
    if (editing) body.id = editing;
    meta.common.concat(meta.schema[type].fields).forEach(function (f) {
      var el = $("sf_" + f.name);
      if (!el) return;
      body[f.name] = f.kind === "bool" ? el.checked : el.value;
    });
    document.querySelectorAll("#source_fields [data-err]").forEach(function (e) { e.textContent = ""; });
    document.querySelectorAll("#source_fields [aria-invalid]").forEach(function (e) { e.removeAttribute("aria-invalid"); });
    try {
      await api("POST", "/api/sources", body);
      $("source_form_card").hidden = true;
      await loadConfigs();
      refreshState();
    } catch (e) {
      if (e.fields) {
        Object.keys(e.fields).forEach(function (k) {
          var err = document.querySelector("#source_fields [data-err='" + k + "']");
          var inp = $("sf_" + k);
          if (err) err.textContent = e.fields[k]; else showError(k + ": " + e.fields[k]);
          if (inp) inp.setAttribute("aria-invalid", "true");
        });
      } else showError(e.message);
    }
  });

  // Scan -------------------------------------------------------------------------

  $("scan_form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var f = new FormData(ev.target);
    try {
      var r = await api("POST", "/api/sources/" + encodeURIComponent(scanSource) + "/scan", {first: Number(f.get("first")), last: Number(f.get("last")), table: f.get("table"), address: Number(f.get("address"))});
      $("scan_result").textContent = "Scanning " + r.units + " unit ids. Results show in the source's row and on the Live page.";
    } catch (e) { $("scan_result").textContent = e.message; }
  });
  $("scan_cancel").addEventListener("click", function () { if (scanSource) api("POST", "/api/sources/" + encodeURIComponent(scanSource) + "/scan-cancel").catch(function () {}); });
  $("scan_close").addEventListener("click", function () { $("scan_card").hidden = true; });

  // Ports ------------------------------------------------------------------------

  async function loadPorts() {
    try { ports = await api("GET", "/api/ports"); } catch (e) { return; }
    $("ports").innerHTML = ports.serial.length ? ports.serial.map(function (p) {
      return "<tr><td class='mono'>" + esc(p.path) + "</td><td class='mono'>" + esc(p.device) + "</td><td class='mono'>" + esc(p.usb || "-") + "</td><td>" + esc([p.manufacturer, p.product].filter(Boolean).join(" ") || "-") + "</td><td class='mono'>" + esc(p.serial || "-") + "</td></tr>";
    }).join("") : "<tr><td colspan='5' class='empty'>No serial ports found. Plug in a USB adapter, then refresh.</td></tr>";
    $("buses").innerHTML = "<dt>I2C</dt><dd class='mono'>" + esc(ports.i2c.join(", ") || "none (raspi-config, Interface options, I2C)") + "</dd>" +
      "<dt>SPI</dt><dd class='mono'>" + esc(ports.spi.join(", ") || "none (raspi-config, Interface options, SPI)") + "</dd>" +
      "<dt>CAN</dt><dd class='mono'>" + esc(ports.can.map(function (c) { return c.name + " (" + c.state + ")"; }).join(", ") || "none") + "</dd>" +
      "<dt>1-Wire</dt><dd class='mono'>" + esc(ports.one_wire.join(", ") || "none (dtoverlay=w1-gpio)") + "</dd>";
  }
  $("ports_refresh").addEventListener("click", loadPorts);

  // Live -------------------------------------------------------------------------

  function fieldsText(item) {
    var f = item.fields || {}, u = item.units || {};
    return Object.keys(f).map(function (k) {
      var v = f[k];
      if (v !== null && typeof v === "object") v = JSON.stringify(v);
      return k + "=" + v + (u[k] ? " " + u[k] : "");
    }).join("  ");
  }

  function rowHtml(e) {
    var d = e.data || {};
    var fault = e.kind === "fault" || e.kind === "error";
    var faults = (d.faults || []).map(function (f) { return "<div class='field-error'>" + esc(f) + "</div>"; }).join("");
    var tag = e.kind === "frame" ? "" : badge(e.kind === "fault" ? "Fault" : e.kind === "error" ? "Error" : e.kind === "write" ? "Write" : "Status", e.kind === "fault" || e.kind === "error" ? "danger" : e.kind === "write" ? "warning" : "info") + " ";
    var fields = fieldsText(d);
    var detail = fields ? "<details class='bm-fields-detail'><summary>" + tag + esc(d.summary) + "</summary><div class='mono muted'>" + esc(fields) + "</div></details>" : tag + esc(d.summary);
    return "<tr class='" + (fault ? "bm-fault" : "") + "'><td class='mono bm-time'>" + esc(clock(d.time || e.time)) + "</td><td class='mono'>" + esc(e.source) +
      "</td><td>" + detail + faults + "</td><td class='mono bm-bytes' title='" + esc(d.bytes) + "'>" + esc((d.bytes || "").slice(0, 96)) + "</td></tr>";
  }

  function matches(e) {
    var text = $("f_text").value.trim().toLowerCase();
    if (!text) return true;
    var d = e.data || {};
    return (d.summary + " " + fieldsText(d) + " " + (d.faults || []).join(" ")).toLowerCase().indexOf(text) >= 0;
  }

  function renderLive() {
    var rows = liveRows.filter(matches);
    $("live_rows").innerHTML = rows.length ? rows.slice().reverse().map(rowHtml).join("") : "<tr><td colspan='4' class='empty'>Nothing received yet. Start a source on the Sources page.</td></tr>";
  }

  function filterParams() {
    var kind = $("f_faults").checked ? "fault" : $("f_kind").value;
    return "source=" + encodeURIComponent($("f_source").value) + "&kind=" + encodeURIComponent(kind);
  }

  async function pollEvents() {
    if (paused) return;
    var d;
    try { d = await api("GET", "/api/events?since=" + lastId + "&" + filterParams() + "&limit=500"); } catch (e) { return; }
    if (d.events.length) {
      if (lastId && d.events.length >= 500) $("live_note").textContent = "More arrived than the view shows; the newest are listed. Export for the full log.";
      lastId = d.last;
      liveRows = liveRows.concat(d.events).slice(-MAX_ROWS);
      renderLive();
    }
  }

  function resetLive() { lastId = 0; liveRows = []; $("live_note").textContent = ""; renderLive(); pollEvents(); }
  ["f_source", "f_kind", "f_faults"].forEach(function (id) { $(id).addEventListener("change", resetLive); });
  $("f_text").addEventListener("input", renderLive);
  $("live_filters").addEventListener("submit", function (ev) { ev.preventDefault(); });
  $("pause").addEventListener("click", function () {
    paused = !paused;
    $("pause").textContent = paused ? "Resume" : "Pause";
    $("live_note").textContent = paused ? "Paused. New frames are still logged." : "";
    if (!paused) pollEvents();
  });
  $("clear_view").addEventListener("click", function () { liveRows = []; renderLive(); });

  $("export_form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var f = new FormData(ev.target), fmt = ev.submitter && ev.submitter.value === "jsonl" ? "jsonl" : "csv";
    var q = [];
    if (f.get("since")) q.push("since=" + new Date(f.get("since")).getTime() / 1000);
    if (f.get("until")) q.push("until=" + new Date(f.get("until")).getTime() / 1000);
    if (f.get("source")) q.push("source=" + encodeURIComponent(f.get("source")));
    if (f.get("faults")) q.push("faults=true");
    location.href = "/api/export." + fmt + "?" + q.join("&");
  });

  $("replay_form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var f = new FormData(ev.target), file = f.get("file");
    if (!file || !file.size) { $("replay_result").textContent = "Choose a file first."; return; }
    if (file.size > 8 * 1048576) { $("replay_result").textContent = "That file is larger than 8 MB."; return; }
    $("replay_result").textContent = "Decoding...";
    try {
      var q = "decoder=" + encodeURIComponent(f.get("decoder")) + "&format=" + encodeURIComponent(f.get("format")) + "&name=" + encodeURIComponent(f.get("name") || "capture") + "&unit_maps=" + encodeURIComponent(f.get("unit_maps") || "");
      var r = await api("POST", "/api/replay?" + q, await file.arrayBuffer(), true);
      $("replay_result").textContent = r.items + " items, " + r.faults + " with faults" + (r.skipped_lines ? ", " + r.skipped_lines + " lines skipped" : "") + ". They are in the view as " + r.source + ".";
    } catch (e) { $("replay_result").textContent = e.message; }
  });
  $("replay_form").elements.format.addEventListener("change", fillReplayDecoders);

  function fillReplayDecoders() {
    var can = $("replay_form").elements.format.value === "candump";
    var dec = can ? meta.decoders.can : meta.decoders.stream;
    $("replay_decoder").innerHTML = options(Object.keys(dec), "", dec);
  }

  async function loadCaptures() {
    try {
      var d = await api("GET", "/api/captures");
      $("captures").innerHTML = d.captures.length ? d.captures.map(function (c) {
        return "<tr><td class='mono'>" + esc(c.name) + "</td><td class='num'>" + size(c.bytes) + "</td><td>" + when(c.modified) + "</td><td class='actions-cell'><div class='actions'><a class='btn btn-sm' href='/api/captures/" + encodeURIComponent(c.name) + "' download>Download</a></div></td></tr>";
      }).join("") : "<tr><td colspan='4' class='empty'>No captures. Turn on Keep a raw capture for a serial or TCP source.</td></tr>";
    } catch (e) { /* the list is optional */ }
  }

  // Faults -----------------------------------------------------------------------

  async function loadFaults() {
    var d;
    try { d = await api("GET", "/api/faults"); } catch (e) { showError(e.message); return; }
    $("faults_rows").innerHTML = d.faults.length ? d.faults.map(function (f) {
      return "<tr class='bm-fault'><td class='mono'>" + esc(f.source) + "</td><td>" + esc(f.text || f.fault) + "</td><td class='num'>" + f.count + "</td><td>" + when(f.first) + "</td><td>" + when(f.last) + "</td><td class='muted'>" + esc(f.example || "") + "</td></tr>";
    }).join("") : "<tr><td colspan='6' class='empty'>No faults. Each one a decoder finds is counted here.</td></tr>";
  }
  $("clear_faults").addEventListener("click", async function () { await api("POST", "/api/faults/clear"); loadFaults(); refreshState(); });

  // Register maps ------------------------------------------------------------------

  async function loadMaps() {
    var d;
    try { d = await api("GET", "/api/maps"); } catch (e) { showError(e.message); return; }
    $("maps_rows").innerHTML = d.maps.length ? d.maps.map(function (m) {
      var acts = "<button class='btn btn-sm' data-act='view-map' data-id='" + esc(m.id) + "'>View</button>";
      if (!m.builtin) acts += "<details class='confirm'><summary class='btn btn-sm btn-ghost'>Delete</summary><button class='btn btn-sm btn-danger' data-act='delete-map' data-id='" + esc(m.id) + "'>Delete " + esc(m.id) + "</button></details>";
      return "<tr><td class='mono'>" + esc(m.id) + "</td><td>" + esc(m.title) + "</td><td>" + esc(m.kind) + "</td><td class='num'>" + m.registers + "</td><td class='num'>" + m.writable + "</td><td>" + (m.verified ? badge("Yes", "success") : badge("Not yet")) + "</td><td>" + (m.builtin ? "Built in" : "Uploaded") + "</td><td class='actions-cell'><div class='actions'>" + acts + "</div></td></tr>";
    }).join("") : "<tr><td colspan='8' class='empty'>No register maps. Upload a map file.</td></tr>";
  }

  async function viewMap(id) {
    var m = await api("GET", "/api/maps/" + encodeURIComponent(id));
    $("map_view_title").textContent = m.title + " (" + m.id + ")";
    $("map_regs").innerHTML = Object.keys(m.registers).map(function (k) {
      var r = m.registers[k];
      var range = r.min != null || r.max != null ? (r.min != null ? r.min : "") + " to " + (r.max != null ? r.max : "") : "";
      var f = Object.values(r.faults).concat(Object.values(r.fault_bits)).join(", ");
      return "<tr><td class='mono'>" + esc(r.name) + "</td><td>" + esc(r.table) + "</td><td class='num'>" + r.address + "</td><td class='mono'>" + esc(r.type) + "</td><td class='num'>" + r.scale + "</td><td>" + esc(r.unit) + "</td><td>" + (r.access === "rw" ? "Read and write" : "Read") + "</td><td>" + esc(range) + "</td><td>" + esc(f) + "</td></tr>";
    }).join("");
    $("map_view").hidden = false;
  }
  $("map_view_close").addEventListener("click", function () { $("map_view").hidden = true; });

  async function upload(input, url, resultId, after) {
    var file = input.files[0];
    input.value = "";
    if (!file) return;
    var el = $(resultId);
    el.hidden = false;
    try {
      var r = await api("POST", url, await file.text(), true);
      el.className = "alert alert-success";
      el.textContent = "Saved " + r.id + ".";
      await loadMeta();
      after();
    } catch (e) {
      el.className = "alert alert-danger";
      el.textContent = e.message;
    }
  }
  $("map_pick").addEventListener("click", function () { $("map_file").click(); });
  $("frame_pick").addEventListener("click", function () { $("frame_file").click(); });
  $("map_file").addEventListener("change", function () { upload($("map_file"), "/api/maps", "map_result", loadMaps); });
  $("frame_file").addEventListener("change", function () { upload($("frame_file"), "/api/frames", "frame_result", loadFrames); });

  // Frame definitions ---------------------------------------------------------------

  async function loadFrames() {
    var d;
    try { d = await api("GET", "/api/frames"); } catch (e) { showError(e.message); return; }
    $("frames_rows").innerHTML = d.frames.length ? d.frames.map(function (f) {
      var acts = "<button class='btn btn-sm' data-act='view-frame' data-id='" + esc(f.id) + "'>View</button><a class='btn btn-sm' href='/api/frames/" + encodeURIComponent(f.id) + "' download='" + esc(f.id) + ".toml'>Download</a>";
      if (!f.builtin) acts += "<details class='confirm'><summary class='btn btn-sm btn-ghost'>Delete</summary><button class='btn btn-sm btn-danger' data-act='delete-frame' data-id='" + esc(f.id) + "'>Delete " + esc(f.id) + "</button></details>";
      return "<tr><td class='mono'>" + esc(f.id) + "</td><td>" + esc(f.title) + "</td><td class='mono'>" + esc(f.checksum) + "</td><td class='num'>" + f.fields + "</td><td>" + esc(f.messages.join(", ") || "-") + "</td><td>" + (f.builtin ? "Built in" : "Uploaded") + "</td><td class='actions-cell'><div class='actions'>" + acts + "</div></td></tr>";
    }).join("") : "<tr><td colspan='7' class='empty'>No frame definitions. Upload one, starting from a built-in example.</td></tr>";
  }

  async function viewFrame(id) {
    var r = await fetch("/api/frames/" + encodeURIComponent(id), {cache: "no-store"});
    $("frame_view_title").textContent = id + ".toml";
    $("frame_text").textContent = await r.text();
    $("frame_view").hidden = false;
  }
  $("frame_view_close").addEventListener("click", function () { $("frame_view").hidden = true; });

  // Adapters ---------------------------------------------------------------------

  async function loadAdapters() {
    try { adapters = await api("GET", "/api/adapters"); } catch (e) { return; }
    $("tester_line").textContent = "Which adapter to use for each kind of source on this device: " + adapters.tester_title + " (" + (adapters.model || "model not reported") + ").";
    var rows = [];
    Object.keys(adapters.types).forEach(function (t) {
      adapters.types[t].forEach(function (p, i) {
        var list = p.adapters.map(function (a) {
          return "<div>" + esc(a.title) + (a.usb ? " <span class='mono muted'>" + esc(a.usb) + "</span>" : "") + " " +
            (a.onboard ? badge("Onboard", "info") : "") + (a.popular ? badge("Common") : "") + (a.plugged ? badge("Plugged in", "success") : "") + "</div>";
        }).join("") || "<span class='muted'>None for this device</span>";
        rows.push("<tr><td>" + (i === 0 ? esc(typeTitle(t)) : "") + "</td><td>" + esc(p.title) + "</td><td>" + list + "</td><td class='muted'>" + esc(p.notes) + "</td></tr>");
      });
    });
    $("adapters_rows").innerHTML = rows.join("") || "<tr><td colspan='4' class='empty'>No adapter list is available.</td></tr>";
  }

  // Writes -----------------------------------------------------------------------

  var SEND_TYPES = {
    "serial": ["serial-send"], "modbus-sniff": ["serial-send"], "tcp-client": ["tcp-send"], "tcp-server": ["tcp-send"],
    "udp": ["udp-send"], "can": ["can-send", "obd-request"], "modbus-rtu": ["modbus-write"], "modbus-tcp": ["modbus-write"],
    "i2c": ["i2c-write"], "spi": ["spi-transfer"]
  };
  var SEND_LABELS = {"serial-send": "Send bytes", "tcp-send": "Send bytes", "udp-send": "Send a datagram", "can-send": "Send a CAN frame",
    "obd-request": "OBD-II request", "modbus-write": "Write registers", "i2c-write": "Write I2C registers", "spi-transfer": "SPI transfer"};

  function fillSendSources(list) {
    var el = $("send_source"), cur = el.value;
    var ok = list.filter(function (s) { return s.can_send && SEND_TYPES[s.type]; });
    var html = ok.length ? ok.map(function (s) { return "<option value='" + esc(s.id) + "'" + (s.id === cur ? " selected" : "") + ">" + esc(s.name) + " (" + esc(typeTitle(s.type)) + ")</option>"; }).join("") : "<option value=''>No running source can send</option>";
    if (el.innerHTML !== html) { el.innerHTML = html; fillSendTypes(); }
  }

  function fillSendTypes() {
    var cfg = configs[$("send_source").value];
    var types = cfg ? SEND_TYPES[cfg.type] || [] : [];
    $("send_type").innerHTML = options(types, $("send_type").value, SEND_LABELS);
    renderSendFields();
  }

  function input(name, label, value, hint, extra) {
    return "<label>" + esc(label) + " <input name='" + name + "' value='" + esc(value || "") + "' " + (extra || "") + ">" + (hint ? "<span class='hint'>" + esc(hint) + "</span>" : "") + "</label>";
  }

  function renderSendFields() {
    var t = $("send_type").value, cfg = configs[$("send_source").value] || {}, html = "";
    if (t === "serial-send" || t === "tcp-send" || t === "spi-transfer") html = input("hex", "Bytes (hex)", "", "For example 01 03 00 00 00 0A C5 CD", "maxlength='3000' class='mono'");
    if (t === "udp-send") html = input("host", "To host", "", "") + input("port", "Port", "", "", "type='number' min='1' max='65535'") + input("hex", "Bytes (hex)", "", "", "class='mono'");
    if (t === "can-send") html = input("id", "Identifier (hex)", "", "Up to 7FF, or 1FFFFFFF with Extended") + "<label class='check'><input type='checkbox' name='ext'> Extended (29-bit)</label>" + (cfg.fd ? "<label class='check'><input type='checkbox' name='fd'> CAN FD</label>" : "") + input("hex", "Data (hex)", "", "0 to 8 bytes", "class='mono'");
    if (t === "obd-request") html = "<label>Mode <select name='mode'><option value='01'>01 Current data</option><option value='03'>03 Stored trouble codes</option><option value='07'>07 Pending trouble codes</option><option value='09'>09 Vehicle information</option><option value='0A'>0A Permanent trouble codes</option></select></label>" + input("pid", "PID (hex)", "0C", "Modes 01 and 09 only. 0C engine speed, 0D speed, 05 coolant") + "<label class='check'><input type='checkbox' name='ext'> 29-bit ids</label>";
    if (t === "modbus-write") {
      html = input("unit", "Unit id", cfg.unit || 1, "", "type='number' min='1' max='247'");
      var m = cfg.map && meta.maps[cfg.map];
      if (m && m.writable.length) html += "<label>Register <select name='register'>" + options(m.writable, "") + "</select><span class='hint'>Writable registers of " + esc(cfg.map) + ". The value is in engineering units and must be inside the register's range.</span></label>" + input("value", "Value", "", "");
      else html += "<label>Table <select name='table'><option value='holding'>Holding registers</option><option value='coil'>Coil</option></select></label>" + input("address", "Register", "", "0-based protocol address", "type='number' min='0' max='65535'") + input("values", "Values", "", "Raw register values 0 to 65535, separated by commas (for a coil: 0 or 1 in Value)") + input("value", "Coil value", "", "0 or 1");
    }
    if (t === "i2c-write") html = input("address", "Device address (hex)", "", "") + input("register", "Register (hex)", "", "") + input("hex", "Bytes (hex)", "", "", "class='mono'");
    $("send_extra").innerHTML = html;
  }

  $("send_source").addEventListener("change", fillSendTypes);
  $("send_type").addEventListener("change", renderSendFields);

  function sendAction() {
    var a = {type: $("send_type").value, source: $("send_source").value};
    $("send_extra").querySelectorAll("input, select").forEach(function (el) {
      if (el.type === "checkbox") a[el.name] = el.checked;
      else if (el.value !== "") a[el.name] = el.value;
    });
    if (a.type === "modbus-write" && a.table === "holding") delete a.value;
    if (a.type === "modbus-write" && a.table === "coil") delete a.values;
    return a;
  }

  $("send_form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    $("send_result").textContent = "";
    try {
      var action = sendAction();
      try {
        pending = await api("POST", "/api/write/prepare", {action: action});
      } catch (e) {
        // 409: another device is sending this CAN identifier. It takes a second yes.
        if (e.status !== 409 || !window.confirm(e.message + " Send it anyway?")) throw e;
        action.anyway = true;
        pending = await api("POST", "/api/write/prepare", {action: action});
      }
      $("confirm_text").textContent = pending.summary;
      $("confirm").hidden = false;
    } catch (e) { $("send_result").textContent = e.message; $("confirm").hidden = true; }
  });
  $("confirm_cancel").addEventListener("click", function () { pending = null; $("confirm").hidden = true; });
  $("confirm_send").addEventListener("click", async function () {
    if (!pending) return;
    var p = pending;
    pending = null;
    $("confirm").hidden = true;
    try {
      var r = await api("POST", "/api/write/commit", {token: p.token, action: p.action});
      $("send_result").textContent = "Done: " + r.result + ".";
    } catch (e) { $("send_result").textContent = e.message; }
  });

  // Start ------------------------------------------------------------------------

  async function loadMeta() {
    meta = await api("GET", "/api/meta");
    fillReplayDecoders();
  }

  async function init() {
    try { await loadMeta(); await loadConfigs(); } catch (e) { showError("The bus monitor is not answering: " + e.message); }
    route();
    loadPorts();
    loadAdapters();
    await refreshState();
    pollEvents();
    setInterval(pollEvents, 1000);
    setInterval(async function () { try { await loadConfigs(); } catch (e) { /* shown by refreshState */ } refreshState(); }, 2000);
    setInterval(function () { if (location.hash === "#faults") loadFaults(); }, 3000);
  }
  init();
})();
