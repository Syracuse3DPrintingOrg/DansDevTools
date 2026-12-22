# The touch kit

What every tool's screen on a device is built from: one frame, lists that
scroll, menus, forms, charts, and the habits people have from a phone. A tool
serves this folder at `/static/touch/` (`benchkit.web.TOUCH`) and loads
`touch.css` after UIBroker's CSS, and `touch.js`.

`gallery.html` shows every part. After a change here run:

```bash
uv run --with playwright==1.66.0 python3 scripts/touch_check.py --shots /tmp/kit
```

## What a screen must do

1. **Answer a question first.** Each page says the result in words or one large
   reading, then shows the chart or the list behind it.
2. **Never be a dead end.** An empty page says why it is empty and has a button
   for the next step (`f.empty`). Everything can be set up on this screen: do
   not send people to a computer.
3. **Use words, not codes.** An error is a sentence with what to do about it.
   Never show an exception, an errno or a raw JSON key.
4. **Scroll, do not page.** No Previous and Next.
5. **Say what a control will do.** Buttons are verbs in title case, places are
   nouns. An explanation is a line of help under the label, not in it.
6. **Have help.** `help` on the frame or on a page: what it is for, and two to
   five things to try.
7. Targets are at least 3.14em (44 px). Text is at least 0.86em. Sizes are in
   em, colours are tokens, and corners come from the theme's radius.

It is laid out for 1024x600 to 1280x720, landscape. The same page is also the
tool's web page for a computer: see At a desk.

## At a desk

A tool serves the page twice, from the same HTML and scripts:

```python
text = web.page(html, request.cookies, theme, desk=request.url.path == "/")
```

`/panel` is the device's screen. `/` is marked with `data-dt-desk` and gets
`desk.css`, and the kit then does this by itself:

| On the device | At a desk |
|---|---|
| Pages are tabs along the bottom | Pages are a menu down the side, each with an address (`#page=<id>`), and the browser's Back works |
| `f.open()` covers the page | It opens beside the list, and the next pick takes its place. A body laid out in columns, or `{fill: true}` or `{wide: true}`, takes the page's place |
| `f.number()` and number fields open a keypad | The number is typed, and checked against its limits |
| Hold a row for its menu | A right click does it too |
| The system bar | Its keys and the status are in the bar on top |

`T.frame({links: [{icon, label, href}]})` puts pages that are only for a
computer, such as a configuration file, in the bar. Give a relative `href`.

`T.desk` says which one a script is in. What a tool has to adjust goes at the
end of its `panel.css`: `.dt-desk .x`, and `.dt-split > .dt-layer .x` for detail
shown beside a list, which is about 27 to 48em wide. Below 800 px the page is
one column. `scripts/desk_check.py` tests all this on the gallery. A page that
loads `touch.js` without `T.frame` is not changed.

## The habits

| The finger does | What happens | Who does it |
|---|---|---|
| Drags up or down | The list or page scrolls | `.dt-scroll`, `T.list` |
| Swipes sideways | The next or previous page | `f.pages` |
| Pinches, drags, double taps a chart or map | Zooms, moves, shows everything | `T.chart`, `T.gestures` |
| Holds a row | Its menu | `T.item({hold})`, `T.longpress` |
| Pulls down from the top edge | The device's panel: brightness, screenshot, notifications, other tools | the launcher |
| Swipes in from the left edge | Back | the kit, through `ddt-back` |
| Pulls a sheet's heading down | Puts the sheet away | `f.sheet` |
| Taps a text box | The on-screen keyboard | the kiosk's add-on, `ddtlib/kiosk_ext` |

## The frame

```js
var T = window.DDTTouch;
var f = T.frame(document.getElementById('screen'), {
  title: 'Power Monitor', id: 'power-monitor',
  help: { intro: 'What it is for.', items: [{ icon: 'chart', title: 'Zoom', text: 'Pinch the chart.' }],
          action: { label: 'Show Me', run: function () {} } },
  tools: [{ icon: 'refresh', label: 'Refresh', run: load },
          { icon: 'more', label: 'More', menu: [{ label: 'Export', icon: 'download', run: save }] }],
  status: [{ icon: 'link', text: 'Connected' }]
});
```

| Call | Does |
|---|---|
| `f.pages([{id, label, icon, help, build(box, f)}], {start, onChange})` | The tool's pages, as tabs along the bottom. `build` runs once, when the page first shows, and may return `{show, hide}`. Returns `{show(id), now(), badge(id, text, tone), hide(id, gone)}`. `?page=id` in the address opens one, and the last one is remembered |
| `f.open(title, build(body, page), {tools, fill})` | A detail page over the tool, with Back. `page.title`, `page.tools`, `page.close`, `page.open()`. A function returned from `build` runs when it closes. `fill` for a chart or map that uses the whole page instead of scrolling |
| `f.sheet(title, build(body, close), wide)` | A sheet over the screen. Opened from a sheet it goes on top; the same title takes its place. `wide` true fills the screen, `'auto'` fits its content |
| `f.ask(title, says, yes, danger)` | Promise of true or false |
| `f.prompt(title, {label, value, help, pattern, says, yes})` | Promise of a line of text, or null |
| `f.number({title, unit, value, min, max, digits, presets, hint, clear})` | Promise of a number from a keypad, null when cleared, undefined when put away |
| `f.hold(button, ms, run, hint)` | Press and hold, for what must not happen by accident |
| `f.toast(text, bad, {label, run})` | A line for a few seconds, with an action such as Undo |
| `f.banner(text, tone, {label, run})` | A line that stays. `f.banner('')` removes it |
| `f.empty(box, {icon, title, text, actions: [{label, icon, run}]})` | An empty state with its next step |
| `f.setTools`, `f.setStatus`, `f.title`, `f.setHelp`, `f.lock(on)` | Change the bars |
| `f.main`, `f.fnbar`, `f.appFill` | The areas, for a tool that lays itself out |

`tone` is one of `ok`, `warn`, `bad`, `heat`, `power`.

## Parts

| Call | Gives |
|---|---|
| `T.list(box, items, row(item, i), empty, {key(item)})` | A list that scrolls. `.set(items)` keeps the place, leaves unchanged rows alone, and waits while a finger is on it. `.redraw()` when rows depend on something outside the item. `T.pager` is the same call under its old name |
| `T.item({icon, title, text, value, chip, chipTone, tone, run, hold, end})` | A row for it |
| `T.menu(anchor, items, at)` | A menu. Items: `{label, icon, note, on, danger, disabled, run}`, `{head}`, `{line: true}`. `at` is what a hold gives |
| `T.form(box, fields, f)` | Labelled fields: `text`, `password`, `area`, `number`, `select`, `segment`, `switch`, `slider`, and `head`, `note`. With `help`, `required`, `pattern` and `says`, `check(value, values)`, `when(values)`. `.check()` marks what is wrong, `.values()` reads |
| `T.select`, `T.segment`, `T.toggle`, `T.slider`, `T.search`, `T.button` | The controls on their own. `.set(v)`, `.value_()` |
| `T.chart(box, {series, x, onView, ...})` | A chart to pinch and pan (`chart.js`, on uPlot). `.set([xs, ys, ...])`, `.range`, `.reset`, `.series(i, shown)` |
| `T.gestures(el, {zoom, pan, tap, double, hold, end, scrollY})` | Fingers on any canvas or SVG. `zoom({x, y, scale, scaleX, scaleY})` and `pan({dx, dy, x, y})` give the change since the last event, in the element's pixels; the caller redraws |
| `T.axis({min, max, minSpan})` | A range to use with it: `.zoom(fraction, scale)`, `.pan(fraction)`, `.limits(min, max)`, `.reset()`, `.lo`, `.hi` |
| `T.longpress(el, run)` | A hold on anything |
| `T.api(path, body, {method, timeout})` | A request. One argument reads, two post JSON. Errors are sentences, ready to show |
| `T.poll(fn, ms)` | Runs now and again after each answer, resting while the page is hidden. `.now()`, `.stop()` |
| `T.fmt` | `num(v, digits)`, `si(v, unit)`, `bytes`, `dur(seconds)`, `ago(t)`, `time(t)`, `date(t)`; `--` when there is no value |
| `T.store(key, value)` | Remembers something on this screen |
| `T.save(name, data, type)` | Keeps a file: in the device's Files on its screen, a download in a browser |
| `T.openTool(name, path)`, `T.notify(title, text, tone)` | Go to another tool, or leave a notification, through the launcher |

Give a page `class="dt-scroll"` when its content is longer than the screen. A
`.dt-panel` has a `.dt-panel-head` and a `.dt-panel-body`; the body scrolls.
An element that uses the finger itself (a dial, a canvas) carries
`data-dt-gesture`, which `T.gestures` and `T.slider` add, so a swipe on it
does not change the page.

## What a tool tells the launcher

Optional addresses in `tool.toml`, each answered by the tool:

| Key | Answer |
|---|---|
| `summary = "/api/summary"` | `{"text": "3 sources, 1 fault", "tone": "ok|warn|bad", "badge": "1", "alerts": [{"id": "low-battery", "title": "Battery low", "text": "11.2 V", "tone": "warn"}]}`. The text goes on the tool's tile, and an alert becomes a notification once per id until it goes away. Answer from memory, in a few milliseconds |
| `deck = "/api/deck"` | Keys for the Stream Deck |
| `map = "/api/map"` | Points for the Map tool: a GeoJSON FeatureCollection. Each feature's properties have `name`, `kind`, and optionally `detail`, `tone`, `seen` (unix seconds) and `uncertainty` (metres: the point is drawn as a circle that size). A top-level `attribution` is shown with the map |
| `category = "Measure"` | Where the tile goes: Measure, Buses, Radio, Network, Machines, Home, Reference or System |
