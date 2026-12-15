#!/usr/bin/env python3
"""pathjump：按路径最后一段（basename）搜索家目录，并在文件管理器或终端中打开。

约束：
  * 只匹配条目名，不读文件内容；
  * 扫描深度由请求给出，默认 3，范围 1-8；
  * 只监听回环地址，只允许打开家目录内已存在的路径。
"""

from __future__ import annotations

from collections import deque
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOME = os.path.realpath(os.path.expanduser("~"))
BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
WEB = None  # standalone：资源已内嵌

HOST = os.environ.get("PATHJUMP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PATHJUMP_PORT", "9097"))

DEFAULT_DEPTH = 3
MIN_DEPTH, MAX_DEPTH = 1, 8
LIMIT = 400
SCAN_CAP = 4000

# 隐藏目录已整体跳过；这里只列非隐藏的高噪声目录，避免大深度时遍历代价失控。
SKIP_DIRS = {
    "node_modules", "__pycache__", "venv", ".venv", "site-packages",
    "target", "build", "dist-newstyle", ".git",
}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def load_assets() -> dict[str, bytes]:
    """把 web 资源读进内存；standalone 打包时这个常量会被替换为内嵌字面量。"""
    assets: dict[str, bytes] = {}
    for name in ("index.html", "style.css", "app.js"):
        try:
            with open(os.path.join(WEB, name), "rb") as fh:
                assets["/" + name] = fh.read()
        except OSError:
            continue
    return assets


ASSETS = {
    "/index.html": r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" id="theme-color" content="#fbfaf8">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Crect width='16' height='16' fill='%230a0a0a'/%3E%3Crect x='4' y='4' width='8' height='8' fill='%23ff7a45'/%3E%3C/svg%3E">
<title>pathjump</title>
<link rel="stylesheet" href="/style.css">
<script>
  (function () {
    var theme = null;
    try { theme = localStorage.getItem("pathjump:theme"); } catch (e) {}
    if (theme !== "light" && theme !== "dark") {
      theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    document.documentElement.dataset.theme = theme;
    var meta = document.getElementById("theme-color");
    if (meta) meta.setAttribute("content", theme === "dark" ? "#0a0a0a" : "#fbfaf8");
  })();
</script>
</head>
<body>
<main class="shell">
  <header class="bar">
    <div class="brand"><span class="px"></span>pathjump</div>
    <div class="controls">
      <div class="depth" role="group" aria-label="max depth">
        <button type="button" id="depth-down" aria-label="depth -1">−</button>
        <span id="depth-val" class="depth-val">3</span>
        <button type="button" id="depth-up" aria-label="depth +1">+</button>
      </div>
      <div class="mode" id="mode" role="tablist" aria-label="mode" data-active="dirs">
        <span class="mode-pill" aria-hidden="true"></span>
        <button type="button" data-mode="dirs" role="tab" aria-selected="true">dirs</button>
        <button type="button" data-mode="files" role="tab" aria-selected="false">files</button>
      </div>
      <button type="button" class="theme" id="theme" aria-label="theme" title="theme">
        <svg class="sun" viewBox="0 0 12 12" aria-hidden="true">
          <circle class="core" cx="6" cy="6" r="1.9"/>
          <path d="M6 .8v1.6M6 9.6v1.6M.8 6h1.6M9.6 6h1.6"/>
        </svg>
        <svg class="moon" viewBox="0 0 12 12" aria-hidden="true">
          <path d="M8.6 9.3A4.6 4.6 0 0 1 3.3 2.2 4.6 4.6 0 1 0 8.6 9.3Z"/>
        </svg>
      </button>
    </div>
  </header>

  <section class="finder">
    <div class="field" id="field">
      <span class="caret" id="caret" aria-hidden="true">›</span>
      <input id="q" type="text" placeholder="path name" autocomplete="off"
             autocapitalize="off" autocorrect="off" spellcheck="false" autofocus
             aria-label="path name">
      <canvas id="ripple" aria-hidden="true"></canvas>
    </div>
    <div class="meta">
      <span class="left">
        <span class="dots" id="dots" aria-hidden="true"><i></i><i></i><i></i></span>
        <span id="stats">—</span>
      </span>
      <span class="hint">↑↓ · enter · ^enter</span>
    </div>
  </section>

  <ol class="results" id="results" aria-live="polite"></ol>
</main>

<div class="toast" id="toast" role="status"></div>
<script src="/app.js" defer></script>
</body>
</html>""".encode("utf-8"),
    "/style.css": r""":root {
  color-scheme: light;
  --bg: #fbfaf8;
  --ink: #141312;
  --muted: #7b7671;
  --muted-2: #aaa49d;
  --line: #e8e4de;
  --line-2: #d4cec6;
  --hover: #f3f0ea;
  --accent: #d4511f;
  --mono: "Geist Mono", "JetBrains Mono", "Fira Mono", "DejaVu Sans Mono", ui-monospace, Menlo, Consolas, monospace;
}

:root[data-theme="dark"] {
  color-scheme: dark;
  --bg: #0a0a0a;
  --ink: #ececec;
  --muted: #8c8c8c;
  --muted-2: #5b5b5b;
  --line: #1f1f1f;
  --line-2: #2f2f2f;
  --hover: #171717;
  --accent: #ff7a45;
}

* { box-sizing: border-box; }

html, body { margin: 0; min-height: 100%; }

body {
  background: var(--bg);
  color: var(--ink);
  font-family: var(--mono);
  -webkit-font-smoothing: antialiased;
}

.shell {
  max-width: 760px;
  margin: 0 auto;
  padding: 12vh 24px 18vh;
}

/* ---------------------------------------------------------------- 顶栏 */

.bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  font-size: 10px;
  letter-spacing: 0.09em;
  text-transform: lowercase;
}

.brand {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
}

.brand .px {
  width: 6px;
  height: 6px;
  background: var(--accent);
}

.controls {
  display: flex;
  align-items: center;
  gap: 16px;
}

.depth {
  display: flex;
  align-items: center;
  gap: 2px;
}

.depth button {
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--muted-2);
  font: 12px/1 var(--mono);
  cursor: pointer;
  transition: color 0.12s;
}

.depth button:hover:not(:disabled) { color: var(--accent); }
.depth button:disabled { opacity: 0.35; cursor: default; }

.depth-val {
  min-width: 1.2ch;
  text-align: center;
  color: var(--muted);
  font-size: 11px;
}

.mode {
  position: relative;
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 2px;
  border: 1px solid var(--line);
  border-radius: 999px;
  isolation: isolate;
}

.mode-pill {
  position: absolute;
  z-index: -1;
  top: 2px;
  left: 2px;
  width: calc(50% - 2px);
  height: calc(100% - 4px);
  border-radius: 999px;
  background: var(--hover);
  transition: transform 0.22s cubic-bezier(0.4, 0, 0.2, 1);
}

.mode[data-active="files"] .mode-pill { transform: translateX(100%); }

.mode button {
  padding: 3px 10px;
  border: 0;
  background: none;
  color: var(--muted-2);
  font: 10px/1.4 var(--mono);
  letter-spacing: 0.07em;
  cursor: pointer;
  transition: color 0.16s;
}

.mode button[aria-selected="true"] { color: var(--ink); }
.mode button:hover { color: var(--accent); }

.theme {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--muted-2);
  cursor: pointer;
  transition: color 0.12s;
}

.theme:hover { color: var(--accent); }

.theme svg {
  width: 13px;
  height: 13px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.1;
  stroke-linecap: round;
}

.theme svg .core { fill: currentColor; stroke: none; }

.theme .sun, .theme .moon { display: none; }
:root[data-theme="light"] .theme .moon { display: block; }
:root[data-theme="dark"] .theme .sun { display: block; }

/* ---------------------------------------------------------------- 搜索框 */

.finder { margin-top: 9vh; }

.field {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line-2);
}

.caret {
  color: var(--muted-2);
  font-size: 18px;
  line-height: 1;
  transform: translateY(-1px);
  transition: color 0.16s;
}

.field.busy .caret { color: var(--accent); animation: blink 1s steps(2, end) infinite; }

@keyframes blink { 50% { opacity: 0.25; } }

.field input {
  flex: 1;
  min-width: 0;
  padding: 0;
  border: 0;
  background: none;
  color: var(--ink);
  caret-color: var(--accent);
  font: 400 clamp(20px, 3vw, 27px)/1.35 var(--mono);
  letter-spacing: -0.01em;
  outline: none;
}

.field input::placeholder { color: var(--muted-2); }

#ripple {
  position: absolute;
  left: 0;
  bottom: -4px;
  width: 100%;
  height: 8px;
  pointer-events: none;
}

/* ---------------------------------------------------------------- 元信息 */

.meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 15px;
  font-size: 9.5px;
  letter-spacing: 0.07em;
  color: var(--muted-2);
}

.meta .left { display: flex; align-items: center; gap: 8px; }

.dots { display: none; gap: 3px; }
.dots.on { display: inline-flex; }

.dots i {
  display: block;
  width: 3px;
  height: 3px;
  background: var(--accent);
  animation: hop 0.9s steps(3, end) infinite;
}

.dots i:nth-child(2) { animation-delay: 0.15s; }
.dots i:nth-child(3) { animation-delay: 0.3s; }

@keyframes hop { 0%, 100% { opacity: 0.25; } 40% { opacity: 1; } }

/* ---------------------------------------------------------------- 结果 */

.results {
  list-style: none;
  margin: 22px 0 0;
  padding: 0;
}

.row {
  display: grid;
  grid-template-columns: 9px minmax(0, 1fr) auto auto;
  align-items: center;
  column-gap: 12px;
  padding: 8px 10px;
  border-radius: 3px;
  cursor: pointer;
  transition: background 0.1s;
}

.row + .row { box-shadow: 0 -1px 0 var(--line); }

.row:hover { background: var(--hover); }

.row.active {
  background: var(--hover);
  box-shadow: inset 2px 0 0 var(--accent);
}

.row.active + .row,
.row + .row.active { box-shadow: none; }

.row .px {
  width: 8px;
  height: 8px;
  border: 1px solid var(--muted-2);
  justify-self: start;
}

.row .px.file { background: var(--muted-2); }
.row.active .px { border-color: var(--accent); }
.row.active .px.file { background: var(--accent); }

.text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.name {
  color: var(--ink);
  font-size: 13px;
  line-height: 1.5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.name mark {
  background: none;
  color: var(--accent);
}

.rel {
  color: var(--muted-2);
  font-size: 9.5px;
  letter-spacing: 0.02em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.row:hover .rel { color: var(--muted); }

.time {
  min-width: 3.4ch;
  color: var(--muted-2);
  font-size: 9px;
  letter-spacing: 0.04em;
  text-align: right;
}

.actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.copy,
.term {
  display: grid;
  place-items: center;
  width: 26px;
  height: 21px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 3px;
  background: none;
  color: var(--muted-2);
  font: 10px/1 var(--mono);
  letter-spacing: 0.02em;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.12s, color 0.12s, border-color 0.12s;
}

.copy svg {
  width: 11px;
  height: 11px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.15;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.row:hover .copy, .row.active .copy,
.row:hover .term, .row.active .term { opacity: 1; }
.copy:hover, .term:hover { color: var(--accent); border-color: var(--line-2); }
.copy.ok { color: var(--accent); opacity: 1; }

.empty {
  padding: 14px 10px;
  color: var(--muted-2);
  font-size: 10px;
  letter-spacing: 0.08em;
}

/* ---------------------------------------------------------------- 提示 */

.toast {
  position: fixed;
  left: 50%;
  bottom: 26px;
  padding: 6px 11px;
  border: 1px solid var(--line-2);
  border-radius: 3px;
  background: var(--bg);
  color: var(--accent);
  font: 10px/1.4 var(--mono);
  letter-spacing: 0.06em;
  opacity: 0;
  transform: translate(-50%, 6px);
  pointer-events: none;
  transition: opacity 0.18s, transform 0.18s;
}

.toast.on { opacity: 1; transform: translate(-50%, 0); }

@media (hover: none) {
  .copy, .term { opacity: 1; }
}

@media (max-width: 640px) {
  .shell { padding: 8vh 16px 14vh; }
  .hint { display: none; }
  .finder { margin-top: 7vh; }
  .name { font-size: 12.5px; }
  .rel { font-size: 9px; }
}""".encode("utf-8"),
    "/app.js": r""""use strict";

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
}""".encode("utf-8"),
}


def read_asset(rel: str) -> bytes | None:
    """源码模式每次读盘（改前端刷新即生效），内嵌模式从 ASSETS 取。"""
    if WEB:
        target = os.path.realpath(os.path.join(WEB, rel.lstrip("/")))
        if target.startswith(WEB + os.sep) and os.path.isfile(target):
            try:
                with open(target, "rb") as fh:
                    return fh.read()
            except OSError:
                return None
    return ASSETS.get(rel)


def scan(q: str, mode: str, depth: int) -> dict:
    ql = q.strip().lower()
    want_dirs = mode != "files"
    hits: list[dict] = []
    total_dirs = total_files = 0
    truncated = False
    queue: deque[tuple[str, int]] = deque([(HOME, 0)])
    started = time.perf_counter()

    while queue and not truncated:
        cur, level = queue.popleft()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        total_dirs += 1
                        if name in SKIP_DIRS:
                            continue
                        if level + 1 < depth:
                            queue.append((entry.path, level + 1))
                    else:
                        total_files += 1
                    if is_dir != want_dirs:
                        continue
                    if ql and ql not in name.lower():
                        continue
                    if len(hits) >= SCAN_CAP:
                        truncated = True
                        break
                    try:
                        mtime = entry.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        mtime = 0.0
                    hits.append({
                        "name": name,
                        "path": entry.path,
                        "rel": os.path.relpath(entry.path, HOME),
                        "dir": is_dir,
                        "mtime": round(mtime, 3),
                    })
        except OSError:
            continue

    if ql:
        def rank(h: dict) -> tuple:
            low = h["name"].lower()
            weight = 0 if low == ql else 1 if low.startswith(ql) else 2
            depth_rank = h["rel"].count(os.sep)
            return (depth_rank, weight, -h["mtime"], len(h["rel"]))

        hits.sort(key=rank)
    else:
        hits.clear()

    elapsed = round((time.perf_counter() - started) * 1000)

    return {
        "q": q,
        "mode": "files" if mode == "files" else "dirs",
        "depth": depth,
        "limit": LIMIT,
        "hits": min(len(hits), LIMIT),
        "truncated": truncated or len(hits) > LIMIT,
        "total": {"dirs": total_dirs, "files": total_files},
        "scannedMs": elapsed,
        "results": hits[:LIMIT],
    }


def graphical_env() -> dict:
    """补齐从 systemd user 服务派生的图形会话变量。"""
    env = os.environ.copy()
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = runtime
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    if not env.get("WAYLAND_DISPLAY"):
        try:
            for name in sorted(os.listdir(runtime)):
                if name.startswith("wayland-") and not name.endswith(".lock"):
                    env["WAYLAND_DISPLAY"] = name
                    break
        except OSError:
            pass
    env.setdefault("DISPLAY", ":0")
    return env


def launch(argv: list[str]) -> None:
    subprocess.Popen(
        argv,
        env=graphical_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=HOME,
    )


def open_target(path: str, target: str) -> tuple[int, dict]:
    real = os.path.realpath(path)
    if real != HOME and not real.startswith(HOME + os.sep):
        return 400, {"ok": False, "error": "outside home"}
    if not os.path.exists(real):
        return 404, {"ok": False, "error": "not found"}
    try:
        if target == "term":
            workdir = real if os.path.isdir(real) else os.path.dirname(real)
            launch(["cosmic-term", "-w", workdir])
        else:
            launch(["cosmic-files", real])
    except OSError as exc:
        return 500, {"ok": False, "error": f"launch failed: {exc.strerror or exc}"}
    return 200, {"ok": True}


class Handler(BaseHTTPRequestHandler):
    server_version = "pathjump"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", MIME[".json"])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_asset(self, rel: str) -> None:
        body = read_asset(rel)
        if body is None:
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        ext = os.path.splitext(rel)[1].lower()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/api/health":
            self.send_json(200, {"ok": True, "home": HOME, "port": PORT})
            return
        if url.path == "/api/search":
            params = parse_qs(url.query)
            q = params.get("q", [""])[0]
            mode = params.get("mode", ["dirs"])[0]
            try:
                depth = int(params.get("depth", [str(DEFAULT_DEPTH)])[0])
            except ValueError:
                depth = DEFAULT_DEPTH
            depth = max(MIN_DEPTH, min(MAX_DEPTH, depth))
            self.send_json(200, scan(q, mode, depth))
            return
        self.send_asset("/index.html" if url.path in ("/", "/index.html") else url.path)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/open":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 65536:
            self.send_json(400, {"ok": False, "error": "bad body"})
            return
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"ok": False, "error": "bad json"})
            return
        path = str(data.get("path") or "")
        target = "term" if data.get("target") == "term" else "files"
        if not path:
            self.send_json(400, {"ok": False, "error": "missing path"})
            return
        status, payload = open_target(path, target)
        self.send_json(status, payload)


def main() -> int:
    if not ASSETS and not (WEB and os.path.isdir(WEB)):
        print("missing web assets", file=sys.stderr)
        return 1
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"pathjump on http://{HOST}:{PORT}/  home={HOME}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
