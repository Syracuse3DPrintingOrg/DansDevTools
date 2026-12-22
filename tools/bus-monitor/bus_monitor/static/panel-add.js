/* Add Source, and changing one: from what is plugged in or from the kind of thing it is, with only the
   questions that kind needs, and a look at what it hears before anything is saved.

   Sources that only listen are tried out by themselves as soon as the settings make sense. Those that ask
   a device for its values send a read, so they wait for Try It. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;

  var KINDS = [
    { id: 'modbus', label: 'Modbus Device', note: 'Energy meters, inverters, PLCs', icon: 'gauge', serial: true },
    { id: 'can', label: 'CAN Bus', note: 'Cars, trucks, machines', icon: 'car' },
    { id: 'gps', label: 'GPS', note: 'And other NMEA 0183', icon: 'satellite', serial: true },
    { id: 'mqtt', label: 'MQTT Broker', note: 'Smart home messages', icon: 'cloud' },
    { id: 'text', label: 'Board That Prints Text', note: 'Arduino, ESP32, consoles', icon: 'terminal', serial: true },
    { id: 'solar', label: 'Victron Charger', note: 'Its VE.Direct port', icon: 'sun', serial: true },
    { id: 'wired', label: 'Sensor on This Device', note: 'I2C, SPI or 1-Wire', icon: 'chip' },
    { id: 'net', label: 'Network Stream', note: 'TCP or UDP', icon: 'network' },
    { id: 'dmx', label: 'DMX Lighting', note: 'Channel levels', icon: 'layers', serial: true },
    { id: 'sdi12', label: 'SDI-12 Sensor', note: 'Soil and weather', icon: 'drop', serial: true },
    { id: 'frames', label: 'Custom Frames', note: 'By a frame definition', icon: 'file', serial: true },
    { id: 'raw', label: 'Raw Bytes', note: 'As they come', icon: 'list', serial: true }];
  function kindOf(c) {
    if (/^modbus/.test(c.type)) return 'modbus';
    if (c.type === 'serial') return { nmea: 'gps', vedirect: 'solar', lines: 'text', dmx: 'dmx', sdi12: 'sdi12' }[c.decoder] || (/^custom:/.test(c.decoder) ? 'frames' : 'raw');
    if (/^(tcp|udp)/.test(c.type)) return 'net';
    if (/^(i2c|spi|one-wire)$/.test(c.type)) return 'wired';
    return c.type;
  }
  function kind(id) { return KINDS.filter(function (k) { return k.id === id; })[0]; }

  // ---------- Fields ----------

  var BAUDS = [1200, 2400, 4800, 9600, 14400, 19200, 38400, 57600, 115200, 230400, 250000, 460800, 500000, 921600, 1000000];
  function bauds(now) { return (BAUDS.indexOf(now) < 0 && now ? BAUDS.concat(now).sort(function (a, b) { return a - b; }) : BAUDS).map(function (b) { return { value: b, label: String(b) }; }); }
  var PARITY = [{ value: 'N', label: 'None' }, { value: 'E', label: 'Even' }, { value: 'O', label: 'Odd' }];
  function maps(none) {
    return [{ value: '', label: none, note: 'Its registers show by number' }].concat(Object.keys(BM.meta.maps).map(function (id) { return { value: id, label: BM.meta.maps[id].title }; })
      .sort(function (a, b) { return a.label < b.label ? -1 : 1; }));
  }
  function decoders(custom) {
    return Object.keys(BM.meta.decoders.stream).filter(function (d) { return /^custom:/.test(d) === !!custom || custom === undefined; }).map(function (d) { return { value: d, label: BM.decoderName(d) }; });
  }
  function ports(found) {
    return found.serial.map(function (p) { return { value: p.path, label: p.title, note: p.device.replace('/dev/', '') + (p.used_by ? ', used by ' + p.used_by : p.held_by ? ', in use by ' + p.held_by : p.serial ? ', ' + p.serial : '') }; });
  }
  var HOST = /^[A-Za-z0-9.:-]+$/;
  function yes(v) { return function (x) { return x[v]; }; }

  // One entry for each kind: fields(cfg, found) draws the form, cfg(values) makes the settings.
  var line = function (c, f, baud, extra) {
    return [Object.assign({ id: 'port', label: 'Adapter', type: 'select', options: ports(f), value: c.port || (freePort(f) || {}).path, required: true, placeholder: f.serial.length ? 'Choose' : 'None plugged in', missing: 'Plug an adapter in, then choose it here.' }, extra || {}),
      { id: 'baud', label: 'Baud Rate', type: 'select', options: bauds(c.baud || baud), value: c.baud || baud, when: extra && extra.when }];
  };
  function freePort(f) { return f.serial.filter(function (p) { return p.usb && !p.used_by && !p.held_by; })[0] || null; }
  function more(list) { return [{ id: 'more', label: 'More Settings', type: 'switch', value: false }].concat(list.map(function (x) { var w = x.when; x.when = function (v) { return v.more && (!w || w(v)); }; return x; })); }
  function frame(c) {
    return [{ id: 'bytesize', label: 'Data Bits', type: 'segment', options: [{ value: 7, label: '7' }, { value: 8, label: '8' }], value: c.bytesize || 8 },
      { id: 'stopbits', label: 'Stop Bits', type: 'segment', options: [{ value: 1, label: '1' }, { value: 2, label: '2' }], value: c.stopbits || 1 }];
  }
  function keepRaw(c) { return { id: 'capture', label: 'Keep a Raw Recording', help: 'Every byte in a file, to look at again with another decoder. Library lists them.', type: 'switch', value: !!c.capture }; }
  function serialCfg(v, decoder, o) {
    return Object.assign({ type: 'serial', port: v.port, baud: v.baud, parity: v.parity || 'N', bytesize: v.bytesize || 8, stopbits: v.stopbits || 1, capture: !!v.capture, decoder: decoder }, o);
  }

  var F = {
    modbus: {
      name: 'Modbus Device', adapters: 'modbus-rtu',
      fields: function (c, f) {
        var serial = c.type ? c.type !== 'modbus-tcp' : !!f.serial.length, asks = function (v) { return v.link === 'net' || v.role === 'ask'; }, wire = function (v) { return v.link === 'wire'; };
        return [
          { id: 'link', label: 'Connected By', type: 'segment', value: serial ? 'wire' : 'net', options: [{ value: 'wire', label: 'Two Wires (RS-485)' }, { value: 'net', label: 'Network' }] },
          { id: 'role', label: 'How to Read It', help: 'If a controller already asks this device for its values, only listen: two that ask on one line disturb each other.', type: 'segment', when: wire,
            value: c.type === 'modbus-sniff' ? 'listen' : 'ask', options: [{ value: 'ask', label: 'Ask It' }, { value: 'listen', label: 'Only Listen' }] },
          { id: 'host', label: 'Its Address', value: c.host, placeholder: '192.0.2.10', required: true, pattern: HOST, says: 'An address such as 192.0.2.10, or a name.', when: function (v) { return v.link === 'net'; } },
          { id: 'map', label: 'Which Device', type: 'select', options: maps('Not Listed'), value: c.map || '', when: asks },
          { id: 'unit', label: 'Unit Number', help: 'Its address on the bus. New devices are usually 1.', type: 'number', min: 1, max: 247, required: true, value: c.unit || 1, when: asks }]
          .concat(line(c, f, 9600, { when: wire }), [
            { id: 'parity', label: 'Parity', type: 'segment', options: PARITY, value: c.parity || 'N', when: wire },
            { id: 'table', label: 'Read', type: 'select', value: c.table || 'holding', when: function (v) { return asks(v) && !v.map; }, options: [{ value: 'holding', label: 'Holding Registers', note: 'Function 3, settings and often readings' }, { value: 'input', label: 'Input Registers', note: 'Function 4, readings' }, { value: 'coil', label: 'Coils', note: 'Function 1, outputs' }, { value: 'discrete', label: 'Discrete Inputs', note: 'Function 2, inputs' }] },
            { id: 'address', label: 'First Register', help: 'Counted from 0. Where a manual says 40001, this is 0.', type: 'number', min: 0, max: 65535, required: true, value: c.address || 0, when: function (v) { return asks(v) && !v.map; } },
            { id: 'count', label: 'How Many', type: 'number', min: 1, max: 120, required: true, value: c.count || 10, when: function (v) { return asks(v) && !v.map; } },
            { id: 'interval', label: 'Ask Every', type: 'number', unit: 's', min: 0.2, max: 3600, digits: 1, required: true, value: c.interval || 2, when: asks }],
          more([Object.assign(frame(c)[0], { when: wire }), Object.assign(frame(c)[1], { when: wire }),
            { id: 'tcp_port', label: 'Port', type: 'number', min: 1, max: 65535, required: true, value: c.tcp_port || 502, when: function (v) { return v.link === 'net'; } },
            { id: 'timeout', label: 'Wait for an Answer', type: 'number', unit: 's', min: 0.05, max: 10, digits: 2, required: true, value: c.timeout || 1, when: asks },
            Object.assign(keepRaw(c), { when: function (v) { return v.link === 'wire' && v.role === 'listen'; } })]));
      },
      cfg: function (v, c) {
        var ask = { unit: v.unit, map: v.map, table: v.table, address: v.address, count: v.count, interval: v.interval, timeout: v.timeout };
        if (v.link === 'net') return Object.assign({ type: 'modbus-tcp', host: v.host, tcp_port: v.tcp_port }, ask);
        var wire = { port: v.port, baud: v.baud, parity: v.parity, bytesize: v.bytesize, stopbits: v.stopbits };
        if (v.role === 'listen') return Object.assign({ type: 'modbus-sniff', capture: v.capture, unit_maps: c.unit_maps || {} }, wire);
        return Object.assign({ type: 'modbus-rtu', inter_frame_ms: c.inter_frame_ms == null ? 20 : c.inter_frame_ms }, wire, ask);
      }
    },
    gps: {
      name: 'GPS', adapters: 'serial',
      fields: function (c, f) {
        return [{ id: 'link', label: 'Connected By', type: 'segment', value: c.type === 'tcp-client' || !f.serial.length ? 'net' : 'wire', options: [{ value: 'wire', label: 'USB or Serial' }, { value: 'net', label: 'Network' }] },
          { id: 'host', label: 'Its Address', value: c.host, placeholder: '192.0.2.10', required: true, pattern: HOST, says: 'An address such as 192.0.2.10, or a name.', when: function (v) { return v.link === 'net'; } },
          { id: 'tcp_port', label: 'Port', type: 'number', min: 1, max: 65535, required: true, value: c.tcp_port || 10110, when: function (v) { return v.link === 'net'; } }]
          .concat(line(c, f, 9600, { when: function (v) { return v.link === 'wire'; } }));
      },
      cfg: function (v) { return v.link === 'net' ? { type: 'tcp-client', host: v.host, tcp_port: v.tcp_port, decoder: 'nmea' } : serialCfg(v, 'nmea'); }
    },
    can: {
      name: 'CAN Bus', adapters: 'can',
      fields: function (c, f) {
        var names = f.can.map(function (x) { return { value: x.name, label: x.name, note: (x.state === 'up' ? 'Switched on' : 'Switched off') + (x.used_by ? ', used by ' + x.used_by : '') }; });
        if (c.interface && !names.some(function (n) { return n.value === c.interface; })) names.push({ value: c.interface, label: c.interface, note: 'Not plugged in' });
        var rates = BM.meta.schema.can.fields.filter(function (x) { return x.name === 'bitrate'; })[0].options, says = { 0: 'As It Is Set', 33333: 'GM single wire', 125000: 'Older cars, CANopen', 250000: 'Trucks, farm machines, boats', 500000: 'Most cars, newer trucks', 1000000: 'Robots, drives' };
        return [{ id: 'interface', label: 'Adapter', type: 'select', options: names, value: c.interface || (f.can[0] || {}).name, required: true, placeholder: 'None plugged in', missing: 'Plug a CAN adapter in, then choose it here.' },
          { id: 'decoder', label: 'What Is It', type: 'select', value: c.decoder || 'can-raw', options: [{ value: 'obd2', label: 'A Car', note: 'What a scan tool asks and the car answers (OBD-II)' }, { value: 'j1939', label: 'A Truck or Heavy Machine', note: 'SAE J1939' },
            { value: 'canopen', label: 'An Industrial Machine', note: 'CANopen' }, { value: 'can-raw', label: 'I Do Not Know', note: 'Every frame as it is' }] },
          { id: 'bitrate', label: 'Bitrate', help: f.can_switch ? 'The interface is switched on at this speed, listening only.' : 'This tool may not switch the interface on here, so it uses it as it is.', type: 'select', value: c.bitrate == null ? (f.can_switch ? 500000 : 0) : c.bitrate,
            options: rates.slice().reverse().filter(function (r) { return r === 0 || f.can_switch; }).map(function (r) { return { value: r, label: r ? r / 1000 + ' kbit/s' : says[0], note: r ? says[r] : 'Someone else has switched it on' }; }) }]
          .concat(more([{ id: 'listen_only', label: 'Listen Only', help: 'On, this tool cannot disturb the bus. Off, it acknowledges frames and can send, which needs sending to be allowed.', type: 'switch', value: c.listen_only !== false },
            { id: 'fd', label: 'CAN FD', type: 'switch', value: !!c.fd }]));
      },
      cfg: function (v) { return { type: 'can', interface: v.interface, decoder: v.decoder, bitrate: v.bitrate, listen_only: v.listen_only, fd: v.fd }; }
    },
    mqtt: {
      name: 'MQTT Broker',
      fields: function (c) {
        return [{ id: 'host', label: 'Broker', value: c.host, placeholder: '192.0.2.5', required: true, pattern: HOST, says: 'An address such as 192.0.2.5, or a name.' },
          { id: 'topic', label: 'Topic', help: '# is everything. A + stands for one level, as in home/+/temperature.', value: c.topic || '#', required: true },
          { id: 'username', label: 'User Name', help: 'Leave it empty if the broker asks for none.', value: c.username || '' },
          { id: 'password', label: 'Password', type: 'password', placeholder: c.id ? 'As it was' : '' },
          { id: 'decoder', label: 'Messages Are', type: 'segment', value: c.decoder || 'text', options: [{ value: 'text', label: 'Text' }, { value: 'json', label: 'JSON' }, { value: 'raw', label: 'Bytes' }] }]
          .concat(more([{ id: 'tcp_port', label: 'Port', type: 'number', min: 1, max: 65535, required: true, value: c.tcp_port || 1883 }, { id: 'tls', label: 'Secure Connection (TLS)', help: 'Usually on port 8883.', type: 'switch', value: !!c.tls }]));
      },
      cfg: function (v) {
        var o = { type: 'mqtt', host: v.host, topic: v.topic, username: v.username, decoder: v.decoder, tcp_port: v.tcp_port, tls: v.tls };
        if (v.password) o.password = v.password;
        return o;
      }
    },
    text: { name: 'Board', adapters: 'serial', fields: function (c, f) { return line(c, f, 115200).concat(more([{ id: 'parity', label: 'Parity', type: 'segment', options: PARITY, value: c.parity || 'N' }].concat(frame(c), keepRaw(c)))); }, cfg: function (v) { return serialCfg(v, 'lines'); } },
    solar: { name: 'Solar Charger', adapters: 'serial', fields: function (c, f) { return [line(c, f, 19200)[0], { type: 'note', label: 'VE.Direct ports are always 19200 baud, so there is nothing more to set.' }]; }, cfg: function (v) { return serialCfg(v, 'vedirect', { baud: 19200 }); } },
    dmx: { name: 'Lighting', adapters: 'serial', fields: function (c, f) { return [line(c, f, 250000)[0], { type: 'note', label: 'DMX512 is always 250000 baud with two stop bits, so there is nothing more to set.' }]; }, cfg: function (v) { return serialCfg(v, 'dmx', { baud: 250000, stopbits: 2 }); } },
    sdi12: { name: 'SDI-12 Sensors', adapters: 'serial', fields: function (c, f) { return [line(c, f, 1200)[0], { type: 'note', label: 'SDI-12 is always 1200 baud, 7 bits, even parity. It needs an adapter that turns its single 5 V wire into serial.' }]; }, cfg: function (v) { return serialCfg(v, 'sdi12', { baud: 1200, bytesize: 7, parity: 'E' }); } },
    frames: {
      name: 'Device', adapters: 'serial',
      fields: function (c, f) {
        var defs = decoders(true);
        return [{ id: 'def', label: 'Frame Definition', type: 'select', options: defs, value: /^custom:/.test(c.decoder || '') ? c.decoder : (defs[0] || {}).value, required: true }].concat(line(c, f, 115200),
          [{ id: 'parity', label: 'Parity', type: 'segment', options: PARITY, value: c.parity || 'N' }], more(frame(c).concat(keepRaw(c))));
      },
      cfg: function (v) { return serialCfg(v, v.def); }
    },
    raw: {
      name: 'Serial Port', adapters: 'serial',
      fields: function (c, f) {
        return line(c, f, 9600).concat([{ id: 'parity', label: 'Parity', type: 'segment', options: PARITY, value: c.parity || 'N' }], more(frame(c).concat([
          { id: 'idle_ms', label: 'Gap That Ends a Frame', help: 'Quiet on the line for this long starts a new line in the list.', type: 'number', unit: 'ms', min: 0, max: 2000, required: true, value: c.idle_ms == null ? 20 : c.idle_ms }, keepRaw(c)])));
      },
      cfg: function (v) { return serialCfg(v, 'raw', { idle_ms: v.idle_ms }); }
    },
    net: {
      name: 'Network Stream',
      fields: function (c) {
        var out = function (v) { return v.how === 'tcp-client'; };
        return [{ id: 'how', label: 'Who Calls Whom', type: 'select', value: c.type || 'tcp-client', options: [{ value: 'tcp-client', label: 'This Tool Connects to It', note: 'TCP, such as a serial server or gateway' }, { value: 'tcp-server', label: 'It Connects to This Tool', note: 'TCP, waiting on a port' }, { value: 'udp', label: 'It Sends UDP to This Tool', note: 'Datagrams to a port' }] },
          { id: 'host', label: 'Its Address', value: c.host, placeholder: '192.0.2.10', required: true, pattern: HOST, says: 'An address such as 192.0.2.10, or a name.', when: out },
          { id: 'tcp_port', label: 'Port', type: 'number', min: 1, max: 65535, required: true, value: c.tcp_port || 4001 },
          { id: 'decoder', label: 'What It Carries', type: 'select', options: decoders(), value: c.decoder || 'raw' }]
          .concat(more([Object.assign(keepRaw(c), {})]));
      },
      cfg: function (v, c) {
        var o = { type: v.how, tcp_port: v.tcp_port, decoder: v.decoder, capture: v.capture };
        if (v.how === 'tcp-client') o.host = v.host; else o.bind = c.bind || '0.0.0.0';
        if (v.how !== 'udp') o.unit_maps = c.unit_maps || {};
        return o;
      }
    },
    wired: {
      name: 'Sensor',
      fields: function (c, f) {
        var how = c.type === 'i2c' ? (c.mode === 'poll' ? 'poll' : 'scan') : c.type || (f.i2c.length ? 'scan' : f.one_wire.length ? 'one-wire' : f.spi.length ? 'spi' : 'scan');
        var i2c = function (v) { return v.how === 'scan' || v.how === 'poll'; }, poll = function (v) { return v.how === 'poll'; }, spi = function (v) { return v.how === 'spi'; }, regs = function (v) { return poll(v) || spi(v); };
        var hex = /^(0x)?[0-9a-fA-F]{1,2}$/, says = 'Two hex digits, such as 48.';
        return [{ id: 'how', label: 'What to Read', type: 'select', value: how, options: [{ value: 'scan', label: 'See What Is on the I2C Bus', note: f.i2c.length ? 'Lists the addresses that answer' : 'I2C is switched off on this device' },
            { value: 'poll', label: 'Read an I2C Device', note: 'One block of its registers' }, { value: 'one-wire', label: 'Read 1-Wire Thermometers', note: f.one_wire.length ? BM.count(f.one_wire.length, 'sensor') + ' found' : 'None found' },
            { value: 'spi', label: 'Read an SPI Device', note: f.spi.length ? 'One block of its registers' : 'SPI is switched off on this device' }] },
          { id: 'bus', label: 'Bus', type: 'select', options: (f.i2c.length ? f.i2c : ['/dev/i2c-1']).map(function (b) { return { value: b, label: b.replace('/dev/', ''), note: /-1$/.test(b) ? 'The pins on the header (3 and 5)' : 'Inside the device: its display, camera or HDMI' }; }), value: c.bus || f.i2c[0] || '/dev/i2c-1', when: i2c },
          { id: 'device', label: 'Device', type: 'select', options: (f.spi.length ? f.spi : ['/dev/spidev0.0']).map(function (b) { return { value: b, label: b.replace('/dev/', '') }; }), value: c.device || f.spi[0] || '/dev/spidev0.0', when: spi },
          { id: 'addr', label: 'Address', help: 'In hex. See What Is on the I2C Bus finds it.', value: c.i2c_address ? c.i2c_address.toString(16).toUpperCase() : '48', required: true, pattern: hex, says: says, when: poll },
          { id: 'reg', label: 'First Register', help: 'In hex.', value: (c.register || 0).toString(16).toUpperCase().padStart(2, '0'), required: true, pattern: hex, says: says, when: regs },
          { id: 'count', label: 'Bytes', type: 'number', min: 1, max: 32, required: true, value: c.count || 2, when: regs },
          { id: 'interval', label: 'Read Every', type: 'number', unit: 's', min: 0.2, max: 3600, digits: 1, required: true, value: c.interval || (how === 'one-wire' ? 10 : 2), when: function (v) { return v.how !== 'scan'; } }]
          .concat(more([{ id: 'spi_mode', label: 'SPI Mode', type: 'segment', options: [0, 1, 2, 3].map(function (m) { return { value: m, label: String(m) }; }), value: c.spi_mode || 0, when: spi },
            { id: 'speed', label: 'Clock', type: 'select', options: [100000, 500000, 1000000, 4000000, 8000000].map(function (s) { return { value: s, label: T.fmt.si(s, 'Hz') }; }), value: c.speed || 1000000, when: spi },
            { id: 'include_reserved', label: 'Try Every Address', help: 'Some parts at 0x30 to 0x37 and 0x50 to 0x5F react to being read.', type: 'switch', value: !!c.include_reserved, when: function (v) { return v.how === 'scan'; } }]));
      },
      cfg: function (v, c) {
        var hex = function (s) { return '0x' + String(s).replace(/^0x/i, ''); };
        if (v.how === 'one-wire') return { type: 'one-wire', interval: Math.max(1, v.interval) };
        if (v.how === 'spi') return { type: 'spi', device: v.device, spi_mode: v.spi_mode, speed: v.speed, register: hex(v.reg), read_flag: c.read_flag == null ? 0x80 : c.read_flag, count: v.count, interval: v.interval, decoder: c.type === 'spi' && c.decoder || 'raw' };
        return { type: 'i2c', bus: v.bus, mode: v.how, include_reserved: v.include_reserved, i2c_address: hex(v.addr), register: hex(v.reg), count: v.count, interval: v.how === 'scan' ? 5 : v.interval, decoder: c.type === 'i2c' && c.decoder || 'raw' };
      }
    }
  };

  // ---------- The settings page, with the preview beside it ----------

  // A name nothing else has yet: GPS, then GPS 2.
  function free(name) {
    var taken = Object.keys(BM.sources).map(function (k) { return BM.sources[k].name; }), n = 1;
    while (taken.indexOf(n > 1 ? name + ' ' + n : name) >= 0) n++;
    return n > 1 ? name + ' ' + n : name;
  }
  function listens(c) { return ['serial', 'modbus-sniff', 'can', 'mqtt', 'tcp-client', 'tcp-server', 'udp', 'one-wire'].indexOf(c.type) >= 0; }

  function settings(kindId, start, found) {
    var K = F[kindId], c = start || {}, editing = !!c.id;
    BM.f.open(editing ? c.name : 'Add ' + kind(kindId).label, function (body, page) {
      var wrap = el('div', 'bm-two bm-setup'), left = el('div', 'bm-side dt-scroll'), right = el('div', 'bm-side');
      wrap.appendChild(left); wrap.appendChild(right);
      body.appendChild(wrap);
      var named = !!c.name, autoName = c.name || free(K.name), timer = 0, poll = null, trying = false, asked = '', unitBox = el('div', 'dt-form'), unitKey = '';
      var fields = [{ id: 'name', label: 'Name', value: autoName, required: true, max: 60, pattern: /^[\x20-\x7e]+$/, says: 'Letters without accents, digits and signs.', onChange: function () { named = true; } }]
        .concat(K.fields(c, found).map(function (x) {
          x.onChange = function (v, all) { if (x.id === 'map') mapped(v, all); changed(); };
          return x;
        }));
      var g = T.form(left, fields, BM.f);
      left.appendChild(unitBox);
      if (K.adapters && !found.serial.length && kindId !== 'can' || kindId === 'can' && !found.can.length) need(K.adapters);

      // Picking the device fills in how it leaves the factory.
      function mapped(id, all) {
        var m = BM.meta.maps[id];
        if (!m) return;
        var d = m.defaults, set = {};
        if (d.unit) set.unit = d.unit;
        if (d.baudrate) set.baud = d.baudrate;
        if (d.parity) set.parity = d.parity;
        if (d.stopbits) set.stopbits = d.stopbits;
        if (d.bytesize) set.bytesize = d.bytesize;
        if (!named) set.name = m.title.slice(0, 60);
        if (m.transport === 'tcp' && all.link === 'wire') set.link = 'net';
        g.set(set);
        BM.f.toast('Set to how this device leaves the factory');
      }
      // Which adapters do the job, when there is none.
      function need(type) {
        T.api('/api/adapters').then(function (a) {
          var seen = {}, list = [];
          (a.types[type] || []).forEach(function (p) { p.adapters.forEach(function (x) { if (!seen[x.id] && !x.onboard) { seen[x.id] = true; list.push(x); } }); });
          list.sort(function (x, y) { return (y.popular ? 1 : 0) - (x.popular ? 1 : 0); });
          if (!list.length || !page.open()) return;
          var p = BM.panel('You Need One of These');
          list.slice(0, 4).forEach(function (x) { p.body.appendChild(el('div', 'bm-need', '<b>' + esc(x.title) + '</b>' + (x.notes ? '<small>' + esc(x.notes) + '</small>' : ''))); });
          left.appendChild(p);
        }).catch(function () {});
      }

      function cfg() {
        var o = K.cfg(g.values(), c);
        o.name = g.values().name || K.name;
        if (editing) { o.id = c.id; o.enabled = c.enabled; }
        return o;
      }

      // ---- Preview
      var pre = BM.panel('What it hears'), says = el('div', 'bm-verdict'), lines = el('div', 'bm-heard'), foot = el('div', 'dt-btns dt-even');
      pre.classList.add('bm-preview');
      pre.body.appendChild(says); pre.body.appendChild(lines);
      right.appendChild(pre);
      right.appendChild(foot);
      foot.appendChild(T.button(editing ? 'Save Changes' : 'Add Source', { icon: 'check', primary: true, run: save }));

      function idle(text, label) {
        stop();
        BM.verdict(says, { tone: '', icon: 'eye', title: 'Not tried yet', text: text }, label ? { label: label, icon: 'play', primary: true, run: function () { go(false); } } : null);
        lines.innerHTML = '';
      }
      // Half an address is not worth a try: while a box is being typed in, the preview waits.
      function typing() { var a = document.activeElement; return a && left.contains(a) && /^(INPUT|TEXTAREA)$/.test(a.tagName); }
      left.addEventListener('focusout', function () { changed(); });
      function changed() {
        clearTimeout(timer);
        timer = setTimeout(function () {
          if (!page.open() || typing()) return;
          var now = JSON.stringify(cfg());
          if (now === asked) return;
          offer();
        }, 600);
      }
      // Listening starts by itself. Asking waits for a tap.
      function offer() {
        var o = cfg();
        if (!ready(o)) { idle('Fill in the settings on the left. What comes in shows here before you save.'); return; }
        if (listens(o) && o.listen_only !== false) go(true);
        else idle(o.type === 'can' ? 'This would acknowledge frames on the bus.' : 'Trying it asks the device for its values. Nothing is changed on it.', 'Try It');
      }
      function ready(o) {
        if ('port' in o && !o.port || 'interface' in o && !o.interface) return false;
        if ('host' in o && !HOST.test(o.host || '')) return false;
        return true;
      }
      function go(quiet) {
        var o = cfg();
        if (!quiet && !g.check()) return;
        asked = JSON.stringify(o);
        var send = function (pause) { return T.api('/api/preview', Object.assign({}, o, { pause: pause })); };
        // A change to a source tries out on the source's own port: it steps aside without being asked.
        var other = (found.serial.concat(found.can)).filter(function (p) { return (p.path || p.name) === (o.port || o.interface); })[0];
        var mine = editing && (!other || !other.used_by || other.used_by === c.name);
        (mine ? send(true) : quiet ? send(false) : BM.withPort(send)).then(function () {
          trying = true;
          if (!poll) poll = T.poll(look, 800); else poll.now();
        }).catch(function (e) {
          if (e.cancelled || !page.open()) return;
          if (e.status === 409) { stop(); BM.verdict(says, { tone: 'warn', title: 'The port is in use', text: e.message.replace(/ Pause .*$/, '') }, { label: 'Pause It and Listen', icon: 'play', run: function () { T.api('/api/preview', Object.assign({}, o, { pause: true })).then(function () { trying = true; if (!poll) poll = T.poll(look, 800); }).catch(BM.fail); } }); return; }
          stop();
          BM.verdict(says, { tone: 'bad', title: 'These settings do not work yet', text: e.message });
          if (!quiet) mark(e);
        });
      }
      function look() {
        if (!trying) return;
        return T.api('/api/preview').then(function (p) {
          if (!trying || !page.open()) return;
          if (!p.running) { trying = false; idle('It stopped trying after a while.', 'Try Again'); return; }
          var next = p.verdict.action === 'identify' ? { label: 'Find the Right Settings', icon: 'search', run: function () { BM.identifyPort(cfg().port || cfg().interface, editing ? c : null); } } : null;
          BM.verdict(says, p.verdict, next);
          var html = p.values.length ? '<div class="bm-previews">' + p.values.map(function (v) { return '<div><small>' + esc((v.group ? v.group + ', ' : '') + v.label) + '</small><b class="dt-num">' + esc(v.shown) + (v.unit ? ' ' + esc(v.unit) : '') + '</b></div>'; }).join('') + '</div>' : '';
          html += p.items.slice(0, p.values.length ? 4 : 8).map(function (r) { return '<div class="bm-line' + (r.kind === 'fault' || r.kind === 'error' ? ' bm-bad' : '') + '">' + esc(r.words) + '</div>'; }).join('');
          lines.innerHTML = html;
          units(p.units);
        }, function () {});
      }
      // Listening to Modbus: each unit that talks can be given its register map.
      function units(heard) {
        var o = cfg();
        if (o.type !== 'modbus-sniff') { unitBox.innerHTML = ''; unitKey = ''; return; }
        var all = heard.map(String);
        Object.keys(o.unit_maps).forEach(function (u) { if (all.indexOf(u) < 0) all.push(u); });
        all.sort(function (a, b) { return a - b; });
        var key = all.join();
        if (key === unitKey) return;
        unitKey = key;
        unitBox.innerHTML = '';
        if (!all.length) return;
        T.form(unitBox, [{ type: 'head', label: 'Units Heard' }].concat(all.map(function (u) {
          return { id: 'u' + u, label: 'Unit ' + u, type: 'select', options: maps('Not Known'), value: o.unit_maps[u] || '', onChange: function (m) {
            c.unit_maps = Object.assign({}, c.unit_maps);
            if (m) c.unit_maps[u] = m; else delete c.unit_maps[u];
            changed();
          } };
        })), BM.f);
      }
      function stop() {
        if (trying) T.api('/api/preview/stop', {}).catch(function () {});
        trying = false;
      }
      function mark(e) {
        var says = e.data && e.data.says || {}, other = [];
        var to = { i2c_address: 'addr', register: 'reg', interface: 'interface', bus: 'bus' };
        Object.keys(says).forEach(function (k) { var r = g.field(to[k] || k); if (r) r.wrong(says[k]); else other.push(says[k]); });
        if (other.length || !Object.keys(says).length) BM.f.toast(other.join(' ') || e.message, true);
      }
      function save() {
        if (!g.check()) return;
        var o = cfg();
        trying = false;
        T.api('/api/sources', o).then(function (r) {
          return BM.reload().then(function () {
            if (editing) { page.close(); BM.f.toast('Saved'); return; }
            BM.showLive({ source: BM.over.sources.length > 1 ? r.source.id : '' });
            BM.f.toast(r.source.name + ' added');
          });
        }).catch(function (e) { mark(e); offer(); });
      }
      if (c.unit_maps) units([]);
      offer();
      return function () { clearTimeout(timer); if (poll) poll.stop(); stop(); T.api('/api/preview/stop', {}).catch(function () {}); };
    }, { fill: true });
  }

  // ---------- Where to begin ----------

  // On a port that has been picked: what is at the other end.
  function onPort(port, found) {
    BM.f.open(port.title, function (body) {
      body.appendChild(el('p', 'dt-lead', 'What is at the other end of the wire?'));
      var list = el('div', 'bm-card'), first = { gps: 'gps', solar: 'solar', board: 'text' }[port.guess];
      list.appendChild(T.item({ icon: 'search', title: 'I do not know', text: 'Listen and find out: the speed, the language and who is talking. Nothing is sent.', run: function () { BM.identifyPort(port.path); } }));
      KINDS.filter(function (k) { return k.serial; }).sort(function (a, b) { return (b.id === first ? 1 : 0) - (a.id === first ? 1 : 0); }).forEach(function (k) {
        list.appendChild(T.item({ icon: k.icon, title: k.label, text: k.note, run: function () { settings(k.id, { port: port.path }, found); } }));
      });
      body.appendChild(list);
    });
  }

  BM.addSource = function () {
    if (!BM.meta) { BM.f.toast('One moment, still starting'); return; }
    BM.f.open('Add Source', function (body, page) {
      var plugged = el('div'), key = '', found = null;
      body.appendChild(plugged);
      body.appendChild(el('h3', 'dt-form-head', 'Start From What It Is'));
      var grid = el('div', 'dt-tiles dt-compact bm-kinds');
      KINDS.slice(0, 11).concat([{ id: 'unknown', label: 'I Do Not Know', note: 'Listen and find out', icon: 'search' }]).forEach(function (k) {
        var t = el('button', 'dt-tile', '<span class="dt-tile-icon">' + T.icon(k.icon) + '</span><span class="dt-tile-name">' + esc(k.label) + '</span><span class="dt-tile-sub">' + esc(k.note) + '</span>');
        t.type = 'button';
        t.onclick = function () { if (k.id === 'unknown') BM.tabs.show('identify'); else settings(k.id, null, found || { serial: [], can: [], i2c: [], spi: [], one_wire: [] }); };
        grid.appendChild(t);
      });
      body.appendChild(grid);
      var demo = el('div', 'bm-card');
      demo.appendChild(T.item({ icon: 'play', title: 'Try It With a Demo Meter', text: 'Two simulated Modbus meters, one of which goes wrong now and then. Nothing needs to be plugged in.', run: BM.demo }));
      body.appendChild(demo);
      var poll = T.poll(function () {
        return BM.found().then(function (f) {
          found = f;
          var now = JSON.stringify([f.serial, f.can]);
          if (now === key || !page.open()) return;
          key = now;
          plugged.innerHTML = '';
          plugged.appendChild(el('h3', 'dt-form-head', 'Plugged In Now'));
          var list = el('div', 'bm-card');
          f.serial.forEach(function (p) {
            list.appendChild(T.item({ icon: p.guess === 'gps' ? 'satellite' : p.guess === 'solar' ? 'sun' : p.usb ? 'usb' : 'chip', title: p.title, text: p.used_by ? 'Used by ' + p.used_by : p.held_by ? 'In use by ' + p.held_by : p.usb ? 'Free. Tap it to say what is on the other end.' : 'For a board or a level shifter wired to the header', value: p.device.replace('/dev/', ''),
              run: function () { if (p.held_by) BM.held(p); else onPort(p, f); } }));
          });
          f.can.forEach(function (x) { list.appendChild(T.item({ icon: 'car', title: 'CAN adapter', text: x.used_by ? 'Used by ' + x.used_by : x.state === 'up' ? 'Switched on' : 'Switched off', value: x.name, run: function () { settings('can', { interface: x.name }, f); } })); });
          if (!f.serial.length && !f.can.length) list.appendChild(el('p', 'dt-help bm-none', 'No adapter. Plug one in and it shows here by itself. Devices on the network need none.'));
          plugged.appendChild(list);
        });
      }, 2000);
      return function () { poll.stop(); };
    });
  };
  BM.editSource = function (id) {
    var c = BM.sources[id];
    BM.found().then(function (f) { settings(kindOf(c), Object.assign({}, c, { unit_maps: Object.assign({}, c.unit_maps) }), f); }).catch(BM.fail);
  };
  // Settings from elsewhere (a register map, a search): the form filled in with them.
  BM.addWith = function (cfg) { BM.found().then(function (f) { settings(kindOf(cfg), cfg, f); }).catch(BM.fail); };
})();
