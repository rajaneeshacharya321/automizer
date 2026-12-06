"use strict";
/*
 * pcbridge VS Code bridge.
 *
 * Lets the local pcbridge server ask THIS window read-only questions (active editor, problems, symbols, definition,
 * references, hover), so pcbridge can answer like LocalBridge did. Rules:
 *  - it listens on 127.0.0.1 only and wants a random bearer token; requests that carry an Origin header (web pages) or a
 *    foreign Host header are refused;
 *  - it only talks about files inside this window's workspace folders;
 *  - it never edits a file and never runs a command.
 * The window announces itself in <announce folder>/<id>.json (port, token, folders, last focus): pcbridge reads that file.
 */
const vscode = require("vscode");
const http = require("http");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const VERSION = "0.1.0";
const MAX_BODY = 1024 * 1024;
const MAX_ITEMS = 3000;
const MAX_REFERENCES = 500;
const MAX_SELECTION = 20000;
const SEVERITY = ["error", "warning", "info", "hint"];      // index = vscode.DiagnosticSeverity
const WINDOWS = process.platform === "win32";

let state = null;                                           // set while the bridge is running

// ---- paths: only files inside this window's workspace folders are ever mentioned ------------------------------------
function norm(p) {
  const resolved = path.resolve(p);
  return WINDOWS ? resolved.toLowerCase() : resolved;
}

function folders() {
  return (vscode.workspace.workspaceFolders || []).filter((f) => f.uri.scheme === "file").map((f) => f.uri.fsPath);
}

function within(file, dir) {
  const f = norm(file);
  const d = norm(dir);
  return f === d || f.startsWith(d.endsWith(path.sep) ? d : d + path.sep);
}

function allowed(file) {
  return folders().some((d) => within(file, d));
}

function fileUri(p) {
  const file = p && p.file;
  if (typeof file !== "string" || !path.isAbsolute(file)) throw new Error("file must be an absolute path");
  if (!allowed(file)) throw new Error("that file is not inside this window's workspace folders");
  return vscode.Uri.file(file);
}

function position(p) {
  const line = Number(p.line);
  const character = Number(p.character);
  if (!Number.isInteger(line) || !Number.isInteger(character) || line < 1 || character < 1) {
    throw new Error("line and character must be integers starting at 1");
  }
  return new vscode.Position(line - 1, character - 1);
}

// ---- turning VS Code results into plain JSON (1-based lines and columns) --------------------------------------------
function locations(found, limit) {
  const out = [];
  for (const x of found || []) {
    const uri = x.targetUri || x.uri;                       // LocationLink or Location
    const range = x.targetSelectionRange || x.targetRange || x.range;
    if (!uri || !range || uri.scheme !== "file") continue;
    out.push({ file: uri.fsPath, line: range.start.line + 1, character: range.start.character + 1 });
    if (out.length >= limit) break;
  }
  return out;
}

function hoverText(hovers) {
  const parts = [];
  for (const h of hovers || []) {
    const contents = Array.isArray(h.contents) ? h.contents : [h.contents];
    for (const c of contents) {
      if (!c) continue;
      if (typeof c === "string") parts.push(c);
      else if (typeof c.value === "string") parts.push(c.language ? "```" + c.language + "\n" + c.value + "\n```" : c.value);
    }
  }
  return parts.map((s) => s.trim()).filter(Boolean);
}

// ---- what pcbridge may ask (all read-only) --------------------------------------------------------------------------
const methods = {
  async ping() {
    return { version: VERSION, folders: folders() };
  },

  async activeEditor() {
    const ed = vscode.window.activeTextEditor;
    if (!ed || ed.document.uri.scheme !== "file") return null;
    const sel = ed.selection;
    return {
      file: ed.document.uri.fsPath,
      languageId: ed.document.languageId,
      isDirty: !!ed.document.isDirty,
      line: sel.active.line + 1,
      character: sel.active.character + 1,
      selectedText: sel.isEmpty ? "" : String(ed.document.getText(sel)).slice(0, MAX_SELECTION),
      selStartLine: sel.start.line + 1,
      selEndLine: sel.end.line + 1,
    };
  },

  async diagnostics(p) {
    const base = p && p.path ? String(p.path) : "";
    const found = [];
    for (const [uri, list] of vscode.languages.getDiagnostics()) {
      if (uri.scheme !== "file" || !allowed(uri.fsPath)) continue;
      if (base && !within(uri.fsPath, base)) continue;
      for (const d of list) {
        found.push({
          file: uri.fsPath,
          line: d.range.start.line + 1,
          character: d.range.start.character + 1,
          severity: SEVERITY[d.severity] || "info",
          message: String(d.message).slice(0, 1000),
          source: typeof d.source === "string" ? d.source : "",
        });
      }
    }
    found.sort((a, b) => SEVERITY.indexOf(a.severity) - SEVERITY.indexOf(b.severity)
      || a.file.localeCompare(b.file) || a.line - b.line);
    return found.slice(0, MAX_ITEMS);
  },

  async documentSymbols(p) {
    const uri = fileUri(p);
    await vscode.workspace.openTextDocument(uri);           // so the language server knows the file
    const found = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", uri);
    const out = [];
    const walk = (list, depth) => {
      for (const s of list || []) {
        if (out.length >= MAX_ITEMS) return;
        const range = s.selectionRange || s.range || (s.location && s.location.range);
        if (!range) continue;
        out.push({ name: String(s.name), kind: vscode.SymbolKind[s.kind] || "Symbol", line: range.start.line + 1, depth });
        walk(s.children, depth + 1);
      }
    };
    walk(found, 0);
    return out;
  },

  async definition(p) {
    const uri = fileUri(p);
    const pos = position(p);
    await vscode.workspace.openTextDocument(uri);
    return locations(await vscode.commands.executeCommand("vscode.executeDefinitionProvider", uri, pos), MAX_ITEMS);
  },

  async references(p) {
    const uri = fileUri(p);
    const pos = position(p);
    await vscode.workspace.openTextDocument(uri);
    return locations(await vscode.commands.executeCommand("vscode.executeReferenceProvider", uri, pos), MAX_REFERENCES);
  },

  async hover(p) {
    const uri = fileUri(p);
    const pos = position(p);
    await vscode.workspace.openTextDocument(uri);
    return hoverText(await vscode.commands.executeCommand("vscode.executeHoverProvider", uri, pos));
  },
};

// ---- the local HTTP endpoint ----------------------------------------------------------------------------------------
function tokenOk(header, token) {
  const m = /^Bearer (.+)$/.exec(String(header || ""));
  if (!m) return false;
  const given = Buffer.from(m[1]);
  const wanted = Buffer.from(token);
  return given.length === wanted.length && crypto.timingSafeEqual(given, wanted);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        reject(new Error("request too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function handler(token, getPort) {
  return async (req, res) => {
    const send = (status, body) => {
      const text = JSON.stringify(body);
      res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(text) });
      res.end(text);
    };
    try {
      const host = String(req.headers.host || "").toLowerCase();
      const port = getPort();
      if (req.headers.origin || (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`)) {
        return send(403, { ok: false, error: "forbidden" });
      }
      if (req.method !== "POST" || req.url !== "/rpc") return send(404, { ok: false, error: "not found" });
      if (!tokenOk(req.headers.authorization, token)) return send(401, { ok: false, error: "unauthorized" });
      let msg;
      try {
        msg = JSON.parse(await readBody(req));
      } catch (e) {
        return send(400, { ok: false, error: "bad request" });
      }
      const name = msg && msg.method;
      if (typeof name !== "string" || !Object.prototype.hasOwnProperty.call(methods, name)) {
        return send(200, { ok: false, error: `unknown method '${String(name).slice(0, 40)}'` });
      }
      try {
        return send(200, { ok: true, result: await methods[name]((msg && msg.params) || {}) });
      } catch (e) {
        return send(200, { ok: false, error: String((e && e.message) || e).slice(0, 500) });
      }
    } catch (e) {
      try {
        send(500, { ok: false, error: "internal error" });
      } catch (ignored) { /* the connection is gone */ }
    }
  };
}

// ---- announcing this window ----------------------------------------------------------------------------------------
function announceDir() {
  const configured = vscode.workspace.getConfiguration("pcbridge").get("announceFolder", "");
  return configured ? String(configured) : path.join(os.homedir(), ".pcbridge", "vscode");
}

function writeAnnouncement() {
  if (!state) return;
  const data = JSON.stringify({
    port: state.port, token: state.token, folders: folders(), lastFocused: state.lastFocused,
    pid: process.pid, version: VERSION,
  });
  try {
    fs.mkdirSync(state.dir, { recursive: true });
    const tmp = state.file + ".tmp";
    fs.writeFileSync(tmp, data, { encoding: "utf8", mode: 0o600 });
    try {
      fs.renameSync(tmp, state.file);
    } catch (e) {                                           // pcbridge may be reading the file right now
      fs.writeFileSync(state.file, data, { encoding: "utf8", mode: 0o600 });
      fs.rmSync(tmp, { force: true });
    }
  } catch (e) {
    console.error("pcbridge: cannot write the announcement file:", e);
  }
}

function removeStale(dir, keep) {
  let names = [];
  try {
    names = fs.readdirSync(dir);
  } catch (e) {
    return;
  }
  for (const name of names) {
    const file = path.join(dir, name);
    if (file === keep || !name.endsWith(".json")) continue;
    try {
      const pid = Number(JSON.parse(fs.readFileSync(file, "utf8")).pid);
      if (Number.isInteger(pid) && pid > 0) process.kill(pid, 0);       // throws ESRCH when nothing runs under that pid
    } catch (e) {
      if (e && e.code === "ESRCH") {
        try { fs.unlinkSync(file); } catch (ignored) { /* already gone */ }
      }
    }
  }
}

function stop() {
  if (!state) return;
  const s = state;
  state = null;
  try { s.server.close(); } catch (e) { /* not listening */ }
  try { fs.unlinkSync(s.file); } catch (e) { /* already gone */ }
}

async function activate(context) {
  const s = {
    server: http.createServer(),
    token: crypto.randomBytes(24).toString("hex"),
    dir: announceDir(),
    port: 0,
    file: "",
    lastFocused: Date.now(),
  };
  s.server.on("request", handler(s.token, () => s.port));
  await new Promise((resolve, reject) => {
    s.server.once("error", reject);
    s.server.listen(0, "127.0.0.1", resolve);
  });
  s.port = s.server.address().port;
  s.file = path.join(s.dir, `${process.pid}-${crypto.randomBytes(3).toString("hex")}.json`);
  state = s;
  removeStale(s.dir, s.file);
  writeAnnouncement();
  context.subscriptions.push(
    vscode.workspace.onDidChangeWorkspaceFolders(() => writeAnnouncement()),
    vscode.window.onDidChangeWindowState((w) => {
      if (w.focused) {
        s.lastFocused = Date.now();
        writeAnnouncement();
      }
    }),
    vscode.commands.registerCommand("pcbridge.showStatus", () => {
      vscode.window.showInformationMessage(
        `pcbridge bridge listens on 127.0.0.1:${s.port} and announces itself in ${s.file}. Folders: ${folders().join(", ") || "(none)"}`);
    }),
    { dispose: stop },
  );
}

function deactivate() {
  stop();
}

module.exports = { activate, deactivate };
