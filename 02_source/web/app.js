"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const MIN_DEPTH = 1;
const MAX_DEPTH = 8;

const state = {
  q: "",
  mode: "dirs",
  depth: 3,
  results: [],
  active: -1,
  loading: false,
  seq: 0,
};

const qEl = $("#q");
const fieldEl = $("#field");
const statsEl = $("#stats");
const listEl = $("#results");
const depthEl = $("#depth-val");
const modeEl = $("#mode");
const dotsEl = $("#dots");
const toastEl = $("#toast");

let ctrl = null;
let timer = 0;
let toastTimer = 0;

/* ---------------------------------------------------------------- 状态同步 */

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  const q = p.get("q");
  if (q) state.q = q;
  if (p.get("mode") === "files") state.mode = "files";
  const d = Number.parseInt(p.get("d"), 10);
  if (d >= MIN_DEPTH && d <= MAX_DEPTH) state.depth = d;
}

function writeHash() {
  const p = new URLSearchParams();
  if (state.q) p.set("q", state.q);
  p.set("mode", state.mode);
  p.set("d", String(state.depth));
  history.replaceState(null, "", "#" + p.toString());
}

function syncUI() {
  qEl.value = state.q;
  depthEl.textContent = String(state.depth);
  $("#depth-down").disabled = state.depth <= MIN_DEPTH;
  $("#depth-up").disabled = state.depth >= MAX_DEPTH;
  modeEl.dataset.active = state.mode;
  for (const btn of modeEl.querySelectorAll("[data-mode]")) {
    btn.setAttribute("aria-selected", String(btn.dataset.mode === state.mode));
  }
}

/* ---------------------------------------------------------------- 请求 */

function setLoading(on) {
  state.loading = on;
  fieldEl.classList.toggle("busy", on);
  dotsEl.classList.toggle("on", on);
  kickRipple();
}

function setStats(text) {
  statsEl.textContent = text;
}

function schedule() {
  clearTimeout(timer);
  timer = setTimeout(run, 110);
}

async function run() {
  clearTimeout(timer);
  const id = ++state.seq;
  if (ctrl) ctrl.abort();
  ctrl = new AbortController();
  setLoading(true);
  const url = "/api/search?q=" + encodeURIComponent(state.q.trim()) +
    "&mode=" + state.mode + "&depth=" + state.depth;
  try {
    const res = await fetch(url, { signal: ctrl.signal });
    const data = await res.json();
    if (id !== state.seq) return;
    state.results = data.results || [];
    state.active = state.results.length ? 0 : -1;
    render();
    setStats(metaText(data));
  } catch (err) {
    if (err.name !== "AbortError" && id === state.seq) toast("search failed");
  } finally {
    if (id === state.seq) setLoading(false);
  }
}

function metaText(data) {
  const elapsed = data.scannedMs + " ms";
  if (!state.q.trim()) {
    return "depth " + data.depth + " · " + data.total.dirs + " dirs · " +
      data.total.files + " files · " + elapsed;
  }
  const n = data.hits + (data.truncated ? "+" : "");
  return n + " hit" + (data.hits === 1 ? "" : "s") + " · depth " + data.depth + " · " + elapsed;
}

/* ---------------------------------------------------------------- 渲染 */

const esc = (s) => s.replace(/[&<>"]/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
}[c]));

function mark(name, ql) {
  const i = ql ? name.toLowerCase().indexOf(ql) : -1;
  if (i < 0) return esc(name);
  return esc(name.slice(0, i)) + "<mark>" +
    esc(name.slice(i, i + ql.length)) + "</mark>" + esc(name.slice(i + ql.length));
}

function displayPath(item) {
  return item.rel && item.rel !== "." ? "~/" + item.rel : "~";
}

function ago(sec) {
  if (!sec) return "";
  const diff = Math.max(0, Date.now() / 1000 - sec);
  if (diff < 60) return "now";
  if (diff < 3600) return Math.floor(diff / 60) + "m";
  if (diff < 86400) return Math.floor(diff / 3600) + "h";
  if (diff < 604800) return Math.floor(diff / 86400) + "d";
  if (diff < 2592000) return Math.floor(diff / 604800) + "w";
  return Math.floor(diff / 2592000) + "mo";
}

const COPY_ICON = '<svg viewBox="0 0 12 12" aria-hidden="true">' +
  '<rect x="4" y="4" width="6" height="6" rx="0.8"/>' +
  '<path d="M2.5 8V2.5H8"/></svg>';

function rowEl(item, index, ql) {
  const li = document.createElement("li");
  li.className = "row" + (index === state.active ? " active" : "");
  li.dataset.path = item.path;
  li.innerHTML =
    '<span class="px' + (item.dir ? "" : " file") + '"></span>' +
    '<span class="text"><span class="name">' + mark(item.name, ql) + "</span>" +
    '<span class="rel">' + esc(displayPath(item)) + "</span></span>" +
    '<span class="time">' + ago(item.mtime) + "</span>" +
    '<span class="actions">' +
    '<button class="copy" type="button" aria-label="copy path" title="copy path">' + COPY_ICON + "</button>" +
    '<button class="term" type="button" aria-label="open in terminal" title="open in terminal">&gt;_</button>' +
    "</span>";
  return li;
}

function render() {
  const ql = state.q.trim().toLowerCase();
  const frag = document.createDocumentFragment();
  state.results.forEach((item, i) => frag.appendChild(rowEl(item, i, ql)));
  if (!state.results.length && state.q.trim()) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "no match";
    frag.appendChild(li);
  }
  listEl.replaceChildren(frag);
}

function setActive(index) {
  const rows = listEl.querySelectorAll(".row");
  if (!rows.length) return;
  const next = Math.max(0, Math.min(rows.length - 1, index));
  rows[state.active]?.classList.remove("active");
  state.active = next;
  rows[next].classList.add("active");
  rows[next].scrollIntoView({ block: "nearest" });
}

/* ---------------------------------------------------------------- 打开 */

async function openPath(path, target) {
  try {
    const res = await fetch("/api/open", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ path, target }),
    });
    const data = await res.json();
    if (!data.ok) toast(data.error || "open failed");
  } catch {
    toast("open failed");
  }
}

function openCurrent(target) {
  const item = state.results[state.active] || state.results[0];
  if (item) openPath(item.path, target);
}

async function copyPath(path, btn) {
  let ok = false;
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(path);
      ok = true;
    } catch {}
  }
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = path;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { ok = document.execCommand("copy"); } catch {}
    ta.remove();
  }
  if (!ok) {
    toast("copy failed");
    return;
  }
  if (btn) {
    btn.classList.add("ok");
    clearTimeout(btn._t);
    btn._t = setTimeout(() => btn.classList.remove("ok"), 900);
  }
  toast("copied");
}

function toast(text) {
  toastEl.textContent = text;
  toastEl.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("on"), 2000);
}

/* ---------------------------------------------------------------- 波纹 */

const canvas = $("#ripple");
const ctx = canvas.getContext("2d");
let accent = "#d4511f";
let focused = false;
let amplitude = 0.55;
let phase = 0;
let raf = 0;
let lastT = 0;

function readAccent() {
  accent = getComputedStyle(document.documentElement)
    .getPropertyValue("--accent").trim() || "#d4511f";
}

function sizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.max(1, Math.round(rect.width * dpr));
  canvas.height = Math.max(1, Math.round(rect.height * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  canvas._w = rect.width;
  canvas._h = rect.height;
  draw(amplitude);
}

function draw(amp) {
  const w = canvas._w || 1;
  const h = canvas._h || 1;
  ctx.clearRect(0, 0, w, h);
  ctx.lineWidth = 1;
  ctx.strokeStyle = accent;
  ctx.globalAlpha = state.loading ? 0.7 : focused ? 0.4 : 0.14;
  ctx.beginPath();
  const mid = h / 2;
  for (let x = 0; x <= w; x += 2) {
    const y = mid + Math.sin(x * 0.032 + phase) * amp +
      Math.sin(x * 0.011 - phase * 0.6) * amp * 0.55;
    if (x === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.globalAlpha = 1;
}

function frame(t) {
  raf = 0;
  const dt = lastT ? Math.min(0.05, (t - lastT) / 1000) : 0.016;
  lastT = t;
  const target = state.loading ? 3.2 : focused ? 1.6 : 0.55;
  const speed = state.loading ? 8 : focused ? 3.6 : 1.1;
  amplitude += (target - amplitude) * Math.min(1, dt * 5);
  phase += dt * speed;
  draw(amplitude);
  if (focused || state.loading) {
    raf = requestAnimationFrame(frame);
  } else {
    lastT = 0;
  }
}

function kickRipple() {
  if (!raf) raf = requestAnimationFrame(frame);
}

function refreshRipple() {
  readAccent();
  draw(amplitude);
}

/* ---------------------------------------------------------------- 事件 */

qEl.addEventListener("input", () => {
  state.q = qEl.value;
  state.active = -1;
  writeHash();
  schedule();
});

qEl.addEventListener("focus", () => {
  focused = true;
  kickRipple();
});

qEl.addEventListener("blur", () => {
  focused = false;
  kickRipple();
});

qEl.addEventListener("keydown", (ev) => {
  if (ev.key === "ArrowDown") {
    ev.preventDefault();
    setActive(state.active + 1);
  } else if (ev.key === "ArrowUp") {
    ev.preventDefault();
    setActive(state.active - 1);
  } else if (ev.key === "Enter") {
    ev.preventDefault();
    openCurrent(ev.ctrlKey || ev.metaKey ? "term" : "files");
  } else if (ev.key === "Escape") {
    ev.preventDefault();
    if (state.q) {
      state.q = "";
      state.active = -1;
      writeHash();
      run();
    } else {
      qEl.blur();
    }
  } else if (ev.key === "Tab") {
    ev.preventDefault();
    switchMode(state.mode === "dirs" ? "files" : "dirs");
  }
});

listEl.addEventListener("click", (ev) => {
  const row = ev.target.closest(".row");
  if (!row) return;
  const copyBtn = ev.target.closest(".copy");
  if (copyBtn) {
    copyPath(row.dataset.path, copyBtn);
    qEl.focus();
    return;
  }
  const termBtn = ev.target.closest(".term");
  openPath(row.dataset.path, termBtn ? "term" : "files");
  qEl.focus();
});

$("#depth-down").addEventListener("click", () => {
  if (state.depth > MIN_DEPTH) {
    state.depth -= 1;
    syncUI();
    writeHash();
    if (state.q.trim()) run();
  }
});

$("#depth-up").addEventListener("click", () => {
  if (state.depth < MAX_DEPTH) {
    state.depth += 1;
    syncUI();
    writeHash();
    if (state.q.trim()) run();
  }
});

function switchMode(mode) {
  state.mode = mode;
  syncUI();
  writeHash();
  if (state.q.trim()) run();
  qEl.focus();
}

for (const btn of modeEl.querySelectorAll("[data-mode]")) {
  btn.addEventListener("click", () => switchMode(btn.dataset.mode));
}

/* ---------------------------------------------------------------- 主题 */

const THEME_KEY = "pathjump:theme";
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
const themeBtn = $("#theme");

function storedTheme() {
  try {
    const value = localStorage.getItem(THEME_KEY);
    if (value === "light" || value === "dark") return value;
  } catch {}
  return null;
}

function applyTheme() {
  const theme = storedTheme() || (darkQuery.matches ? "dark" : "light");
  document.documentElement.dataset.theme = theme;
  document.querySelector("meta[name=theme-color]")?.setAttribute(
    "content", theme === "dark" ? "#0a0a0a" : "#fbfaf8");
  themeBtn.setAttribute("aria-label", theme === "dark" ? "switch to light" : "switch to dark");
  refreshRipple();
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try { localStorage.setItem(THEME_KEY, next); } catch {}
  applyTheme();
}

themeBtn.addEventListener("click", toggleTheme);
darkQuery.addEventListener("change", () => {
  if (!storedTheme()) applyTheme();
});

window.addEventListener("resize", sizeCanvas);
/* ---------------------------------------------------------------- 启动 */

readHash();
syncUI();
applyTheme();
sizeCanvas();
kickRipple();
run();

if (location.hash && state.q) {
  qEl.setSelectionRange(state.q.length, state.q.length);
}
