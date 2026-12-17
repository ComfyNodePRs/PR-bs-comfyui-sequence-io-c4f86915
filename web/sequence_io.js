// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
// Sequence IO — frontend.
//
//   1. Indicador flotante + notificaciones de los trabajos de escritura en segundo plano (websocket).
//   2. Resumen de la última ejecución dibujado en el propio nodo (frames, tamaño, fps, carpeta).
//
// Solo usa las APIs públicas del frontend (app / api) y DOM plano; sin dependencias.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const EXTS = { PNG: "png", JPG: "jpg,jpeg", EXR: "exr" };

// ----------------------------------------------------------------------------------------------
// Utilidades
// ----------------------------------------------------------------------------------------------
function toast(severity, summary, detail, life = 5000) {
  try {
    const t = app.extensionManager?.toast;
    if (t?.add) return t.add({ severity, summary, detail, life });
  } catch (e) { /* sin sistema de toasts */ }
  (severity === "error" ? console.error : console.log)(`[SequenceIO] ${summary}${detail ? " — " + detail : ""}`);
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children) if (c !== null && c !== undefined && c !== false) node.append(c.nodeType ? c : document.createTextNode(String(c)));
  return node;
}

function humanBytes(n) {
  if (n === undefined || n === null) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
}

function nodeInfo(nodeName) {
  const m = /^SequenceIO_(Load|Save)(PNG|JPG|EXR)$/.exec(nodeName || "");
  return m ? { mode: m[1].toLowerCase(), fmt: m[2], exts: EXTS[m[2]], ext: EXTS[m[2]].split(",")[0] } : null;
}

// ----------------------------------------------------------------------------------------------
// Estilos (variables de ComfyUI para integrarse con el tema)
// ----------------------------------------------------------------------------------------------
const CSS = `
.seqio-overlay{position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:10000;display:flex;align-items:center;justify-content:center;font-family:inherit}
.seqio-dlg{width:min(1100px,94vw);height:min(720px,90vh);background:var(--comfy-menu-bg,#202020);color:var(--fg-color,#ddd);border:1px solid var(--border-color,#444);border-radius:10px;box-shadow:0 12px 40px rgba(0,0,0,.6);display:flex;flex-direction:column;overflow:hidden;font-size:13px}
.seqio-head{display:flex;align-items:center;gap:10px;padding:10px 14px;border-bottom:1px solid var(--border-color,#444)}
.seqio-head h3{margin:0;font-size:15px;font-weight:600;flex:1}
.seqio-x{cursor:pointer;border:0;background:transparent;color:inherit;font-size:20px;line-height:1;padding:2px 6px;border-radius:4px}
.seqio-x:hover{background:rgba(255,255,255,.1)}
.seqio-perm{display:flex;align-items:center;gap:8px;padding:8px 14px;background:rgba(255,255,255,.04);border-bottom:1px solid var(--border-color,#444);flex-wrap:wrap}
.seqio-perm label{display:flex;align-items:center;gap:6px;cursor:pointer}
.seqio-note{opacity:.7;font-size:12px}
.seqio-warn{color:#f5b942}
.seqio-roots{display:flex;flex-wrap:wrap;gap:6px;padding:8px 14px;border-bottom:1px solid var(--border-color,#444)}
.seqio-chip{cursor:pointer;border:1px solid var(--border-color,#555);background:var(--comfy-input-bg,#2a2a2a);color:inherit;border-radius:14px;padding:3px 10px;font-size:12px;white-space:nowrap}
.seqio-chip:hover{border-color:#888}
.seqio-chip.active{border-color:#7aa2f7;color:#fff;background:rgba(122,162,247,.18)}
.seqio-pathbar{display:flex;gap:6px;padding:8px 14px;align-items:center;border-bottom:1px solid var(--border-color,#444)}
.seqio-pathbar input,.seqio-mkdir input{flex:1;min-width:0;background:var(--comfy-input-bg,#1b1b1b);color:var(--input-text,#eee);border:1px solid var(--border-color,#555);border-radius:6px;padding:6px 8px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.seqio-btn{cursor:pointer;border:1px solid var(--border-color,#555);background:var(--comfy-input-bg,#2a2a2a);color:inherit;border-radius:6px;padding:5px 10px;font-size:12px;white-space:nowrap}
.seqio-btn:hover{border-color:#999}
.seqio-btn.primary{background:#3b6ecc;border-color:#3b6ecc;color:#fff;font-weight:600}
.seqio-btn.primary:hover{background:#4a7fe0}
.seqio-btn:disabled{opacity:.45;cursor:not-allowed}
.seqio-body{flex:1;display:grid;grid-template-columns:minmax(220px,1fr) minmax(320px,1.6fr);min-height:0}
.seqio-pane{display:flex;flex-direction:column;min-height:0;border-right:1px solid var(--border-color,#444)}
.seqio-pane:last-child{border-right:0}
.seqio-pane-title{padding:6px 14px;font-size:11px;letter-spacing:.06em;text-transform:uppercase;opacity:.6;border-bottom:1px solid var(--border-color,#333)}
.seqio-list{flex:1;overflow:auto;padding:6px}
.seqio-mkdir{display:none;gap:6px;padding:6px 8px;align-items:center}
.seqio-mkdir.open{display:flex}
.seqio-dir{display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:6px;cursor:pointer;user-select:none}
.seqio-dir:hover{background:rgba(255,255,255,.07)}
.seqio-dir-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.seqio-empty{opacity:.55;padding:14px;text-align:center}
.seqio-seq{display:flex;gap:10px;padding:8px;border:1px solid transparent;border-radius:8px;margin-bottom:6px;align-items:center}
.seqio-seq:hover{background:rgba(255,255,255,.05);border-color:var(--border-color,#444)}
.seqio-seq.selected{border-color:#7aa2f7;background:rgba(122,162,247,.12)}
.seqio-thumb{width:112px;height:72px;flex:none;border-radius:5px;background:#111 repeating-conic-gradient(#222 0 25%,#181818 0 50%) 0 0/16px 16px;object-fit:contain;border:1px solid #333}
.seqio-seq-info{flex:1;min-width:0}
.seqio-seq-name{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;word-break:break-all}
.seqio-seq-meta{opacity:.7;font-size:12px;margin-top:3px}
.seqio-seq-meta .bad{color:#f28b82}
.seqio-foot{display:flex;gap:8px;align-items:center;padding:10px 14px;border-top:1px solid var(--border-color,#444)}
.seqio-status{flex:1;opacity:.8;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.seqio-err{color:#f28b82;opacity:1}
.seqio-jobs{position:fixed;right:16px;bottom:16px;z-index:9999;background:var(--comfy-menu-bg,#202020);color:var(--fg-color,#ddd);border:1px solid var(--border-color,#444);border-radius:10px;padding:10px 12px;box-shadow:0 8px 30px rgba(0,0,0,.5);font-size:12px;min-width:260px;max-width:380px}
.seqio-jobs h4{margin:0 0 6px;font-size:12px;opacity:.7;text-transform:uppercase;letter-spacing:.06em}
.seqio-job{margin:6px 0}
.seqio-job-title{display:flex;justify-content:space-between;gap:8px;align-items:center}
.seqio-job-title span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.seqio-bar{height:6px;background:rgba(255,255,255,.1);border-radius:3px;overflow:hidden;margin-top:4px}
.seqio-bar i{display:block;height:100%;background:#3b6ecc;transition:width .25s}
.seqio-job.error .seqio-bar i{background:#d9534f}
.seqio-job.done .seqio-bar i{background:#4caf50}
`;

function injectCSS() {
  if (!document.getElementById("seqio-css")) document.head.append(el("style", { id: "seqio-css" }, CSS));
}


// ----------------------------------------------------------------------------------------------
// Indicador de trabajos en segundo plano
// ----------------------------------------------------------------------------------------------
const jobsPanel = {
  el: null,
  jobs: new Map(),
  hideTimer: null,
  update(job) {
    injectCSS();
    this.jobs.set(job.id, job);
    if (job.status === "queued") toast("info", "Sequence IO", `Queued: ${job.description}`, 3000);
    if (job.status === "done") toast("success", "Sequence IO", `Saved ${job.total} frames → ${job.folder}`, 6000);
    if (job.status === "error") toast("error", "Sequence IO", `${job.description}: ${job.error}`, 10000);
    if (job.status === "cancelled") toast("warn", "Sequence IO", `Cancelled: ${job.description}`, 4000);
    this.render();
  },
  render() {
    if (!this.el) document.body.append(this.el = el("div", { class: "seqio-jobs" }));
    const all = [...this.jobs.values()];
    const active = all.filter((j) => j.status === "queued" || j.status === "running");
    const recent = all.filter((j) => !active.includes(j)).slice(-3);
    this.el.replaceChildren(el("h4", {}, "Sequence IO — background writes"));
    for (const j of [...active, ...recent]) {
      const pct = j.total ? Math.round((100 * j.done) / j.total) : 0;
      const title = el("div", { class: "seqio-job-title" }, el("span", { title: j.folder }, j.description),
        el("span", {}, j.status === "running" ? `${j.done}/${j.total}` : j.status));
      this.el.append(el("div", { class: `seqio-job ${j.status}` }, title,
        el("div", { class: "seqio-bar" }, el("i", { style: `width:${j.status === "done" ? 100 : pct}%` }))));
    }
    this.el.style.display = "block";
    clearTimeout(this.hideTimer);
    if (!active.length) this.hideTimer = setTimeout(() => { if (this.el) this.el.style.display = "none"; }, 6000);
  },
};

// ----------------------------------------------------------------------------------------------
// Resumen de la última ejecución: un widget propio (reserva su sitio entre los widgets y la
// previsualización, se redimensiona con el nodo y no se serializa en el workflow)
// ----------------------------------------------------------------------------------------------
const SUMMARY_H = 30;

function summaryFor(info, d) {
  if (info.mode === "save") {
    const bg = d.job ? " (background)" : "";
    return [`${d.count} × ${d.pattern}${bg}${d.skipped ? `, ${d.skipped} skipped` : ""}`, d.folder];
  }
  const range = d.first !== null && d.first !== undefined ? ` (${d.first}–${d.last})` : "";
  return [`${d.count} frames${range} · ${d.width}×${d.height} · ${d.fps} fps${d.alpha ? " · alpha" : ""} · ${humanBytes(d.bytes)}`, `${d.folder}`];
}

function fitText(ctx, text, maxWidth) {
  if (ctx.measureText(text).width <= maxWidth) return text;
  let lo = 0, hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(text.slice(0, mid) + "…").width <= maxWidth) lo = mid; else hi = mid - 1;
  }
  return text.slice(0, lo) + "…";
}

function addSummaryWidget(node) {
  const w = {
    type: "seqio_summary",
    name: "seqio_summary",
    value: null,
    options: { serialize: false },
    serialize: false,
    computeSize(width) { return [width || 0, SUMMARY_H]; },
    computeLayoutSize() { return { minHeight: SUMMARY_H, maxHeight: SUMMARY_H, minWidth: 0 }; },
    draw(ctx, _node, width, y) {
      if (!this.value) return;
      ctx.save();
      ctx.font = "11px sans-serif";
      ctx.textAlign = "left";
      ctx.fillStyle = "#9c9";
      ctx.fillText(fitText(ctx, this.value[0], width - 24), 12, y + 12);
      ctx.fillStyle = "#999";
      ctx.fillText(fitText(ctx, this.value[1], width - 24), 12, y + 25);
      ctx.restore();
    },
  };
  node.addCustomWidget(w);
  return w;
}

function installSummary(nodeType, info) {
  const origExecuted = nodeType.prototype.onExecuted;
  nodeType.prototype.onExecuted = function (message) {
    origExecuted?.apply(this, arguments);
    const d = message?.sequence_io?.[0];
    if (!d) return;
    try {
      if (!this.seqio_widget) this.seqio_widget = addSummaryWidget(this);
      this.seqio_widget.value = summaryFor(info, d);
      const min = this.computeSize();
      if (this.size[1] < min[1]) this.size[1] = min[1];
    } catch (e) { console.warn("[SequenceIO] summary widget:", e); }
    this.setDirtyCanvas?.(true, true);
  };
}

// ----------------------------------------------------------------------------------------------
// Registro de la extensión
// ----------------------------------------------------------------------------------------------
app.registerExtension({
  name: "BoneStudio.SequenceIO",

  async setup() {
    api.addEventListener("sequence_io.job", (ev) => jobsPanel.update(ev.detail));
  },

  async beforeRegisterNodeDef(nodeType, nodeData) {
    const info = nodeInfo(nodeData?.name);
    if (!info) return;
    installSummary(nodeType, info);
  },
});
