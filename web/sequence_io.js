// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
// Sequence IO — frontend.
//
//   1. Botón "Browse" en cada nodo -> explorador de carpetas del HOST (donde corre ComfyUI, sea
//      Windows, Linux o macOS: la navegación la hace el backend, el navegador solo pinta). Muestra
//      miniaturas de las secuencias detectadas y el interruptor de permisos "cualquier carpeta".
//   2. Indicador flotante + notificaciones de los trabajos de escritura en segundo plano (websocket).
//   3. Resumen de la última ejecución dibujado en el propio nodo (frames, tamaño, fps, carpeta).
//
// Solo usa las APIs públicas del frontend (app / api) y DOM plano; sin dependencias.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const EXTS = { PNG: "png", JPG: "jpg,jpeg", EXR: "exr" };
const LS_KEY = "SequenceIO.lastPath.";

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

async function request(url, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await api.fetchApi(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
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

const isEnter = (e) => e.key === "Enter" || e.code === "Enter" || e.code === "NumpadEnter" || e.keyCode === 13;

function nodeInfo(nodeName) {
  const m = /^SequenceIO_(Load|Save)(PNG|JPG|EXR)$/.exec(nodeName || "");
  return m ? { mode: m[1].toLowerCase(), fmt: m[2], exts: EXTS[m[2]], ext: EXTS[m[2]].split(",")[0] } : null;
}

function getWidget(node, name) {
  return node.widgets?.find((w) => w.name === name);
}

function setWidget(node, name, value) {
  const w = getWidget(node, name);
  if (!w) return;
  w.value = value;
  try { w.callback?.(value, app.canvas, node); } catch (e) { /* ignorar */ }
  node.setDirtyCanvas?.(true, true);
}

// "shot.####" + 1001 + "exr" -> "shot.1001.exr" (misma regla que el backend: último grupo de '#')
function exampleName(template, number, ext) {
  let t = String(template || "").trim().replace(/\\/g, "/");
  t = t.slice(t.lastIndexOf("/") + 1);
  const extMatch = /\.([A-Za-z0-9]{2,5})$/.exec(t);
  if (extMatch && t.includes("#")) { ext = extMatch[1].toLowerCase(); t = t.slice(0, extMatch.index); }
  if (!t) t = "frame_####";
  const runs = [...t.matchAll(/#+/g)];
  if (!runs.length) return `${t}_${String(number).padStart(4, "0")}.${ext}`;
  const r = runs[runs.length - 1];
  return `${t.slice(0, r.index)}${String(number).padStart(r[0].length, "0")}${t.slice(r.index + r[0].length)}.${ext}`;
}

function templatePattern(template, ext) {
  return exampleName(template, 0, ext).replace(/\d+(?=[^\d]*\.[A-Za-z0-9]+$)/, (m) => "#".repeat(m.length));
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
// Explorador de carpetas del host
// ----------------------------------------------------------------------------------------------
class FolderBrowser {
  constructor() {
    this.overlay = null;
    this.state = { path: "", data: null, selectedSeq: null, mode: "load", exts: "", ext: "", fmt: "" };
  }

  open(node, info) {
    injectCSS();
    this.node = node;
    Object.assign(this.state, { mode: info.mode, exts: info.exts, ext: info.ext, fmt: info.fmt, selectedSeq: null, data: null });
    this.build();
    document.body.append(this.overlay);
    this.keyHandler = (e) => { if (e.key === "Escape") this.close(); };
    window.addEventListener("keydown", this.keyHandler);
    const start = (getWidget(node, "folder")?.value || "").trim() || localStorage.getItem(LS_KEY + info.mode) || "";
    this.navigate(start, true);
  }

  close() {
    window.removeEventListener("keydown", this.keyHandler);
    this.overlay?.remove();
    this.overlay = null;
  }

  build() {
    const isLoad = this.state.mode === "load";
    const fmt = this.state.fmt;
    this.permCheck = el("input", { type: "checkbox", onchange: () => this.setPermission(this.permCheck.checked) });
    this.permNote = el("span", { class: "seqio-note" });
    this.rootsBar = el("div", { class: "seqio-roots" });
    this.pathInput = el("input", { type: "text", placeholder: "Type or paste a folder path (on the ComfyUI host) and press Enter", spellcheck: "false",
      onkeydown: (e) => { if (isEnter(e)) { e.preventDefault(); this.navigate(this.pathInput.value); } } });
    this.mkdirInput = el("input", { type: "text", placeholder: "New folder name", spellcheck: "false",
      onkeydown: (e) => { if (isEnter(e)) { e.preventDefault(); this.mkdir(); } if (e.key === "Escape") { e.stopPropagation(); this.toggleMkdir(false); } } });
    this.mkdirRow = el("div", { class: "seqio-mkdir" }, this.mkdirInput,
      el("button", { class: "seqio-btn primary", onclick: () => this.mkdir() }, "Create"),
      el("button", { class: "seqio-btn", onclick: () => this.toggleMkdir(false) }, "✕"));
    this.dirList = el("div", { class: "seqio-list" });
    this.seqList = el("div", { class: "seqio-list" });
    this.status = el("div", { class: "seqio-status" });
    this.okBtn = el("button", { class: "seqio-btn primary", onclick: () => this.accept() }, isLoad ? "Use this folder" : "Save here");
    this.mkdirBtn = el("button", { class: "seqio-btn", onclick: () => this.toggleMkdir() }, "+ New folder");
    this.upBtn = el("button", { class: "seqio-btn", title: "Parent folder", onclick: () => this.up() }, "↑ Up");

    const dlg = el("div", { class: "seqio-dlg", role: "dialog" },
      el("div", { class: "seqio-head" },
        el("h3", {}, isLoad ? `Load ${fmt} sequence — pick a folder or a sequence` : `Save ${fmt} sequence — pick the destination folder`),
        el("button", { class: "seqio-x", title: "Close (Esc)", onclick: () => this.close() }, "×")),
      el("div", { class: "seqio-perm" },
        el("label", {}, this.permCheck, "Allow any folder on this host (outside ComfyUI output/input)"),
        this.permNote),
      this.rootsBar,
      el("div", { class: "seqio-pathbar" }, this.upBtn, this.pathInput,
        el("button", { class: "seqio-btn", onclick: () => this.navigate(this.pathInput.value) }, "Go"),
        el("button", { class: "seqio-btn", title: "Refresh", onclick: () => this.navigate(this.state.path) }, "⟳"),
        this.mkdirBtn),
      el("div", { class: "seqio-body" },
        el("div", { class: "seqio-pane" }, el("div", { class: "seqio-pane-title" }, "Folders"), this.mkdirRow, this.dirList),
        el("div", { class: "seqio-pane" }, el("div", { class: "seqio-pane-title" }, isLoad ? `${fmt} sequences in this folder` : `Existing ${fmt} sequences here`), this.seqList)),
      el("div", { class: "seqio-foot" }, this.status,
        el("button", { class: "seqio-btn", onclick: () => this.close() }, "Cancel"), this.okBtn));
    this.overlay = el("div", { class: "seqio-overlay", onclick: (e) => { if (e.target === this.overlay) this.close(); } }, dlg);
  }

  // --- permisos ---------------------------------------------------------------------------
  renderPermission(cfg) {
    const locked = (cfg.locked_keys || []).includes("allow_any_path");
    this.permCheck.checked = !!cfg.allow_any_path;
    this.permCheck.disabled = locked;
    this.permNote.textContent = locked ? "Locked by config.json / environment variable."
      : cfg.allow_any_path ? "Enabled: nodes may read and write anywhere the ComfyUI process can."
        : "Off: only ComfyUI output/input/temp" + (cfg.allowed_roots?.length ? ` and ${cfg.allowed_roots.length} allowed root(s).` : ".");
    this.permNote.classList.toggle("seqio-warn", !!cfg.allow_any_path && !locked);
  }

  async setPermission(value) {
    try {
      await request("/sequence_io/config", { allow_any_path: value });
      toast(value ? "warn" : "info", "Sequence IO", value ? "Any folder on the host is now allowed." : "Access restricted to ComfyUI folders again.");
      await this.navigate(this.state.path, true);
    } catch (e) {
      this.permCheck.checked = !value;
      toast("error", "Sequence IO", String(e.message || e));
    }
  }

  // --- navegación -------------------------------------------------------------------------
  async navigate(path, silent = false) {
    this.setStatus("Loading…");
    try {
      const data = await request(`/sequence_io/browse?path=${encodeURIComponent(path || "")}&exts=${encodeURIComponent(this.state.exts)}`);
      Object.assign(this.state, { path: data.path, data, selectedSeq: null });
      if (data.config) this.renderPermission(data.config);
      if (data.path) localStorage.setItem(LS_KEY + this.state.mode, data.path);
      this.toggleMkdir(false);
      this.render(data);
    } catch (e) {
      const msg = String(e.message || e);
      if (!silent || !path) this.setStatus(msg, true);
      if (path) return this.navigate("", true); // carpeta no válida / sin permiso: volver a las raíces
    }
  }

  up() {
    if (this.state.data) this.navigate(this.state.data.parent ?? "");
  }

  setStatus(text, isError = false) {
    this.status.textContent = text;
    this.status.classList.toggle("seqio-err", isError);
  }

  render(data) {
    const isLoad = this.state.mode === "load";
    this.pathInput.value = data.path || "";
    this.upBtn.disabled = data.is_root_list;
    this.mkdirBtn.disabled = data.is_root_list || !data.can_write;
    this.okBtn.disabled = data.is_root_list || (!isLoad && !data.can_write);
    this.okBtn.textContent = isLoad ? "Use this folder" : "Save here";

    // Raíces: chips siempre actualizados (el backend los manda en cada respuesta)
    this.rootsBar.replaceChildren();
    const roots = data.roots || [];
    let active = null;
    for (const r of roots) {
      if (data.path && data.path.toLowerCase().startsWith(r.path.toLowerCase()) && (!active || r.path.length > active.path.length)) active = r;
    }
    for (const r of roots) {
      const icon = r.kind === "drive" || r.kind === "mount" ? "💽" : r.kind === "home" ? "🏠" : "📁";
      const chip = el("button", { class: "seqio-chip" + (r === active ? " active" : ""), title: r.path, onclick: () => this.navigate(r.path) }, `${icon} ${r.name}`);
      this.rootsBar.append(chip);
    }
    if (!roots.length) this.rootsBar.append(el("span", { class: "seqio-note" }, "No accessible roots."));

    // Carpetas
    this.dirList.replaceChildren();
    const entries = data.is_root_list ? roots : data.dirs;
    for (const d of entries) this.dirList.append(this.dirRow(d.name, d.path, d.kind));
    if (!entries.length) this.dirList.append(el("div", { class: "seqio-empty" }, data.is_root_list ? "No folders available. Enable 'Allow any folder' above." : "No subfolders"));

    // Secuencias
    this.seqList.replaceChildren();
    const seqs = data.sequences || [];
    for (const s of seqs) this.seqList.append(this.seqRow(s));
    if (!seqs.length) this.seqList.append(el("div", { class: "seqio-empty" }, data.is_root_list ? "Pick a root to start." : `No ${this.state.fmt} sequences in this folder.`));

    // Estado / ayuda contextual
    if (data.is_root_list) return this.setStatus("Pick a root, or type a path of the ComfyUI host.");
    const parts = [`${data.dirs.length} folder(s), ${seqs.length} sequence(s)`];
    if (!data.can_write) parts.push("read-only (outside the allowed write roots)");
    else if (!data.writable) parts.push("not writable by the ComfyUI process");
    if (!isLoad && data.can_write) {
      const template = getWidget(this.node, "filename")?.value || "frame_####";
      const start = Number(getWidget(this.node, "start_number")?.value ?? 1);
      const policy = getWidget(this.node, "existing_files")?.value || "overwrite";
      const pattern = templatePattern(template, this.state.ext);
      const clash = seqs.find((s) => s.pattern === pattern);
      parts.push(`will write ${exampleName(template, start, this.state.ext)}, …`);
      if (clash) parts.push(`⚠ ${pattern} already exists here (${clash.count} frames, ${clash.first}–${clash.last}) → existing_files = ${policy}`);
    }
    this.setStatus(parts.join(" · "));
  }

  dirRow(name, path, kind) {
    const icon = kind === "drive" || kind === "mount" ? "💽" : kind === "home" ? "🏠" : "📁";
    return el("div", { class: "seqio-dir", title: path, onclick: () => this.navigate(path) },
      el("span", {}, icon), el("span", { class: "seqio-dir-name" }, name));
  }

  seqRow(s) {
    const isLoad = this.state.mode === "load";
    const img = el("img", { class: "seqio-thumb", loading: "lazy", alt: "" });
    if (s.first_file) img.src = api.apiURL(`/sequence_io/thumb?path=${encodeURIComponent(s.first_file)}&size=224`);
    img.addEventListener("error", () => img.removeAttribute("src"));
    const range = s.first !== null && s.first !== undefined ? `${s.first}–${s.last}` : "unnumbered";
    const meta = [`${s.count} frame${s.count === 1 ? "" : "s"}`, range];
    if (s.width) meta.push(`${s.width}×${s.height}`);
    meta.push(humanBytes(s.size_bytes));
    const metaEl = el("div", { class: "seqio-seq-meta" }, meta.join(" · "));
    if (s.missing) metaEl.append(" · ", el("span", { class: "bad" }, `${s.missing} missing`));
    const row = el("div", { class: "seqio-seq" }, img,
      el("div", { class: "seqio-seq-info" }, el("div", { class: "seqio-seq-name" }, s.pattern), metaEl));
    if (isLoad) {
      row.style.cursor = "pointer";
      row.title = "Click to select, double-click to load";
      row.addEventListener("click", () => this.selectSeq(s, row));
      row.addEventListener("dblclick", () => { this.selectSeq(s, row); this.accept(); });
      row.append(el("button", { class: "seqio-btn primary", onclick: (e) => { e.stopPropagation(); this.selectSeq(s, row); this.accept(); } }, "Load"));
    } else {
      row.append(el("button", { class: "seqio-btn", title: "Set the node's filename to this sequence's name (start_number is left as is)",
        onclick: () => { setWidget(this.node, "filename", s.pattern.replace(/\.[^.]+$/, "")); this.render(this.state.data); toast("info", "Sequence IO", `filename = ${s.pattern.replace(/\.[^.]+$/, "")}`); } }, "Use name"));
    }
    return row;
  }

  selectSeq(s, row) {
    this.state.selectedSeq = s;
    for (const r of this.seqList.children) r.classList.remove("selected");
    row.classList.add("selected");
    this.okBtn.textContent = `Load ${s.pattern}`;
  }

  toggleMkdir(open) {
    const show = open === undefined ? !this.mkdirRow.classList.contains("open") : open;
    this.mkdirRow.classList.toggle("open", show);
    if (show) { this.mkdirInput.value = ""; this.mkdirInput.focus(); }
  }

  async mkdir() {
    const name = this.mkdirInput.value.trim();
    if (!name) return;
    try {
      const r = await request("/sequence_io/mkdir", { path: this.state.path, name });
      await this.navigate(r.path);
    } catch (e) {
      toast("error", "Sequence IO", String(e.message || e));
    }
  }

  accept() {
    const d = this.state.data;
    if (!d || d.is_root_list) return;
    setWidget(this.node, "folder", d.path);
    if (this.state.mode === "load") {
      const s = this.state.selectedSeq || (d.sequences?.length === 1 ? d.sequences[0] : null);
      setWidget(this.node, "pattern", s ? s.pattern : "*");
      if (!s && d.sequences?.length > 1) toast("info", "Sequence IO", `${d.sequences.length} sequences found; the longest will be loaded. Pick one to be explicit.`);
    }
    this.close();
  }
}

const browser = new FolderBrowser();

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
      if (active.includes(j)) title.append(el("button", { class: "seqio-btn", style: "padding:1px 6px", title: "Cancel",
        onclick: () => request("/sequence_io/jobs/cancel", { id: j.id }).catch(() => {}) }, "✕"));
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
    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = origCreated?.apply(this, arguments);
      // El botón va el ÚLTIMO y no se serializa: no desplaza los widgets_values de workflows guardados.
      const btn = this.addWidget("button", info.mode === "load" ? "📂 Browse sequence…" : "📁 Choose folder…", null, () => browser.open(this, info));
      btn.serialize = false;
      if (btn.options) btn.options.serialize = false;
      return r;
    };
    installSummary(nodeType, info);
  },
});
