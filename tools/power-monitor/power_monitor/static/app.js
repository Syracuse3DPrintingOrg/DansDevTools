(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var S = {
    channels: [], meta: null, writes: {on: false}, alarms: {limits: {}, active: {}}, series: [],
    picked: JSON.parse(localStorage.getItem("pm-series") || "[]"),
    minutes: Number(localStorage.getItem("pm-range")) || 60, lastEvent: 0, events: [], editing: null, pending: null
  };

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]; }); }
  function fmt(v) {
    if (v == null || isNaN(v)) return "-";
    var a = Math.abs(v);
    return a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v.toFixed(3);
  }
  function when(ts) { return ts ? new Date(ts * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit"}) : "-"; }
  function ago(ts) { if (!ts) return "never"; var s = Date.now() / 1000 - ts; return s < 90 ? Math.round(s) + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : when(ts); }
  async function api(url, opts) {
    var r = await fetch(url, Object.assign({cache: "no-store", headers: {"content-type": "application/json"}}, opts || {}));
    var body = null;
    try { body = await r.json(); } catch (e) { body = null; }
    if (!r.ok) throw new Error((body && body.detail) || (url + " answered " + r.status));
    return body;
  }
  function post(url, data) { return api(url, {method: "POST", body: JSON.stringify(data || {})}); }
  function showErrors(list) { var el = $("errors"); el.hidden = !list.length; el.innerHTML = list.map(function (e) { return "<div>" + esc(e) + "</div>"; }).join(""); }

  // Channel form ---------------------------------------------------------------
  var CHIPS = ["ina238", "ina237", "ina228", "ina226", "ina219"];
  function F(name, label, kind, def, extra) { return Object.assign({name: name, label: label, kind: kind, def: def}, extra || {}); }
  var PORT_HINT = "A serial port such as /dev/ttyUSB0, or better its /dev/serial/by-id/ name, which does not change.";
  var FIELDS = {
    "ina2xx": [F("chip", "Chip", "select", "ina238", {options: CHIPS}), F("bus", "I2C bus", "number", 1, {hint: "1 on a Pi's header pins (/dev/i2c-1)."}),
      F("address", "Address", "text", "0x40", {hint: "0x40 to 0x4F, set by the board's A0 and A1 jumpers."}),
      F("shunt_ohms", "Shunt (ohms)", "number", 0.015, {hint: "0.015 on Adafruit's INA238 board, usually 0.1 on INA219 and INA226 boards."}),
      F("max_current", "Maximum current (A)", "number", 10), F("adc_range", "Shunt range (INA228, INA237, INA238)", "select", 0, {options: [[0, "163.84 mV"], [1, "40.96 mV"]]})],
    "ads1115-ct": [F("bus", "I2C bus", "number", 1), F("address", "Address", "text", "0x48"),
      F("input", "Input", "select", "a0-a1", {options: ["a0-a1", "a0-a3", "a1-a3", "a2-a3", "a0", "a1", "a2", "a3"], hint: "Differential against the bias (a0-a1), or single ended."}),
      F("gain", "Full scale (V)", "select", 2.048, {options: [6.144, 4.096, 2.048, 1.024, 0.512, 0.256], hint: "A 1 V clamp peaks at 1.41 V: 2.048 fits it."}),
      F("amps_per_volt", "Clamp rating (A per V)", "number", 30, {hint: "30 for an SCT-013-030 (30A/1V)."}), F("samples", "Samples per reading", "number", 430, {hint: "At 860 a second: 430 is half a second."}),
      F("mains_voltage", "Mains voltage for a power estimate (V)", "number", 0, {hint: "0 for no power estimate. The voltage is not measured."}), F("power_factor", "Power factor for the estimate", "number", 1)],
    "modbus": [F("map", "Register map", "select", "", {options: []}), F("transport", "Line", "select", "rtu", {options: [["rtu", "RTU (serial)"], ["tcp", "TCP"]]}),
      F("port", "Serial port", "text", "", {hint: PORT_HINT, when: "rtu"}), F("baudrate", "Baud rate", "number", "", {hint: "Blank for the map's factory setting.", when: "rtu"}),
      F("parity", "Parity", "select", "", {options: [["", "Map default"], "N", "E", "O"], when: "rtu"}), F("stopbits", "Stop bits", "select", "", {options: [["", "Map default"], 1, 2], when: "rtu"}),
      F("inter_frame_ms", "Gap after each request (ms)", "number", "", {when: "rtu"}),
      F("host", "Host", "text", "", {when: "tcp"}), F("tcp_port", "TCP port", "number", "", {when: "tcp"}),
      F("unit", "Unit (device address)", "number", "", {hint: "Blank for the map's default."}), F("registers", "Registers to read", "text", "", {hint: "Blank for all, or names separated by commas."}),
      F("timeout", "Timeout (s)", "number", 1)],
    "sunspec": [F("host", "Host", "text", ""), F("tcp_port", "TCP port", "number", 502), F("unit", "Unit", "number", 1),
      F("base", "Base address", "select", "auto", {options: [["auto", "Find it (40000, 0, 50000)"], [40000, "40000"], [0, "0"], [50000, "50000"]]})],
    "vedirect": [F("port", "Serial port", "text", "", {hint: "Victron's VE.Direct to USB cable shows as /dev/ttyUSB0. 19200 baud is fixed."})],
    "scpi": [F("model", "Supply", "select", "korad-ka3005p", {options: [["korad-ka3005p", "Korad KA3005P"], ["owon-spe", "Owon SPE series"]]}),
      F("transport", "Line", "select", "serial", {options: [["serial", "USB serial"], ["tcp", "LAN (TCP)"]]}),
      F("port", "Serial port", "text", "", {hint: PORT_HINT, when: "serial"}), F("baudrate", "Baud rate", "number", "", {hint: "Blank for the supply's default.", when: "serial"}),
      F("host", "Host", "text", "", {when: "tcp"}), F("tcp_port", "TCP port", "number", 5025, {when: "tcp"}),
      F("max_voltage", "Highest voltage allowed (V)", "number", "", {hint: "Writes above it are refused. Blank for the supply's own maximum."}),
      F("max_current", "Highest current limit allowed (A)", "number", "")],
    "usbtester": [F("model", "Model", "select", "fnb58", {options: [["fnb58", "FNIRSI FNB58"], ["fnb48s", "FNIRSI FNB48S or FNB48P"], ["fnb48", "FNIRSI FNB48"], ["c1", "FNIRSI C1 or FNAC-28"], ["km003c", "POWER-Z KM003C"]]}),
      F("which", "Which one", "text", "", {hint: "Its serial number, when two of the same are plugged in. Blank for the only one."})],
    "dmm": [F("model", "Model", "select", "owon-xdm", {options: [["owon-xdm", "OWON XDM1041 or XDM1241"], ["ut61eplus", "UNI-T UT61E+ family, on its USB cable"], ["scpi", "Another SCPI multimeter"]]}),
      F("transport", "Line", "select", "serial", {options: [["serial", "USB serial"], ["tcp", "LAN (TCP)"]], hint: "Not used by the UNI-T cable."}),
      F("port", "Serial port", "text", "", {hint: PORT_HINT, when: "serial"}), F("baudrate", "Baud rate", "number", "", {hint: "Blank for the meter's factory setting.", when: "serial"}),
      F("host", "Host", "text", "", {when: "tcp"}), F("tcp_port", "TCP port", "number", 5025, {when: "tcp"}), F("which", "Which cable", "text", "", {hint: "For two UNI-T cables. Blank for the only one."})],
    "eload": [F("model", "Kind", "select", "dl24-serial", {options: [["dl24-serial", "Atorch DL24 with a serial port"], ["dl24-usb", "Atorch DL24 without a serial port"]]}),
      F("port", "Serial port", "text", "", {hint: PORT_HINT + " For the kind that has one."}), F("which", "Which one", "text", "", {hint: "For the kind without a serial port, when two are plugged in."}),
      F("max_current", "Highest current allowed (A)", "number", 10), F("max_power", "Highest power allowed (W)", "number", 100)],
    "shelly": [F("host", "Host", "text", ""), F("http_port", "HTTP port", "number", 80), F("gen", "Generation", "select", 2, {options: [[2, "Gen2 or later (Plus, Pro)"], [1, "Gen1"]]}),
      F("index", "Switch or meter number", "number", 0), F("user", "User (Gen1)", "text", "admin")],
    "tasmota": [F("host", "Host", "text", ""), F("http_port", "HTTP port", "number", 80), F("user", "User", "text", "admin")],
    "esphome": [F("host", "Host", "text", ""), F("http_port", "HTTP port", "number", 80), F("user", "User", "text", "admin"),
      F("sensor_power", "Power sensor name", "text", "Power"), F("sensor_voltage", "Voltage sensor name", "text", "Voltage"),
      F("sensor_current", "Current sensor name", "text", "Current"), F("sensor_energy", "Energy sensor name", "text", "Energy")],
    "kasa": [F("host", "Host", "text", ""), F("tcp_port", "TCP port", "number", 9999)],
    "iotawatt": [F("host", "Host", "text", ""), F("http_port", "HTTP port", "number", 80), F("user", "User", "text", "", {hint: "Blank when the IoTaWatt has no password."}),
      F("series", "Named inputs or outputs", "lines", "", {hint: "One per line, as named in the IoTaWatt, such as Main or Solar."})],
    "nut": [F("host", "Host", "text", "127.0.0.1"), F("tcp_port", "TCP port", "number", 3493), F("ups", "UPS name", "text", "", {hint: "Blank for the first UPS NUT lists."})],
    "homeassistant": [F("base_url", "Home Assistant address", "text", "", {hint: "Such as http://192.0.2.10:8123, with no path. Read only: no service is ever called."}),
      F("entities", "Entities", "lines", "", {hint: "One per line: the entity id, a space, and a short name, such as sensor.plug_power power."})],
    "demo": [F("kind", "What to simulate", "select", "load", {options: [["load", "A workbench on a smart plug"], ["battery", "A battery running down"], ["supply", "A bench supply"], ["tester", "A USB power tester"], ["meter", "A multimeter"], ["cell", "A battery tester"]]})],
    "mqtt": [F("host", "Broker", "text", ""), F("tcp_port", "TCP port", "number", 1883), F("user", "User", "text", ""),
      F("topics", "Topics", "lines", "", {hint: "One per line: topic | JSON path | name | unit. Such as tele/plug/SENSOR | ENERGY.Power | power | W."})]
  };

  function fieldHTML(f) {
    var id = "ff-" + f.name, input;
    if (f.kind === "select") {
      input = "<select id='" + id + "' name='" + f.name + "'>" + f.options.map(function (o) {
        var v = Array.isArray(o) ? o[0] : o, t = Array.isArray(o) ? o[1] : o;
        return "<option value='" + esc(v) + "'>" + esc(t) + "</option>";
      }).join("") + "</select>";
    } else if (f.kind === "lines") {
      input = "<textarea id='" + id + "' name='" + f.name + "' rows='4'></textarea>";
    } else {
      input = "<input id='" + id + "' name='" + f.name + "' " + (f.kind === "number" ? "type='number' step='any'" : "autocomplete='off'") + ">";
    }
    return "<label data-when='" + esc(f.when || "") + "'>" + esc(f.label) + input + (f.hint ? "<span class='hint'>" + esc(f.hint) + "</span>" : "") + "</label>";
  }

  function renderTypeFields(type, cfg) {
    var fs = FIELDS[type] || [];
    if (type === "modbus" && S.meta) fs[0].options = S.meta.maps.map(function (m) { return [m.id, m.title]; });
    $("type-fields").innerHTML = "<legend>" + esc(S.meta ? S.meta.types[type] : type) + "</legend>" + fs.map(fieldHTML).join("");
    fs.forEach(function (f) {
      var el = $("ff-" + f.name), v = cfg ? cfg[f.name] : undefined;
      if (f.name.indexOf("sensor_") === 0 && cfg && cfg.sensors) v = cfg.sensors[f.name.slice(7)] || "";
      if (cfg && f.name === "address" && typeof v === "number") v = "0x" + v.toString(16);
      if (cfg && f.kind === "lines") {
        if (type === "homeassistant") v = (cfg.entities || []).map(function (e) { return e.entity_id + " " + e.key; }).join("\n");
        if (type === "mqtt") v = (cfg.topics || []).map(function (t) { return [t.topic, t.path, t.key, t.unit].join(" | "); }).join("\n");
        if (type === "iotawatt") v = (cfg.series || []).join("\n");
      }
      if (cfg && f.name === "registers") v = (cfg.registers || []).join(", ");
      el.value = v == null ? (f.def == null ? "" : f.def) : v;
    });
    var tr = $("ff-transport");
    function showWhen() {
      document.querySelectorAll("#type-fields [data-when]").forEach(function (l) { l.hidden = !!l.dataset.when && tr && l.dataset.when !== tr.value; });
    }
    if (tr) tr.addEventListener("change", showWhen);
    showWhen();
    var secret = S.meta && S.meta.secrets[type];
    $("f-secret-hint").textContent = secret ? "The password or token is not set here. Type it on the device's screen (/panel), where it is kept for this address only, or set the secret " + secret + " with DDT: it belongs to the first address it works with." : "";
    var i2c = type === "ina2xx" || type === "ads1115-ct", net = ["sunspec", "shelly", "tasmota", "esphome", "kasa", "iotawatt", "nut", "homeassistant", "mqtt"].indexOf(type) >= 0;
    $("f-interval-hint").textContent = "At least " + (i2c ? "0.2" : net ? "1" : "0.5") + " s for this type.";
  }

  function openEditor(cfg) {
    S.editing = cfg ? cfg.id : null;
    $("editor-title").textContent = cfg ? "Edit channel " + cfg.id : "Add channel";
    var form = $("channel-form");
    form.reset();
    $("f-type").value = cfg ? cfg.type : "ina2xx";
    $("f-type").disabled = !!cfg;
    $("f-id").readOnly = !!cfg;
    form.elements['id'].value = cfg ? cfg.id : "";
    form.elements['title'].value = cfg ? cfg.title : "";
    form.elements['interval'].value = cfg ? cfg.interval : "";
    form.elements['enabled'].checked = cfg ? cfg.enabled : true;
    $("form-error").hidden = true;
    renderTypeFields($("f-type").value, cfg ? cfg : null);
    $("channel-editor").hidden = false;
    $("channel-editor").scrollIntoView({block: "start"});
  }

  function collect() {
    var form = $("channel-form"), type = $("f-type").value;
    var out = {type: type, id: form.elements['id'].value.trim(), title: form.elements['title'].value.trim(), enabled: form.elements['enabled'].checked};
    if (form.elements['interval'].value !== "") out.interval = Number(form.elements['interval'].value);
    var sensors = {};
    (FIELDS[type] || []).forEach(function (f) {
      var el = $("ff-" + f.name);
      if (!el || el.closest("label").hidden) return;
      var v = el.value.trim();
      if (f.name.indexOf("sensor_") === 0) { sensors[f.name.slice(7)] = v; return; }
      if (f.kind === "lines") {
        var lines = v.split("\n").map(function (l) { return l.trim(); }).filter(Boolean);
        if (type === "homeassistant") out.entities = lines.map(function (l) { var p = l.split(/\s+/); return {entity_id: p[0], key: p[1] || ""}; });
        else if (type === "mqtt") out.topics = lines.map(function (l) { var p = l.split("|").map(function (x) { return x.trim(); }); return {topic: p[0], path: p[1] || "", key: p[2] || "", unit: p[3] || ""}; });
        else out[f.name] = lines;
        return;
      }
      if (f.name === "registers") { out.registers = v ? v.split(",").map(function (x) { return x.trim(); }).filter(Boolean) : []; return; }
      if (v === "") return;
      if (f.kind === "number" || (f.kind === "select" && /^-?[0-9.]+$/.test(v))) out[f.name] = Number(v);
      else out[f.name] = v;
    });
    if (type === "esphome") out.sensors = sensors;
    return out;
  }

  $("add-channel").addEventListener("click", function () { openEditor(null); });
  $("form-cancel").addEventListener("click", function () { $("channel-editor").hidden = true; });
  $("f-type").addEventListener("change", function () { renderTypeFields($("f-type").value, null); });
  $("channel-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    try {
      await post("/api/channels", collect());
      $("channel-editor").hidden = true;
      refresh();
    } catch (e) { $("form-error").textContent = e.message; $("form-error").hidden = false; }
  });

  // Channels table ---------------------------------------------------------------
  var TONE = {ok: "badge-success", error: "badge-danger", waiting: "badge-warning", disabled: ""};
  var WORD = {ok: "Online", error: "Failed", waiting: "Pending", disabled: "Disabled"};

  function readingsHTML(ch) {
    var keys = Object.keys(ch.values || {});
    var parts = keys.slice(0, 10).map(function (k) {
      var v = ch.values[k], series = ch.id + "." + k, alarm = S.alarms.active[series];
      var txt = v.text && v.measure === "state" ? v.text : fmt(v.value) + (v.unit ? " " + v.unit : "") + (v.text ? " (" + v.text + ")" : "");
      return "<span class='pm-val" + (alarm ? " pm-alarm" : "") + "'><span class='muted'>" + esc(k) + "</span> " + esc(txt) + "</span>";
    });
    if (keys.length > 10) parts.push("<span class='muted'>and " + (keys.length - 10) + " more</span>");
    var faults = (ch.faults || []).map(function (f) { return "<div class='pm-fault'>" + esc(f) + "</div>"; }).join("");
    var err = ch.error ? "<div class='pm-fault'>" + esc(ch.error) + "</div>" : "";
    var secret = !ch.secret || ch.secret_set !== false ? "" : "<div class='hint'>" + (ch.secret_elsewhere ? "Secret " + esc(ch.secret) + " belongs to another address and is not sent to this one. Type it for this address on the <a href='/panel?page=sources'>device's screen</a>." :
      "Secret " + esc(ch.secret) + " is not set for this address.") + "</div>";
    return "<div class='pm-vals'>" + parts.join("") + "</div>" + faults + err + secret;
  }

  function renderChannels() {
    var rows = S.channels.map(function (ch) {
      return "<tr><td><strong>" + esc(ch.title) + "</strong><div class='muted mono'>" + esc(ch.id) + "</div></td><td>" + esc(S.meta ? S.meta.types[ch.type] : ch.type) +
        "</td><td><span class='badge " + (TONE[ch.status] || "") + "'>" + (WORD[ch.status] || esc(ch.status)) + "</span></td><td>" + readingsHTML(ch) +
        "</td><td class='muted'>" + esc(ago(ch.updated)) + "</td><td class='actions-cell'><div class='actions'>" +
        "<button class='btn btn-sm' type='button' data-read='" + esc(ch.id) + "'>Read now</button>" +
        "<button class='btn btn-sm' type='button' data-edit='" + esc(ch.id) + "'>Edit</button>" +
        "<details class='confirm'><summary class='btn btn-sm btn-ghost'>Delete</summary><button class='btn btn-sm btn-danger' type='button' data-delete='" + esc(ch.id) + "'>Delete " + esc(ch.id) + "</button></details>" +
        "</div></td></tr>";
    });
    $("channel-rows").innerHTML = rows.length ? rows.join("") : "<tr><td colspan='6' class='empty'>No channels yet. Add one with Add channel.</td></tr>";
  }

  $("channel-rows").addEventListener("click", async function (ev) {
    var b = ev.target.closest("button");
    if (!b) return;
    try {
      if (b.dataset.read) { b.disabled = true; await post("/api/channels/" + encodeURIComponent(b.dataset.read) + "/read"); }
      if (b.dataset.edit) { openEditor(S.channels.find(function (c) { return c.id === b.dataset.edit; }).config); return; }
      if (b.dataset.delete) await post("/api/channels/" + encodeURIComponent(b.dataset.delete) + "/delete");
      refresh();
    } catch (e) { showErrors([e.message]); }
  });

  // Charts ---------------------------------------------------------------------
  function renderPicker() {
    var el = $("series-picker");
    if (!S.series.length) { el.innerHTML = "<span class='empty'>No series logged yet. They appear after a channel's first reading.</span>"; return; }
    el.innerHTML = S.series.map(function (s) {
      return "<label class='check'><input type='checkbox' value='" + esc(s) + "'" + (S.picked.indexOf(s) >= 0 ? " checked" : "") + "> <span class='mono'>" + esc(s) + "</span></label>";
    }).join("");
  }
  $("series-picker").addEventListener("change", function () {
    S.picked = Array.prototype.map.call(document.querySelectorAll("#series-picker input:checked"), function (i) { return i.value; }).slice(0, 12);
    localStorage.setItem("pm-series", JSON.stringify(S.picked));
    drawCharts();
    updateExport();
  });

  function token(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888"; }

  function drawOne(canvas, pts, t0, t1, limits) {
    var dpr = window.devicePixelRatio || 1, W = canvas.clientWidth || 600, H = 180;
    canvas.width = W * dpr; canvas.height = H * dpr;
    var g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    var L = 56, R = 10, T = 10, B = 22;
    var lo = Infinity, hi = -Infinity;
    pts.forEach(function (p) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); });
    if (limits) { if (limits.min != null) { lo = Math.min(lo, limits.min); hi = Math.max(hi, limits.min); } if (limits.max != null) { lo = Math.min(lo, limits.max); hi = Math.max(hi, limits.max); } }
    if (lo === Infinity) { lo = 0; hi = 1; }
    if (hi - lo < 1e-9) { lo -= 0.5; hi += 0.5; }
    var pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    var x = function (t) { return L + (t - t0) / (t1 - t0) * (W - L - R); };
    var y = function (v) { return T + (1 - (v - lo) / (hi - lo)) * (H - T - B); };
    g.font = "11px system-ui, sans-serif";
    g.strokeStyle = token("--border"); g.fillStyle = token("--muted-foreground"); g.lineWidth = 1;
    for (var i = 0; i <= 4; i++) {
      var yy = T + i * (H - T - B) / 4;
      g.beginPath(); g.moveTo(L, yy + 0.5); g.lineTo(W - R, yy + 0.5); g.stroke();
      g.textAlign = "right"; g.fillText(fmt(hi - i * (hi - lo) / 4), L - 6, yy + 4);
    }
    g.textAlign = "left"; g.fillText(when(t0), L, H - 6);
    g.textAlign = "right"; g.fillText("now", W - R, H - 6);
    if (limits) {
      g.strokeStyle = token("--destructive"); g.setLineDash([4, 4]);
      ["min", "max"].forEach(function (k) { if (limits[k] != null) { g.beginPath(); g.moveTo(L, y(limits[k])); g.lineTo(W - R, y(limits[k])); g.stroke(); } });
      g.setLineDash([]);
    }
    g.strokeStyle = token("--primary"); g.lineWidth = 2; g.beginPath();
    var gap = Math.max((t1 - t0) / 150, 30), last = null;
    pts.forEach(function (p) {
      if (last == null || p[0] - last > gap) g.moveTo(x(p[0]), y(p[1])); else g.lineTo(x(p[0]), y(p[1]));
      last = p[0];
    });
    g.stroke();
  }

  async function drawCharts() {
    var list = $("chart-list");
    if (!S.picked.length) { list.innerHTML = "<p class='empty'>No series picked. Tick one or more above.</p>"; return; }
    var q = S.picked.map(function (s) { return "series=" + encodeURIComponent(s); }).join("&");
    var d;
    try { d = await api("/api/samples?" + q + "&minutes=" + S.minutes + "&points=600"); } catch (e) { list.innerHTML = "<div class='alert alert-danger'>" + esc(e.message) + "</div>"; return; }
    var have = {};
    list.querySelectorAll("[data-series]").forEach(function (el) { have[el.dataset.series] = el; });
    var order = [];
    S.picked.forEach(function (s) {
      var box = have[s];
      if (!box) {
        box = document.createElement("div");
        box.className = "pm-chart"; box.dataset.series = s;
        box.innerHTML = "<div class='pm-chart-head'><strong class='mono'></strong><span class='muted pm-stats'></span></div><canvas role='img'></canvas>";
        box.querySelector("strong").textContent = s;
        box.querySelector("canvas").setAttribute("aria-label", "Chart of " + s);
      }
      order.push(box);
      var pts = d.samples[s] || [];
      drawOne(box.querySelector("canvas"), pts, d.since, d.until, S.alarms.limits[s]);
      var vals = pts.map(function (p) { return p[1]; });
      var stats = vals.length ? "low " + fmt(Math.min.apply(null, vals)) + ", average " + fmt(vals.reduce(function (a, b) { return a + b; }, 0) / vals.length) + ", high " + fmt(Math.max.apply(null, vals)) : "no samples in this range";
      box.querySelector(".pm-stats").textContent = stats;
      if (/(^|[.-])power$/.test(s) && vals.length > 1) {
        api("/api/energy?series=" + encodeURIComponent(s) + "&minutes=" + S.minutes).then(function (e) {
          box.querySelector(".pm-stats").textContent = stats + "; energy " + fmt(e.wh) + " Wh";
        }).catch(function () {});
      }
    });
    list.innerHTML = "";
    order.forEach(function (b) { list.appendChild(b); });
  }

  document.querySelectorAll("#range button").forEach(function (b) {
    b.setAttribute("aria-pressed", String(Number(b.dataset.min) === S.minutes));
    b.addEventListener("click", function () {
      S.minutes = Number(b.dataset.min);
      localStorage.setItem("pm-range", String(S.minutes));
      document.querySelectorAll("#range button").forEach(function (o) { o.setAttribute("aria-pressed", String(o === b)); });
      drawCharts(); updateExport();
    });
  });
  window.addEventListener("resize", function () { drawCharts(); });

  function updateExport() {
    var q = S.picked.map(function (s) { return "series=" + encodeURIComponent(s); }).join("&");
    var a = $("csv-samples");
    a.href = q ? "/api/export.csv?" + q + "&minutes=" + S.minutes : "#";
    a.setAttribute("aria-disabled", String(!q));
    $("csv-events").href = "/api/events.csv?minutes=" + S.minutes;
  }

  // Alarms ---------------------------------------------------------------------
  function currentValue(series) {
    var dot = series.indexOf("."), ch = S.channels.find(function (c) { return c.id === series.slice(0, dot); });
    var v = ch && ch.values[series.slice(dot + 1)];
    return v ? v.value : null;
  }
  function renderAlarms() {
    var names = S.series.slice();
    Object.keys(S.alarms.limits).forEach(function (s) { if (names.indexOf(s) < 0) names.push(s); });
    var body = $("alarm-rows");
    if (document.activeElement && body.contains(document.activeElement)) return;  // do not redraw under the cursor
    body.innerHTML = names.length ? names.map(function (s) {
      var lim = S.alarms.limits[s] || {}, act = S.alarms.active[s];
      return "<tr" + (act ? " class='pm-alarm-row'" : "") + "><td class='mono'>" + esc(s) + "</td><td class='num'>" + fmt(currentValue(s)) +
        "</td><td class='num'><input class='pm-num' type='number' step='any' data-s='" + esc(s) + "' data-k='min' value='" + (lim.min == null ? "" : lim.min) + "' aria-label='Low limit for " + esc(s) + "'></td>" +
        "<td class='num'><input class='pm-num' type='number' step='any' data-s='" + esc(s) + "' data-k='max' value='" + (lim.max == null ? "" : lim.max) + "' aria-label='High limit for " + esc(s) + "'></td><td>" +
        (act ? "<span class='badge badge-danger'>Alarm</span> <span class='muted'>" + esc(act.side) + " " + fmt(act.limit) + " since " + esc(when(act.since)) + "</span>" : (lim.min != null || lim.max != null) ? "<span class='badge badge-success'>Normal</span>" : "<span class='muted'>No limits</span>") +
        "</td></tr>";
    }).join("") : "<tr><td colspan='5' class='empty'>No series logged yet.</td></tr>";
  }
  $("alarms-save").addEventListener("click", async function () {
    var out = {};
    document.querySelectorAll("#alarm-rows input").forEach(function (i) {
      if (i.value === "") return;
      out[i.dataset.s] = out[i.dataset.s] || {};
      out[i.dataset.s][i.dataset.k] = Number(i.value);
    });
    try { var r = await post("/api/alarms", {alarms: out}); S.alarms.limits = r.alarms; $("alarms-note").textContent = "Saved."; document.activeElement.blur(); renderAlarms(); drawCharts(); }
    catch (e) { $("alarms-note").textContent = e.message; }
  });

  var EVENT = {"alarm": "Alarm", "alarm-cleared": "Alarm cleared", "fault": "Fault", "fault-cleared": "Fault cleared", "error": "Failed", "recovered": "Answering again", "write": "Write", "write-refused": "Write refused"};
  function eventDetail(e) {
    var d = e.data || {};
    if (e.kind === "alarm") return d.side + " " + fmt(d.limit) + ": " + fmt(d.value);
    if (e.kind === "alarm-cleared") return "now " + fmt(d.value);
    if (e.kind === "fault" || e.kind === "fault-cleared") return d.fault;
    if (e.kind === "error") return d.error;
    if (e.kind === "write" || e.kind === "write-refused") return (S.meta ? S.meta.ops[d.op] : d.op) + (d.value != null ? " " + d.value : "") + ": " + (d.message || d.error || "") + (d.by ? " (" + d.by + ")" : "");
    return JSON.stringify(d).slice(0, 160);
  }
  async function refreshEvents() {
    try {
      var d = await api("/api/events?since_id=" + S.lastEvent + "&limit=200");
      if (d.events.length) { S.lastEvent = d.events[d.events.length - 1].id; S.events = S.events.concat(d.events).slice(-60); }
    } catch (e) { return; }
    $("event-rows").innerHTML = S.events.length ? S.events.slice().reverse().map(function (e) {
      var bad = e.kind === "alarm" || e.kind === "fault" || e.kind === "error" || e.kind === "write-refused";
      return "<tr><td>" + esc(when(e.ts)) + "</td><td class='mono'>" + esc(e.source) + "</td><td><span class='badge" + (bad ? " badge-danger" : "") + "'>" + esc(EVENT[e.kind] || e.kind) + "</span></td><td>" + esc(eventDetail(e)) + "</td></tr>";
    }).join("") : "<tr><td colspan='4' class='empty'>No events yet.</td></tr>";
  }

  // Supplies -------------------------------------------------------------------
  function sv(ch, a, b) { var v = ch.values[a] || ch.values[b]; return v ? v.value : null; }
  function renderSupplies() {
    var list = S.channels.filter(function (c) { return c.supply; });
    var el = $("supply-list");
    if (document.activeElement && el.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
    if (!list.length) { el.innerHTML = "<p class='empty'>No supply channels. Add a Riden, DPS, Korad or Owon supply as a channel.</p>"; return; }
    var off = !S.writes.on, dis = off ? " disabled" : "";
    el.innerHTML = "<div class='table-wrap'><table class='table'><thead><tr><th>Supply</th><th>Output</th><th class='num'>Measured</th><th class='num'>Setpoints</th><th>Controls</th></tr></thead><tbody>" +
      list.map(function (ch) {
        var on = sv(ch, "output_enable", "output");
        return "<tr><td><strong>" + esc(ch.title) + "</strong><div class='muted mono'>" + esc(ch.id) + "</div></td><td>" +
          (on == null ? "<span class='badge'>Unknown</span>" : on ? "<span class='badge badge-warning'>On</span>" : "<span class='badge'>Off</span>") +
          "</td><td class='num'>" + fmt(sv(ch, "voltage")) + " V<br>" + fmt(sv(ch, "current")) + " A</td><td class='num'>" + fmt(sv(ch, "voltage_set", "voltage-setpoint")) + " V<br>" + fmt(sv(ch, "current_set", "current-setpoint")) + " A</td>" +
          "<td><div class='pm-controls'>" +
          "<label>Voltage (V)<input class='pm-num' type='number' step='0.01' min='0' data-v='" + esc(ch.id) + "'" + dis + "></label><button class='btn btn-sm' type='button' data-op='set_voltage' data-ch='" + esc(ch.id) + "'" + dis + ">Set voltage</button>" +
          "<label>Current limit (A)<input class='pm-num' type='number' step='0.001' min='0' data-i='" + esc(ch.id) + "'" + dis + "></label><button class='btn btn-sm' type='button' data-op='set_current' data-ch='" + esc(ch.id) + "'" + dis + ">Set current limit</button>" +
          "<button class='btn btn-sm' type='button' data-op='output_on' data-ch='" + esc(ch.id) + "'" + dis + ">Output on</button>" +
          "<button class='btn btn-sm btn-danger' type='button' data-op='output_off' data-ch='" + esc(ch.id) + "'" + dis + ">Output off</button>" +
          "</div></td></tr>";
      }).join("") + "</tbody></table></div>" + (off ? "<p class='hint'>Read only: writes are off for this tool on this device (see Writes).</p>" : "");
  }

  $("supply-list").addEventListener("click", async function (ev) {
    var b = ev.target.closest("button[data-op]");
    if (!b) return;
    var cid = b.dataset.ch, op = b.dataset.op, action = {channel: cid, op: op, value: null};
    if (op === "set_voltage" || op === "set_current") {
      var input = document.querySelector("[data-" + (op === "set_voltage" ? "v" : "i") + "='" + CSS.escape(cid) + "']");
      if (!input || input.value === "" || !isFinite(Number(input.value))) { $("supply-result").textContent = "Enter a number first."; return; }
      action.value = Number(input.value);
    }
    $("supply-result").textContent = "";
    try {
      var p = await post("/api/write/prepare", {action: action});
      if (!p.confirm) { finishWrite(await post("/api/write/commit", {token: null, action: action})); return; }
      S.pending = {token: p.token, action: action};
      $("confirm-text").textContent = p.summary + " This confirmation is good for one minute.";
      $("confirm-box").hidden = false;
      $("confirm-yes").focus();
    } catch (e) { $("supply-result").textContent = e.message; }
  });
  $("confirm-no").addEventListener("click", function () { S.pending = null; $("confirm-box").hidden = true; $("supply-result").textContent = "Nothing was sent."; });
  $("confirm-yes").addEventListener("click", async function () {
    var p = S.pending; S.pending = null; $("confirm-box").hidden = true;
    if (!p) return;
    try { finishWrite(await post("/api/write/commit", p)); } catch (e) { $("supply-result").textContent = e.message; }
  });
  function finishWrite(r) {
    $("supply-result").textContent = (r.ok ? "" : "Check the supply: ") + r.message;
    refresh();
  }

  // Register maps, adapters, writes ------------------------------------------------
  async function loadStatic() {
    try {
      S.meta = await api("/api/meta");
      $("f-type").innerHTML = Object.keys(S.meta.types).map(function (k) { return "<option value='" + esc(k) + "'>" + esc(S.meta.types[k]) + "</option>"; }).join("");
    } catch (e) { showErrors([e.message]); }
    try {
      var m = await api("/api/maps");
      $("map-rows").innerHTML = m.maps.length ? m.maps.map(function (x) {
        return "<tr><td><strong>" + esc(x.title) + "</strong><div class='muted mono'>" + esc(x.id) + "</div>" +
          "<details><summary class='muted'>Notes and registers</summary><p class='pm-note'>" + esc(x.notes) + "</p><p class='muted'>" +
          x.registers.map(function (r) { return esc(r.name) + " (" + esc(r.table) + " " + r.address + (r.access === "rw" ? ", writable" : "") + ")"; }).join(", ") + "</p></details></td><td>" + esc(x.kind) +
          "</td><td>" + esc(x.transport === "tcp" ? "Modbus TCP" : "Modbus RTU") + (x.defaults.baudrate ? "<div class='muted'>" + x.defaults.baudrate + " baud</div>" : "") + "</td><td>" +
          (x.verified ? "<span class='badge badge-success'>Verified</span>" : "<span class='badge badge-warning'>Not verified</span>") + "</td><td>" + x.sources.map(esc).join("<br>") + "</td></tr>";
      }).join("") : "<tr><td colspan='5' class='empty'>No register maps found.</td></tr>";
    } catch (e) { $("map-rows").innerHTML = "<tr><td colspan='5'>" + esc(e.message) + "</td></tr>"; }
    try {
      var a = await api("/api/adapters");
      $("adapters-hint").textContent = "What to connect for each source type on this tester: " + (a.tester.model || "a Linux PC") + " (" + a.tester.id + ").";
      $("adapter-rows").innerHTML = a.hints.map(function (h) {
        return "<tr><td><strong>" + esc(h.title) + "</strong>" + (h.notes ? "<div class='hint'>" + esc(h.notes) + "</div>" : "") + "</td><td>" +
          (h.adapters.length ? h.adapters.map(function (x) { return (x.onboard ? "<span class='badge'>Onboard</span> " : "") + esc(x.title) + (x.usb ? " <span class='muted mono'>" + esc(x.usb) + "</span>" : ""); }).join("<br>") : "<span class='muted'>None for this tester</span>") +
          "</td><td>" + (h.devices.length ? h.devices.map(function (x) { return esc(x.title); }).join("<br>") : "<span class='muted'>-</span>") + "</td></tr>";
      }).join("");
    } catch (e) { $("adapter-rows").innerHTML = "<tr><td colspan='3'>" + esc(e.message) + "</td></tr>"; }
  }

  function renderWrites() {
    var w = S.writes, text = w.on ? "Writes on" : "Read only";
    [$("writes-badge"), $("writes-state")].forEach(function (b) { b.textContent = text; b.className = "badge" + (w.on ? " badge-warning" : ""); });
    $("writes-facts").innerHTML = w.on ? "<dt>Since</dt><dd>" + esc(w.since || "-") + "</dd><dt>By</dt><dd>" + esc(w.by || "-") + "</dd>" : "<dt>State</dt><dd>Read only. Nothing is written to any device.</dd>";
  }

  // Refresh --------------------------------------------------------------------
  async function refresh() {
    var s;
    try { s = await api("/api/state"); } catch (e) { showErrors([e.message]); return; }
    S.channels = s.channels; S.writes = s.writes; S.alarms = s.alarms;
    $("version").textContent = "v" + s.version;
    $("tester").textContent = s.tester.model || "";
    showErrors(s.problems || []);
    renderChannels(); renderWrites(); renderSupplies(); renderAlarms();
  }
  async function refreshSeries() {
    try { S.series = (await api("/api/series")).series; } catch (e) { return; }
    S.picked = S.picked.filter(function (p) { return S.series.indexOf(p) >= 0; });
    if (!document.activeElement || !$("series-picker").contains(document.activeElement)) renderPicker();
    renderAlarms();
  }

  loadStatic().then(function () { refresh(); refreshSeries().then(function () { drawCharts(); updateExport(); }); refreshEvents(); });
  setInterval(refresh, 3000);
  setInterval(refreshEvents, 5000);
  setInterval(function () { refreshSeries(); drawCharts(); }, 15000);
})();
