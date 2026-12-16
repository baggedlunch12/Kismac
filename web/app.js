// Kismet web dashboard. Device names and SSIDs are written by strangers, so page
// text is only ever set through text nodes; never use innerHTML here.

const $ = (id) => document.getElementById(id);
const SVG = 'http://www.w3.org/2000/svg';

function fill(node, attrs, children) {
  for (const [name, value] of Object.entries(attrs ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? '' : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}
const el = (tag, attrs, ...children) => fill(document.createElement(tag), attrs, children);
const svg = (tag, attrs, ...children) => fill(document.createElementNS(SVG, tag), attrs, children);

const ICONS = {
  menu: 'M4 6h16M4 12h16M4 18h16', search: 'M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14M16 16l5 5',
  pause: 'M8 5v14M16 5v14', play: 'M7 4l13 8l-13 8z', close: 'M6 6l12 12M18 6L6 18', minimize: 'M5 18h14',
  down: 'M6 9l6 6l6-6', up: 'M6 15l6-6l6 6', pulse: 'M3 12h4l3-8l4 16l3-8h4',
  device: 'M7 3h10v18H7zM11 18h2', source: 'M12 10v11M8 14a5 5 0 1 1 8 0M5 17a9 9 0 1 1 14 0',
  alert: 'M12 4L2.500 20h19zM12 10v4M12 17v.1', memory: 'M4 8h16v8H4zM8 8v8M12 8v8M16 8v8M6 19v-3M18 19v-3',
  clock: 'M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18M12 7v5l3 2', channels: 'M4 20v-6M9 20V9M14 20v-9M19 20V5',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4', out: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6', stop: 'M6 6h12v12H6z',
  wifi: 'M2 9a15 15 0 0 1 20 0M5.500 13a10 10 0 0 1 13 0M9 17a5 5 0 0 1 6 0M12 20v.1',
  bluetooth: 'M7 7l10 10l-5 4V3l5 4L7 17', radio: 'M12 12v.1M8 8a6 6 0 0 0 0 8M16 8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14',
  key: 'M10 14a4 4 0 1 1 3.4-6M13 11h8M18 11v3M21 11v2',
};
const icon = (name) => svg('svg', { viewBox: '0 0 24 24', class: 'icon', 'aria-hidden': 'true' }, svg('path', { d: ICONS[name] }));
const phyIcon = (phy) => icon(/802\.11$/.test(phy) ? 'wifi' : /^bt|bluetooth/i.test(phy) ? 'bluetooth' : 'radio');

// ---- Formatting ----
const count = (n) => Math.round(n).toLocaleString();
const dateFormat = new Intl.DateTimeFormat(undefined, { month: 'short', day: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
const when = (sec) => (sec ? dateFormat.format(sec * 1000).replace(/,/g, '') : '—');
const dbm = (v) => (v === null || v === undefined ? '—' : `${v} dBm`);
const plural = (n, word) => `${count(n)} ${word}${n === 1 ? '' : 's'}`;
function bytes(n) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1000 && i < units.length - 1) { n /= 1000; i++; }
  return `${i ? n.toFixed(1) : n} ${units[i]}`;
}
const frequency = (khz) => (khz ? (khz >= 1e6 ? `${(khz / 1e6).toFixed(3)} GHz` : `${(khz / 1e3).toFixed(2)} MHz`) : '—');
function ago(sec, now) {
  const s = Math.max(0, Math.floor(now - sec));
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : s < 86400 ? `${Math.floor(s / 3600)}h ago` : `${Math.floor(s / 86400)}d ago`;
}

// ---- Saved preferences ----
const prefs = { theme: 'auto', palette: 'kismet', tab: 'overview', minimized: false, height: 0 };
try { Object.assign(prefs, JSON.parse(localStorage.getItem('kismet-gui')) ?? {}); } catch { /* storage may be blocked */ }
function save(changes) {
  Object.assign(prefs, changes);
  try { localStorage.setItem('kismet-gui', JSON.stringify(prefs)); } catch { /* storage may be blocked */ }
}
const darkQuery = matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  document.documentElement.dataset.theme = prefs.theme === 'auto' ? (darkQuery.matches ? 'dark' : 'light') : prefs.theme;
  document.documentElement.dataset.palette = prefs.palette;
}
darkQuery.addEventListener('change', applyTheme);
applyTheme();

// ---- Server ----
let stopped = false;
let handshakes = {};  // device key -> { ssid, kind: 'handshake' | 'pmkid', clients }
let handshakesPrimed = false;  // skip announcing the captures that already existed when the page loaded
async function api(path, params = {}) {
  let response;
  try {
    response = await fetch(`/api/${path}?${new URLSearchParams(params)}`, { signal: AbortSignal.timeout(45000) });
  } catch {
    throw new Error('The dashboard program is not responding. Start it again in Terminal, then open the new link.');
  }
  if (response.status === 403) throw new Error('This page’s link has expired. Open the newest link printed in Terminal.');
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) throw Object.assign(new Error(body?.error ?? `The dashboard returned HTTP ${response.status}.`), { status: response.status });
  return body;
}

// Run fn now and every `ms` after it finishes, so slow servers never pile up.
function poll(fn, ms) {
  let timer, running = false, again = false, ended = false;
  async function run() {
    clearTimeout(timer);
    if (running) { again = true; return; }
    running = true;
    try { if (!stopped && !ended) await fn(); } finally {
      running = false;
      if (!ended && !stopped) { timer = setTimeout(run, again ? 0 : ms); again = false; }
    }
  }
  run();
  return { now: run, end() { ended = true; clearTimeout(timer); } };
}

// ---- Tooltips ----
function tip(event, message) {
  const box = $('tip');
  box.textContent = message;
  box.hidden = false;
  const { width, height } = box.getBoundingClientRect();
  box.style.left = `${Math.max(4, Math.min(event.clientX + 12, innerWidth - width - 4))}px`;
  box.style.top = `${Math.max(4, event.clientY - height - 10)}px`;
}
const untip = () => { $('tip').hidden = true; };

// ---- Graphs ----
function sparkline(values, width, height) {
  const top = Math.max(1, ...values), step = width / Math.max(1, values.length);
  const d = values.map((v, i) => (v ? `M${(i * step + step / 2).toFixed(1)} ${height}v${(-Math.max(1.5, (v / top) * (height - 1))).toFixed(1)}` : '')).join('');
  return svg('svg', { class: 'spark', width, height, 'aria-hidden': 'true' },
    svg('path', { d: d || 'M0 0', 'stroke-width': Math.max(1, step - 0.6) }));
}

const SPANS = { minute: { start: '-60s', label: 'Minute', at: (back) => (back ? `${back}s ago` : 'now') },
  hour: { start: '-60m', label: 'Hour', at: (back) => (back ? `${back}m ago` : 'this minute') },
  day: { start: '-24h', label: 'Day', at: (back) => (back ? `${back}h ago` : 'this hour') } };

// A graph that can be redrawn in place. A null value is a gap.
function graph({ unit, bars = false, height = 90, floor = 0, format = (v) => `${count(v)} ${unit}` }) {
  const host = el('div', { class: 'graph' });
  let values = [], span = 'minute', hover = null;
  function draw() {
    const width = host.clientWidth;
    if (!width) return;
    const known = values.filter((v) => v !== null);
    let low = floor ?? Math.min(...known), high = Math.max(...known, low + 1);
    if (floor === null) { low = Math.floor((low - 3) / 5) * 5; high = Math.ceil((high + 3) / 5) * 5; }
    if (!known.length) { host.replaceChildren(el('p', { class: 'muted' }, 'Nothing heard in this period.')); return; }
    const top = 14, bottom = height - 14, step = width / values.length;
    const x = (i) => i * step + step / 2, y = (v) => bottom - ((v - low) / (high - low)) * (bottom - top);
    const marks = [];
    if (bars) {
      const gap = Math.min(2, step / 4);
      values.forEach((v, i) => { if (v) marks.push(svg('rect', { class: 'bar', x: i * step + gap / 2, width: step - gap, y: Math.min(y(v), bottom - 1), height: Math.max(1, bottom - y(v)), rx: Math.min(2, step / 4) })); });
    } else {
      let d = '';
      values.forEach((v, i) => {
        if (v === null) return;
        const joined = i && values[i - 1] !== null;
        d += `${joined ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
        if (floor === null) marks.push(svg('circle', { class: 'dot', cx: x(i), cy: y(v), r: 3.5 }));
      });
      marks.unshift(svg('path', { class: 'line', d: d || 'M0 0' }));
    }
    if (hover !== null && hover < values.length) {
      marks.push(svg('line', { class: 'cross', x1: x(hover), x2: x(hover), y1: top, y2: bottom }));
      if (!bars && values[hover] !== null) marks.push(svg('circle', { class: 'dot', cx: x(hover), cy: y(values[hover]), r: 4.5 }));
    }
    host.replaceChildren(svg('svg', { height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': `${unit}, last ${span}. Latest ${values.at(-1) === null ? 'none' : format(values.at(-1))}` },
      svg('line', { class: 'grid', x1: 0, x2: width, y1: top, y2: top }), svg('line', { class: 'grid', x1: 0, x2: width, y1: bottom, y2: bottom }),
      svg('text', { x: 0, y: top - 4 }, format(high)), floor === null && svg('text', { x: 0, y: bottom - 4 }, format(low)), marks,
      svg('text', { x: 0, y: height - 2 }, SPANS[span].start), svg('text', { x: width, y: height - 2, 'text-anchor': 'end' }, 'now')));
  }
  host.addEventListener('pointermove', (event) => {
    if (!values.length) return;
    const box = host.getBoundingClientRect();
    hover = Math.max(0, Math.min(values.length - 1, Math.floor(((event.clientX - box.left) / box.width) * values.length)));
    draw();
    const v = values[hover];
    tip(event, `${v === null ? 'Not heard' : format(v)} · ${SPANS[span].at(values.length - 1 - hover)}`);
  });
  host.addEventListener('pointerleave', () => { hover = null; untip(); draw(); });
  new ResizeObserver(draw).observe(host);
  return { node: host, set(next, nextSpan = span) { values = next ?? []; span = nextSpan; draw(); } };
}

// A graph with Minute / Hour / Day buttons over Kismet's history for a value
function historyGraph(options) {
  const chart = graph(options);
  let history = {}, span = 'minute';
  const buttons = Object.entries(SPANS).map(([id, s]) => el('button', { type: 'button', 'data-span': id, onclick: () => { span = id; show(); } }, s.label));
  function show() {
    for (const b of buttons) b.setAttribute('aria-pressed', b.dataset.span === span);
    chart.set(history[span], span);
  }
  show();
  return { node: el('div', { class: 'group' }, el('div', { class: 'chips' }, buttons), chart.node), set(next) { history = next ?? {}; show(); } };
}

function barList(host, rows, empty) {
  const top = Math.max(1, ...rows.map((r) => r.value));
  host.replaceChildren(...(rows.length ? rows.map((r) => {
    const bar = el('span', { class: 'fill' });
    bar.style.width = `${(r.value / top) * 100}%`;
    const parts = [bar, el('span', {}, r.name), el('span', { class: 'value' }, count(r.value))];
    return r.open ? el('button', { type: 'button', onclick: r.open }, parts) : el('div', {}, parts);
  }) : [el('p', { class: 'muted' }, empty)]));
}

// ---- Tables ----
// Only the rows near the viewport are fetched and drawn; spacers stand in for the rest.
const ROW = 29, HEAD = 30;
const tables = new Set();
class Table {
  constructor({ path, noun, columns, sort, open, tools = [], params = () => ({}), placeholder = 'Search' }) {
    Object.assign(this, { path, noun, columns, sort, open, params, query: '', paused: false, rows: [], start: 0, total: 0, selected: null, loaded: false, serial: 0 });
    this.count = el('span', { class: 'count' });
    this.pause = el('button', { type: 'button', class: 'icon-button', onclick: () => this.setPaused(!this.paused) });
    this.input = el('input', { type: 'search', placeholder, 'aria-label': placeholder, maxlength: 120, oninput: () => {
      clearTimeout(this.typing);
      this.typing = setTimeout(() => { this.query = this.input.value.trim(); this.reset(); }, 250);
    } });
    this.head = el('tr');
    this.before = el('tr', { 'aria-hidden': 'true' }, el('td'));
    this.after = el('tr', { 'aria-hidden': 'true' }, el('td'));
    this.body = el('tbody', {}, this.before, this.after);
    this.empty = el('p', { class: 'empty' }, 'Loading…');
    this.group = el('colgroup');
    this.holder = el('div', { class: 'table-holder', tabindex: 0, role: 'region', 'aria-label': `${noun} list`, onscroll: () => this.scrolled(), onkeydown: (e) => this.key(e) },
      el('table', {}, this.group, el('thead', {}, this.head), this.body), this.empty);
    this.node = el('div', { class: 'body' },
      el('div', { class: 'toolbar' }, tools, el('label', { class: 'search' }, icon('search'), this.input), this.pause, el('span', { class: 'spacer' }), this.count), this.holder);
    this.setPaused(false);
    new ResizeObserver(() => { this.layout(); this.scrolled(); }).observe(this.holder);
    tables.add(this);
  }
  layout() {
    // Narrow screens drop the least important columns rather than squeezing every one
    const width = this.holder.clientWidth;
    if (!width) return;
    let level = 5;
    const total = (max) => this.columns.filter((c) => (c.level ?? 1) <= max).reduce((sum, c) => sum + c.width, 0);
    while (level > 1 && total(level) > width) level--;
    const shown = this.columns.filter((c) => (c.level ?? 1) <= level);
    if (this.shown?.length === shown.length) return;
    this.shown = shown;
    this.group.replaceChildren(...shown.map((c) => { const col = el('col'); if (!c.grow) col.style.width = `${c.width}px`; return col; }));
    for (const row of this.trs()) row.remove();
    this.heading();
    this.draw();
  }
  heading() {
    this.head.replaceChildren(...this.shown.map((c) => {
      const active = this.sort.by === c.id;
      return el('th', { class: c.right && 'right', scope: 'col', 'aria-sort': active && (this.sort.down ? 'descending' : 'ascending') },
        c.sort === false ? c.name ?? '' : el('button', { type: 'button', onclick: () => this.sortBy(c) }, c.name, active && icon(this.sort.down ? 'down' : 'up')));
    }));
  }
  sortBy(column) {
    this.sort = { by: column.id, down: this.sort.by === column.id ? !this.sort.down : Boolean(column.down) };
    this.heading();
    this.reset();
  }
  setPaused(paused) {
    this.paused = paused;
    const label = paused ? 'Resume updates' : 'Pause updates';
    this.pause.replaceChildren(icon(paused ? 'play' : 'pause'));
    fill(this.pause, { 'aria-pressed': String(paused), 'aria-label': label, title: label }, []);
    if (!paused && this.loaded) this.load();
  }
  reset() { this.holder.scrollTop = 0; this.load(); }
  range() {
    const first = Math.max(0, Math.floor(this.holder.scrollTop / ROW));
    return { first, fit: Math.max(1, Math.floor((this.holder.clientHeight - HEAD) / ROW)) };
  }
  scrolled() {
    this.caption();
    if (!this.loaded) return;
    const { first, fit } = this.range();
    const last = Math.min(this.total, first + fit + 1);
    if (first < this.start || last > this.start + this.rows.length) {
      clearTimeout(this.scrolling);
      this.scrolling = setTimeout(() => this.load(), 60);
    }
  }
  async load() {
    if (!this.holder.clientHeight) return;
    const { first, fit } = this.range(), serial = ++this.serial;
    const start = Math.max(0, first - 20);
    try {
      const page = await api(this.path, { ...this.params(), q: this.query, sort: this.sort.by, dir: this.sort.down ? 'desc' : 'asc', start, length: Math.min(200, fit + 45) });
      if (serial !== this.serial) return; // a newer sort, search or scroll is on its way
      Object.assign(this, { rows: page.rows, start: page.start, total: page.total, loaded: true, error: '' });
    } catch (error) {
      if (serial !== this.serial) return;
      this.error = error.message;
    }
    this.draw();
  }
  trs() { return [...this.body.children].slice(1, -1); }
  draw() {
    if (!this.shown) return;
    const trs = this.trs();
    while (trs.length > this.rows.length) trs.pop().remove();
    while (trs.length < this.rows.length) {
      const row = el('tr', { class: 'row' }, this.shown.map((c) => el('td', { class: c.right && 'right' })));
      row.addEventListener('click', () => this.choose(row.data, true));
      this.after.before(row);
      trs.push(row);
    }
    this.rows.forEach((data, i) => {
      const row = trs[i], ident = data.key ?? data.id;
      row.data = data;
      row.className = `row${(this.start + i) % 2 ? ' odd' : ''}${this.open && (data.key || !('key' in data)) ? ' open' : ''}${ident === this.selected ? ' selected' : ''}`;
      this.shown.forEach((c, n) => {
        const cell = row.children[n], mark = c.mark ? c.mark(data) : String(c.value(data));
        if (cell.mark === mark) return;
        cell.mark = mark;
        const shown = c.value(data);
        cell.replaceChildren(shown === '' || shown === null ? el('span', { class: 'none' }, 'n/a') : shown);
        if (typeof shown === 'string') cell.title = shown; else cell.removeAttribute('title');
      });
    });
    this.before.style.height = `${this.start * ROW}px`;
    this.after.style.height = `${Math.max(0, this.total - this.start - this.rows.length) * ROW}px`;
    this.empty.hidden = this.rows.length > 0;
    this.empty.textContent = this.error || (!this.loaded ? 'Loading…' : this.query ? `Nothing matches “${this.query}”.` : `No ${this.noun} yet.`);
    this.caption();
  }
  caption() {
    if (!this.loaded) return;
    const { first, fit } = this.range();
    this.count.textContent = this.total ? `${count(Math.min(first + 1, this.total))}–${count(Math.min(first + fit, this.total))} of ${count(this.total)} ${this.noun}` : `0 ${this.noun}`;
  }
  choose(data, open) {
    this.selected = data.key ?? data.id;
    this.draw();
    if (open && this.open) this.open(data);
  }
  key(event) {
    if (event.target !== this.holder || event.metaKey || event.ctrlKey) return;
    const at = this.rows.findIndex((r) => (r.key ?? r.id) === this.selected);
    const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
    if (step && this.rows.length) {
      event.preventDefault();
      const { first, fit } = this.range();
      const next = at < 0 ? Math.min(this.rows.length - 1, first - this.start) : Math.max(0, Math.min(this.rows.length - 1, at + step));
      this.choose(this.rows[next]);
      const index = this.start + next;
      if (index < first) this.holder.scrollTop = index * ROW;
      else if (index >= first + fit) this.holder.scrollTop = (index - fit + 1) * ROW;
    } else if (event.key === 'Enter' && at >= 0) this.choose(this.rows[at], true);
    else if (event.key === ' ') { event.preventDefault(); this.setPaused(!this.paused); }
  }
}

// ---- Windows ----
const windows = new Map();
let layer = 10, cascade = 0;
function openWindow(id, title, width, build) {
  windows.get(id)?.close();
  const content = el('div', { class: 'content' });
  const heading = el('h2', {}, title);
  const returnTo = document.activeElement;
  const header = el('header', {}, heading, el('button', { type: 'button', class: 'icon-button', 'aria-label': 'Close', onclick: () => win.close() }, icon('close')));
  const node = el('section', { class: 'window', role: 'dialog', 'aria-label': title, tabindex: -1 }, header, content);
  const front = () => { node.style.zIndex = layer = Math.min(layer + 1, 900); };
  const win = { node, content, title(value) { heading.textContent = value; node.setAttribute('aria-label', value); }, stop: null,
    close() { this.stop?.(); node.remove(); windows.delete(id); untip(); if (returnTo?.isConnected) returnTo.focus({ preventScroll: true }); } };
  node.style.setProperty('--w', `${width}px`);
  node.addEventListener('pointerdown', front);
  header.addEventListener('pointerdown', (event) => {
    if (event.target.closest('button')) return;
    const box = node.getBoundingClientRect(), dx = event.clientX - box.left, dy = event.clientY - box.top;
    header.setPointerCapture(event.pointerId);
    const move = (e) => {
      node.style.left = `${Math.max(60 - box.width, Math.min(innerWidth - 60, e.clientX - dx))}px`;
      node.style.top = `${Math.max(0, Math.min(innerHeight - 40, e.clientY - dy))}px`;
    };
    header.addEventListener('pointermove', move);
    header.addEventListener('lostpointercapture', () => header.removeEventListener('pointermove', move), { once: true });
  });
  document.body.append(node);
  windows.set(id, win);
  const offset = (cascade++ % 5) * 22;
  node.style.left = `${Math.max(8, innerWidth - Math.min(width, innerWidth - 16) - 24 - offset)}px`;
  node.style.top = `${72 + offset}px`;
  front();
  node.focus({ preventScroll: true });
  win.stop = build(win) ?? null;
  return win;
}

const fields = (rows) => el('dl', { class: 'fields' }, rows.filter(Boolean).flatMap(([name, value]) => [el('dt', {}, name), el('dd', {}, value === '' || value === null || value === undefined ? el('span', { class: 'none' }, 'n/a') : value)]));
const mac = (value) => (value ? el('span', { class: 'mono' }, value) : '');
const keyLabel = (hs) => (hs.kind === 'pmkid'
  ? 'PMKID captured — open this device to crack it'
  : `WPA handshake captured${hs.clients ? ` · ${plural(hs.clients, 'client')}` : ''} — open this device to crack it`);
const nameWithKey = (d, hs) => el('span', { class: 'has-key', title: keyLabel(hs) }, icon('key'), el('span', {}, d.name || d.mac));

async function runCrack(key, button, status) {
  button.disabled = true;
  status.textContent = 'Exporting the handshake…';
  try {
    const response = await fetch('/api/crack', {
      method: 'POST', headers: { 'X-Kismet-GUI': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ key }),
    });
    const body = await response.json().catch(() => null);
    if (!response.ok || !body || body.error) throw new Error(body?.error ?? `The dashboard returned HTTP ${response.status}.`);
    status.textContent = `Opened Terminal. Run the command there to crack ${body.ssid}.`;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function openDevice(key, name) {
  openWindow('device', name || 'Device', 560, (win) => {
    const packets = historyGraph({ unit: 'packets', bars: true });
    const signal = graph({ unit: 'dBm', floor: null, format: (v) => `${v} dBm` });
    const note = el('p', { class: 'muted' }, 'Loading…');
    const slots = { info: el('div'), signal: el('div'), packets: el('div'), wifi: el('div'), seen: el('div') };
    const wifi = el('details', { open: true, hidden: true }, el('summary', {}, 'Wi-Fi'), slots.wifi);
    const crackStatus = el('span', { class: 'muted' });
    const crackButton = el('button', { type: 'button', class: 'primary', onclick: () => runCrack(key, crackButton, crackStatus) });
    const crackBar = el('div', { class: 'crackbar', hidden: true }, icon('key'),
      el('span', { class: 'crack-text' }), el('span', { class: 'spacer' }), crackButton, crackStatus);
    const body = el('div', { class: 'group', hidden: true },
      el('details', { open: true }, el('summary', {}, 'Device info'), slots.info),
      el('details', { open: true }, el('summary', {}, 'Signal'), slots.signal, el('p', { class: 'caption' }, 'Past minute'), signal.node),
      el('details', { open: true }, el('summary', {}, 'Packets'), slots.packets, packets.node), wifi,
      el('details', { open: true }, el('summary', {}, 'Seen by'), slots.seen));
    win.content.append(note, crackBar, body);
    let drawn = '';
    const loop = poll(async () => {
      let d;
      try { d = await api('device', { key }); } catch (error) {
        note.hidden = false;
        note.textContent = error.status === 404 ? 'Kismet is no longer tracking this device.' : error.message;
        return;
      }
      note.hidden = true;
      body.hidden = false;
      const hs = handshakes[key];  // Not part of d, so update it outside the change guard below.
      crackBar.hidden = !hs;
      if (hs) {
        crackBar.querySelector('.crack-text').textContent = hs.kind === 'pmkid'
          ? 'PMKID captured' : `WPA handshake captured${hs.clients ? ` · ${plural(hs.clients, 'client')}` : ''}`;
        crackButton.textContent = hs.kind === 'pmkid' ? 'Crack PMKID' : 'Crack handshake';
      }
      const now = state?.time ?? Date.now() / 1000;
      packets.set(d.packet_history);
      signal.set(d.signal.minute);
      // Leave unchanged text alone so it can be selected and its links stay focused
      const mark = JSON.stringify([d, Math.floor(now / 10)], (k, v) => (['packet_history', 'minute'].includes(k) ? undefined : v));
      if (mark === drawn) return;
      drawn = mark;
      win.title(d.name || d.mac);
      slots.info.replaceChildren(fields([['Name', d.name], ['MAC address', mac(d.mac)], ['Manufacturer', d.manuf], ['Type', d.type], ['Phy', d.phy],
        ['Channel', d.channel], ['Main frequency', frequency(d.frequency)], ['Band', d.band], d.crypt && ['Encryption', d.crypt],
        ['First seen', when(d.first)], ['Last seen', `${when(d.last)} (${ago(d.last, now)})`], d.alerts > 0 && ['Alerts', count(d.alerts)]]));
      slots.signal.replaceChildren(fields([['Latest', dbm(d.signal.last)], ['Strongest', dbm(d.signal.max)], ['Weakest', dbm(d.signal.min)]]));
      slots.packets.replaceChildren(fields([['Total', count(d.packets.total)], ['Management', count(d.packets.management)], ['Data', count(d.packets.data)],
        ['Encrypted', count(d.packets.encrypted)], d.packets.error > 0 && ['Errors', count(d.packets.error)], ['Data size', bytes(d.datasize)]]));
      wifi.hidden = !(d.networks.length || d.clients.length || d.bssid);
      slots.wifi.replaceChildren(fields([d.bssid && ['Last BSSID', mac(d.bssid)],
        ...d.networks.map((n) => [n.kind, [n.ssid || 'Hidden network', n.crypt, n.channel && `channel ${n.channel}`, n.country].filter(Boolean).join(' · ')]),
        d.clients.length > 0 && ['Clients', el('div', {}, d.clients.map((c) => el('div', {}, el('button', { type: 'button', class: 'link mono', onclick: () => openDevice(c.key, c.mac) }, c.mac))))]]));
      slots.seen.replaceChildren(fields(d.seenby.map((s) => [s.name, plural(s.packets, 'packet')])));
    }, 2000);
    return loop.end;
  });
}

async function runLock(uuid, channel, setNotice) {
  setNotice(channel ? `Locking to channel ${channel}…` : 'Resuming channel hopping…');
  try {
    const response = await fetch('/api/lock', {
      method: 'POST', headers: { 'X-Kismet-GUI': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ uuid, channel }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.error) setNotice(data.error || `Could not change the channel (HTTP ${response.status}).`);
    else setNotice(channel ? `Locked to channel ${channel}. New handshakes are captured there until you resume hopping.` : 'Channel hopping resumed.');
  } catch { setNotice('Could not reach the dashboard.'); }
}

function openSources() {
  openWindow('sources', 'Data sources', 600, (win) => {
    let notice = '';
    function setNotice(message) { notice = message; draw(); }
    const draw = () => win.content.replaceChildren(...(state?.sources.length ? [
      ...(notice ? [el('p', { class: 'lock-note' }, notice)] : []),
      ...state.sources.map((s) => {
        const [kind, label] = s.error ? ['error', 'Error'] : !s.running ? ['error', 'Stopped'] : s.paused ? ['warn', 'Paused'] : ['ok', 'Running'];
        const tuned = s.hopping ? `Hopping ${plural(s.hop_channels.length, 'channel')} at ${+s.hop_rate.toFixed(2)}/sec` : `Locked to channel ${s.channel || '?'}`;
        const lockbar = el('div', { class: 'lockbar' });
        if (s.uuid && s.running) {
          if (s.hopping) lockbar.append(el('button', { type: 'button', class: 'primary', onclick: () => {
            const ch = (prompt(`Lock ${s.name} to which channel?  (e.g. 6, 36, 149)`) || '').trim();
            if (ch) runLock(s.uuid, ch, setNotice);
          } }, icon('channels'), 'Lock to channel…'));
          else lockbar.append(el('button', { type: 'button', onclick: () => runLock(s.uuid, '', setNotice) }, icon('channels'), 'Resume hopping'));
        }
        return el('div', { class: 'source' },
          el('div', { class: 'source-head' }, icon('source'), el('span', {}, s.name), el('span', { class: `status ${kind}` }, label), el('span', { class: 'spacer' }), s.history.minute && sparkline(s.history.minute, 120, 22)),
          fields([['Interface', s.interface], ['Type', s.driver], s.hardware && ['Hardware', s.hardware], ['Channel', tuned], ['Packets', count(s.packets)],
            s.error && ['Error', s.error], s.warning && ['Warning', s.warning]]),
          lockbar);
      }),
    ] : [el('p', { class: 'muted' }, 'Kismet has no data sources open, so it is not capturing.')]));
    draw();
    stateListeners.add(draw);
    return () => stateListeners.delete(draw);
  });
}

function openPackets() {
  openWindow('packets', 'Packet rates', 620, (win) => {
    const charts = [['all', 'All packets'], ['dupe', 'Duplicates'], ['error', 'Errors'], ['dropped', 'Dropped']].map(([id, name]) => {
      const chart = historyGraph({ unit: 'packets', bars: true, height: 76 });
      win.content.append(el('div', {}, el('h3', { class: 'caption' }, name), chart.node));
      return [id, chart];
    });
    const draw = () => charts.forEach(([id, chart]) => chart.set(state?.packet_history[id]));
    draw();
    stateListeners.add(draw);
    return () => stateListeners.delete(draw);
  });
}

function openChannels() {
  openWindow('channels', 'Channel coverage', 560, (win) => {
    let rows = null, by = 'packets';
    const buttons = [['packets', 'Packets'], ['devices', 'Devices']].map(([id, name]) => el('button', { type: 'button', 'data-by': id, onclick: () => { by = id; draw(); } }, name));
    const body = el('div', { class: 'group' });
    const note = el('p', { class: 'muted' });
    win.content.append(el('div', { class: 'chips' }, buttons), note, body);
    function draw() {
      for (const b of buttons) b.setAttribute('aria-pressed', b.dataset.by === by);
      if (!rows) return;
      note.textContent = by === 'devices' ? 'Most devices heard at once, last minute' : 'Packets heard, last minute';
      const active = rows.filter((r) => r[by]);
      if (!active.length) { body.replaceChildren(el('p', { class: 'muted' }, 'Nothing heard in the last minute.')); return; }
      // One scale for every band, so lengths compare across groups
      const top = Math.max(...active.map((r) => r[by]));
      body.replaceChildren(...[...new Set(active.map((r) => r.band))].flatMap((band) => {
        const list = el('div', { class: 'bars' });
        const group = active.filter((r) => r.band === band);
        barList(list, group.map((r) => ({ name: channelName(r.frequency), value: r[by] })), '');
        list.querySelectorAll('.fill').forEach((bar, i) => { bar.style.width = `${(group[i][by] / top) * 100}%`; });
        return [el('h3', { class: 'caption' }, band), list];
      }));
    }
    draw();
    const loop = poll(async () => {
      try { rows = (await api('channels')).rows; draw(); } catch (error) { if (!rows) note.textContent = error.message; }
    }, 2000);
    return loop.end;
  });
}
function channelName(khz) {
  const mhz = khz / 1000;
  const channel = mhz === 2484 ? 14 : mhz >= 2412 && mhz <= 2472 ? (mhz - 2407) / 5 : mhz >= 5160 && mhz <= 5885 ? (mhz - 5000) / 5 : mhz >= 5955 && mhz <= 7115 ? (mhz - 5950) / 5 : NaN;
  return Number.isInteger(channel) ? `Channel ${channel} · ${mhz} MHz` : frequency(khz);
}

function openSettings() {
  openWindow('settings', 'Settings', 440, (win) => {
    const choice = (key, options, cls) => el('div', { class: 'chips', role: 'group', 'aria-label': key }, options.map(([id, name]) => {
      const button = el('button', { type: 'button', class: cls, 'data-palette': key === 'palette' && id, 'aria-pressed': String(prefs[key] === id), onclick: () => {
        save({ [key]: id });
        applyTheme();
        for (const b of button.parentNode.children) b.setAttribute('aria-pressed', String(b === button));
      } }, name);
      return button;
    }));
    const row = choice('palette', [['kismet', 'Blue'], ['ocean', 'Ocean'], ['forest', 'Forest'], ['amber', 'Amber'], ['grape', 'Grape']], 'swatch');
    row.style.flexWrap = 'wrap';
    win.content.append(el('div', { class: 'settings' }, el('span', {}, 'Theme'), choice('theme', [['auto', 'Match system'], ['light', 'Light'], ['dark', 'Dark']]), el('span', {}, 'Color'), row));
  });
}

function openStop() {
  openWindow('stop', 'Stop the dashboard?', 420, (win) => {
    const message = el('p', {}, 'This page stops updating. If the launcher started Kismet, capture ends too and your Wi-Fi reconnects.');
    const stop = el('button', { type: 'button', class: 'primary', onclick: async () => {
      stop.disabled = true;
      try {
        const response = await fetch('/api/stop', { method: 'POST', headers: { 'X-Kismet-GUI': '1' } });
        if (!response.ok) throw new Error();
      } catch {
        stop.disabled = false;
        message.textContent = 'Could not reach the dashboard program. Press Ctrl-C in its Terminal window instead.';
        return;
      }
      stopped = true;
      for (const w of [...windows.values()]) w.close();
      connection(false, 'Dashboard stopped. Run the launcher again to reopen it; you can close this tab.');
    } }, 'Stop dashboard');
    win.content.append(message, el('div', { class: 'actions' }, el('button', { type: 'button', onclick: () => win.close() }, 'Cancel'), stop));
  });
}

// ---- Overview ----
function dial() {
  const R = 150, node = el('div'), point = (r, hour) => { const a = (hour / 24) * 2 * Math.PI; return `${(Math.sin(a) * r).toFixed(2)} ${(-Math.cos(a) * r).toFixed(2)}`; };
  const ring = (r0, r1, from, to) => `M${point(r0, from)}A${r0} ${r0} 0 0 1 ${point(r0, to)}L${point(r1, to)}A${r1} ${r1} 0 0 0 ${point(r1, from)}Z`;
  return { node, set(history, sec) {
    const now = new Date(sec * 1000), hour = now.getHours(), values = history?.day ?? [];
    const top = Math.max(1, ...values);
    const parts = ['Night', 'Morning', 'Afternoon', 'Evening'].map((name, i) => {
      const middle = i * 6 + 3, [x, y] = point(R - 8, middle).split(' ');
      return [svg('path', { class: `arc${i % 2 ? ' alt' : ''}`, d: ring(R - 16, R, i * 6, i * 6 + 6) }),
        svg('text', { class: 'arc-label', 'text-anchor': 'middle', 'dominant-baseline': 'central', transform: `translate(${x} ${y}) rotate(${middle * 15 + (middle > 6 && middle < 18 ? 180 : 0)})` }, name)];
    });
    const hours = values.map((v, i) => {
      const at = (hour - (values.length - 1 - i) + 48) % 24, [x, y] = point(R - 27, at + 0.5).split(' ');
      return [v > 0 && svg('path', { class: 'wedge', d: ring(48, 48 + (v / top) * 64, at, at + 1) }),
        svg('text', { x, y, 'text-anchor': 'middle', 'dominant-baseline': 'central' }, at),
        svg('path', { class: 'hit', d: ring(48, R - 17, at, at + 1), onpointermove: (e) => tip(e, `${String(at).padStart(2, '0')}:00 · ${plural(v, 'device')} tracked`), onpointerleave: untip })];
    });
    const minute = hour + now.getMinutes() / 60, [x2, y2] = point(R - 38, minute).split(' '), [x1, y1] = point(46, minute).split(' ');
    node.replaceChildren(svg('svg', { viewBox: '-152 -152 304 304', role: 'img', 'aria-label': `Devices tracked each hour over the last day, up to ${count(top)}` },
      parts, svg('circle', { class: 'grid', r: 46 }), hours, svg('line', { class: 'hand', x1, y1, x2, y2 }),
      svg('text', { class: 'clock', 'text-anchor': 'middle', y: 3 }, now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })),
      svg('text', { 'text-anchor': 'middle', y: 19 }, 'last 24 hours')));
  } };
}

function showView(view) { viewSelect.value = devices.view = view; selectTab('devices'); devices.reset(); }

function overview() {
  const clock = dial(), big = (unit) => { const b = el('b', {}, '—'); return { value: b, node: el('div', { class: 'big' }, b, el('span', { class: 'muted' }, unit)) }; };
  const tracked = big('devices tracked'), active = big('heard in the last minute'), rate = big('packets per second');
  const trackedGraph = historyGraph({ unit: 'devices' }), packetGraph = historyGraph({ unit: 'packets', bars: true });
  const radios = el('div', { class: 'bars' }), strongest = el('div', { class: 'bars' }), busiest = el('div', { class: 'bars' });
  const sources = el('div', { class: 'group' });
  const card = (title, cls, ...body) => el('section', { class: `card ${cls}` }, el('h3', {}, title), body);
  const node = el('div', { class: 'overview' }, card('Devices by hour', 'dial', clock.node),
    card('Devices', '', tracked.node, trackedGraph.node), card('Active devices', '', active.node, el('p', { class: 'muted' }, 'Strongest right now'), strongest), card('Packets', '', rate.node, packetGraph.node),
    card('Devices by type of radio', '', radios), card('Busiest channels', '', busiest), card('Data sources', '', sources));
  const draw = () => {
    if (!state || node.parentNode?.hidden) return;
    clock.set(state.device_history, state.time);
    tracked.value.textContent = count(state.devices);
    active.value.textContent = count(state.active);
    rate.value.textContent = count(packetRate());
    trackedGraph.set(state.device_history);
    packetGraph.set(state.packet_history.all);
    barList(radios, state.views.filter((v) => v.id.startsWith('phy-') && v.count).sort((a, b) => b.count - a.count)
      .map((v) => ({ name: v.id.slice(4), value: v.count, open: () => showView(v.id) })), 'No devices yet.');
    sources.replaceChildren(...(state.sources.length ? state.sources.map((s) => el('div', { class: 'source-head' }, icon('source'), s.name,
      el('span', { class: `status ${s.running && !s.error ? 'ok' : 'error'}` }, s.error ? 'Error' : s.running ? 'Running' : 'Stopped')))
      : [el('p', { class: 'muted' }, 'None open, so Kismet is not capturing.')]), el('button', { type: 'button', class: 'link', onclick: openSources }, 'Details'));
  };
  stateListeners.add(draw);
  return { node, draw, async load() {
    draw();
    try {
      const [near, channels] = await Promise.all([api('devices', { view: 'all', sort: 'signal', dir: 'desc', length: 200 }), api('channels')]);
      const recent = near.rows.filter((d) => d.signal !== null && d.activity.some(Boolean)).slice(0, 5);
      strongest.replaceChildren(...(recent.length ? recent.map((d) => el('button', { type: 'button', onclick: () => openDevice(d.key, d.name) }, el('span', {}, d.name), el('span', { class: 'value' }, dbm(d.signal))))
        : [el('p', { class: 'muted' }, 'Nothing heard in the last minute.')]));
      barList(busiest, channels.rows.filter((c) => c.packets).sort((a, b) => b.packets - a.packets).slice(0, 6).map((c) => ({ name: channelName(c.frequency), value: c.packets, open: openChannels })), 'Nothing heard in the last minute.');
    } catch { /* the banner already reports connection problems */ }
  } };
}

// ---- State and ribbon ----
let state = null;
const stateListeners = new Set();
// The newest second is still filling up, so average the five before it
const packetRate = () => { const v = (state.packet_history.all?.minute ?? []).slice(-6, -1); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : 0; };

function connection(up, message = '') {
  $('connection').classList.toggle('up', up);
  $('connection').title = up ? 'Connected' : message;
  $('banner').hidden = !message;
  if ($('banner').textContent !== message) $('banner').textContent = message;
}

const stats = {};
function stat(id, title, open) {
  const body = el('span', { class: 'stat-body' });
  const node = el(open ? 'button' : 'div', { class: 'stat', type: open && 'button', onclick: open }, el('span', { class: 'stat-title' }, title), body);
  stats[id] = (...content) => body.replaceChildren(...content);
  stats[id].node = node;
  return node;
}
$('ribbon').append(stat('packets', 'Packets', openPackets), stat('devices', 'Devices', () => selectTab('devices')), stat('sources', 'Sources', openSources),
  stat('alerts', 'Alerts', () => selectTab('alerts')), stat('handshakes', 'Handshakes', openHandshakes), stat('memory', 'Memory'), stat('time', 'Server time'));
showHandshakeCount();  // start at zero so the tile is there before the first handshake poll

stateListeners.add(() => {
  $('server-name').textContent = state.name || state.label;
  $('server-name').title = `${state.label} · Kismet ${state.version}`;
  document.title = state.name ? `Kismet · ${state.name}` : 'Kismet';
  stats.packets(sparkline(state.packet_history.all?.minute ?? [], 90, 22), icon('pulse'), `${count(packetRate())}/s`);
  stats.devices(icon('device'), count(state.devices));
  stats.sources(icon('source'), `${state.sources.filter((s) => s.running && !s.error).length}/${state.sources.length}`);
  stats.alerts(icon('alert'), state.alerts ? el('span', { class: 'pill' }, count(state.alerts)) : '0');
  stats.memory.node.hidden = state.memory === null;
  if (state.memory !== null) stats.memory(icon('memory'), bytes(state.memory));
  stats.time(icon('clock'), when(state.time));
  const signature = state.views.map((v) => v.id + v.name).join('\n');
  if (signature !== viewSelect.signature) {
    viewSelect.signature = signature;
    viewSelect.replaceChildren(...state.views.map((v) => el('option', { value: v.id })));
    if (!state.views.some((v) => v.id === devices.view)) devices.view = 'all';
    viewSelect.value = devices.view;
  }
  state.views.forEach((v, i) => { const label = `${v.name} (${count(v.count)})`; if (viewSelect.options[i].textContent !== label) viewSelect.options[i].textContent = label; viewSelect.options[i].hidden = !v.count && v.id !== 'all'; });
});

// ---- Tabs ----
const viewSelect = el('select', { 'aria-label': 'Device view', onchange: () => { devices.view = viewSelect.value; devices.reset(); } }, el('option', { value: 'all' }, 'All devices'));
const devices = new Table({
  path: 'devices', noun: 'devices', sort: { by: 'last', down: true }, tools: [viewSelect], params: () => ({ view: devices.view }),
  placeholder: 'Search devices', open: (d) => openDevice(d.key, d.name),
  columns: [
    { id: 'phy', sort: false, width: 36, mark: (d) => d.phy, value: (d) => phyIcon(d.phy) },
    { id: 'name', name: 'Name', width: 150, grow: true,
      mark: (d) => `${handshakes[d.key]?.kind || ''}|${d.name || d.mac}`,
      value: (d) => (handshakes[d.key] ? nameWithKey(d, handshakes[d.key]) : (d.name || d.mac)) },
    { id: 'type', name: 'Type', width: 100, level: 2, value: (d) => d.type },
    { id: 'crypt', name: 'Encryption', width: 180, level: 3, value: (d) => d.crypt },
    { id: 'signal', name: 'Signal', width: 84, right: true, down: true, value: (d) => dbm(d.signal) },
    { id: 'channel', name: 'Channel', width: 88, right: true, level: 2, value: (d) => d.channel || (d.frequency ? frequency(d.frequency) : '') },
    { id: 'band', name: 'Band', width: 78, level: 5, value: (d) => (d.band === 'Unknown' ? '' : d.band) },
    { id: 'packets', name: 'Packets', width: 84, right: true, down: true, level: 2, value: (d) => count(d.packets) },
    { id: 'activity', name: 'Activity', sort: false, width: 104, level: 2, mark: (d) => d.activity.join(), value: (d) => sparkline(d.activity, 90, 18) },
    { id: 'last', name: 'Last seen', width: 168, down: true, level: 2, value: (d) => when(d.last) },
    { id: 'mac', name: 'MAC', width: 164, level: 2, mark: (d) => d.mac, value: (d) => mac(d.mac) },
    { id: 'manuf', name: 'Manufacturer', width: 150, level: 4, value: (d) => d.manuf },
  ],
});
devices.view = 'all';
const ssids = new Table({
  path: 'ssids', noun: 'SSIDs', sort: { by: 'last', down: true }, placeholder: 'Search SSIDs',
  columns: [
    { id: 'ssid', name: 'SSID', width: 170, grow: true, value: (s) => s.ssid || 'Hidden network' },
    { id: 'crypt', name: 'Encryption', width: 200, level: 2, value: (s) => s.crypt },
    { id: 'aps', name: 'Access points', width: 120, right: true, down: true, value: (s) => count(s.aps) },
    { id: 'responding', name: 'Responding', width: 110, right: true, down: true, level: 2, value: (s) => count(s.responding) },
    { id: 'probing', name: 'Probing', width: 90, right: true, down: true, level: 2, value: (s) => count(s.probing) },
    { id: 'first', name: 'First seen', width: 170, down: true, level: 3, value: (s) => when(s.first) },
    { id: 'last', name: 'Last seen', width: 170, down: true, level: 2, value: (s) => when(s.last) },
  ],
});
const alerts = new Table({
  path: 'alerts', noun: 'alerts', sort: { by: 'time', down: true }, placeholder: 'Search alerts', open: (a) => a.key && openDevice(a.key, a.mac),
  columns: [
    { id: 'time', name: 'Time', width: 168, down: true, value: (a) => when(a.time) },
    { id: 'alert', name: 'Alert', width: 150, value: (a) => a.alert },
    { id: 'severity', name: 'Severity', width: 88, down: true, level: 2, mark: (a) => a.severity_name, value: (a) => el('span', { class: `severity sev-${a.severity}` }, a.severity_name) },
    { id: 'class', name: 'Class', width: 96, level: 3, value: (a) => a.class },
    { id: 'text', name: 'Details', width: 220, grow: true, level: 2, value: (a) => a.text },
    { id: 'mac', name: 'Source', width: 164, level: 3, mark: (a) => a.mac, value: (a) => mac(a.mac) },
  ],
});
const home = overview();
const TABS = { overview: ['Overview', home], devices: ['Devices', devices], ssids: ['SSIDs', ssids], alerts: ['Alerts', alerts] };
for (const [id, [name, view]] of Object.entries(TABS)) {
  $('tabs').append(el('button', { type: 'button', role: 'tab', id: `tab-${id}`, 'aria-controls': `body-${id}`, onclick: () => selectTab(id) }, name));
  $('bodies').append(el('div', { class: 'body', role: 'tabpanel', id: `body-${id}`, 'aria-labelledby': `tab-${id}`, hidden: true }, view.node));
}
let current = '', tabLoop = null;
function selectTab(id) {
  if (id === current) return;
  current = id;
  save({ tab: id });
  for (const name of Object.keys(TABS)) {
    $(`tab-${name}`).setAttribute('aria-selected', String(name === id));
    $(`tab-${name}`).tabIndex = name === id ? 0 : -1;
    $(`body-${name}`).hidden = name !== id;
  }
  tabLoop?.end();
  const view = TABS[id][1];
  view.layout?.();
  tabLoop = poll(() => (view.paused ? null : view.load()), 2000);
}
$('tabs').addEventListener('keydown', (event) => {
  const ids = Object.keys(TABS), step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!step) return;
  const next = ids[(ids.indexOf(current) + step + ids.length) % ids.length];
  selectTab(next);
  $(`tab-${next}`).focus();
});

// ---- Messages pane ----
const seen = new Set();
function addMessages(rows) {
  const list = $('messages'), counts = {};
  for (const m of rows) {
    const base = `${m.time}\n${m.text}`, ident = `${base}\n${counts[base] = (counts[base] ?? 0) + 1}`;
    if (seen.has(ident)) continue;
    seen.add(ident);
    list.prepend(el('li', { class: m.level }, el('time', {}, when(m.time)), el('span', {}, m.text)));
  }
  while (list.children.length > 500) list.lastChild.remove();
  if (seen.size > 5000) for (const ident of [...seen].slice(0, 2500)) seen.delete(ident);
}
function minimize(value) {
  save({ minimized: value });
  $('bottom').classList.toggle('minimized', value);
  $('minimize').replaceChildren(icon(value ? 'up' : 'minimize'));
  $('minimize').setAttribute('aria-label', value ? 'Show messages' : 'Minimize messages');
}
$('minimize').addEventListener('click', () => minimize(!prefs.minimized));
minimize(prefs.minimized);
const setHeight = (h) => { $('bottom').style.height = `${Math.max(80, Math.min(innerHeight * 0.65, h))}px`; };
if (prefs.height) setHeight(prefs.height);
$('split').addEventListener('pointerdown', (event) => {
  const split = $('split'), bottom = $('main').parentNode.getBoundingClientRect().bottom - 12;
  split.setPointerCapture(event.pointerId);
  const move = (e) => { if (prefs.minimized) minimize(false); setHeight(bottom - e.clientY); };
  split.addEventListener('pointermove', move);
  split.addEventListener('lostpointercapture', () => { split.removeEventListener('pointermove', move); save({ height: $('bottom').offsetHeight }); }, { once: true });
});

// ---- Menu and keyboard ----
$('menu-button').append(icon('menu'));
const item = (name, label, open) => el('button', { type: 'button', role: 'menuitem', onclick: () => { toggleMenu(false); open(); } }, icon(name), label);
$('menu').append(item('source', 'Data sources', openSources), item('channels', 'Channel coverage', openChannels), item('pulse', 'Packet rates', openPackets),
  el('hr'), item('settings', 'Settings', openSettings), item('stop', 'Stop dashboard', openStop));
function toggleMenu(show) {
  $('menu').hidden = !show;
  $('menu-button').setAttribute('aria-expanded', String(show));
  if (show) $('menu').querySelector('button').focus();
}
$('menu-button').addEventListener('click', () => toggleMenu($('menu').hidden));
document.addEventListener('pointerdown', (event) => { if (!event.target.closest('#menu, #menu-button')) toggleMenu(false); });
$('menu').addEventListener('keydown', (event) => {
  const items = [...$('menu').querySelectorAll('button')], step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (step) { event.preventDefault(); items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus(); }
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    if (!$('menu').hidden) { toggleMenu(false); $('menu-button').focus(); return; }
    const front = [...windows.values()].sort((a, b) => b.node.style.zIndex - a.node.style.zIndex)[0];
    front?.close();
  } else if (event.key === '/' && !event.target.closest('input, select')) {
    event.preventDefault();
    if (!(TABS[current][1] instanceof Table)) selectTab('devices');
    TABS[current][1].input.focus();
  }
});

// ---- Start ----
selectTab(TABS[prefs.tab] ? prefs.tab : 'overview');
poll(async () => {
  try {
    const next = await api('state');
    if (stopped) return;
    state = next;
    connection(true);
    for (const listener of [...stateListeners]) listener();
  } catch (error) { if (!stopped) connection(false, error.message); }
}, 2000);
poll(async () => { try { addMessages((await api('messages')).rows); } catch { /* the banner reports it */ } }, 2000);
function showHandshakeCount() {
  const n = Object.keys(handshakes).length;
  stats.handshakes?.(icon('key'), n ? el('span', { class: 'pill' }, count(n)) : '0');
}
// Clicking the tile jumps straight to a captured handshake (its Crack bar); only one device window opens at a time.
function openHandshakes() {
  const keys = Object.keys(handshakes);
  if (!keys.length) { selectTab('devices'); return; }  // nothing captured yet, so just show the devices
  openDevice(keys[0], handshakes[keys[0]].ssid);
}
// Drop a line in the Messages log for each newly captured handshake (not the ones already there at load).
function announceHandshakes(targets) {
  if (!handshakesPrimed) { handshakesPrimed = true; return; }
  const list = $('messages');
  for (const [key, hs] of Object.entries(targets)) {
    if (key in handshakes) continue;  // already known
    const name = hs.ssid || 'network';
    const text = hs.kind === 'pmkid' ? `PMKID captured — ${name}`
      : `WPA handshake captured — ${name}${hs.clients ? ` · ${plural(hs.clients, 'client')}` : ''}`;
    list.prepend(el('li', { class: 'alert' }, el('time', {}, when(state?.time ?? Date.now() / 1000)),
      el('button', { type: 'button', class: 'link', title: 'Open this device to crack it', onclick: () => openDevice(key, hs.ssid) }, text)));
  }
  while (list.children.length > 500) list.lastChild.remove();
}
poll(async () => {
  try {
    const targets = (await api('handshakes')).targets ?? {};
    announceHandshakes(targets);  // log new captures before we overwrite the previous set
    handshakes = targets;
    showHandshakeCount();
  } catch { /* the banner reports it */ }
}, 5000);
