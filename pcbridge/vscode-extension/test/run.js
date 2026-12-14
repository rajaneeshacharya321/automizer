"use strict";
// Tests for extension.js against a fake `vscode` module. Needs Node, or VS Code's own Node:
//   Code.exe with the environment variable ELECTRON_RUN_AS_NODE=1  (tests/test_code.py finds one of the two).
//   node run.js                          self-test, exit code 0 = everything passed
//   node run.js serve <registry> <root>  activate the extension against the fake and stay alive (tests/test_code.py talks to it)
const Module = require("module");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const assert = require("node:assert");
const { build } = require("./fake-vscode.js");

async function start(root, registry) {
  const fake = build(root, registry);
  const load = Module._load;
  Module._load = function (request, ...rest) {
    return request === "vscode" ? fake : load.call(this, request, ...rest);
  };
  const ext = require("../extension.js");
  await ext.activate({ subscriptions: [] });
  return { ext, fake };
}

function rpc(ann, method, params, { token = ann.token, headers = {}, url = "/rpc" } = {}) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify({ method, params });
    const all = { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(body), ...headers };
    if (token !== null) all.Authorization = `Bearer ${token}`;
    const req = http.request({ host: "127.0.0.1", port: ann.port, path: url, method: "POST", headers: all }, (res) => {
      let text = "";
      res.on("data", (chunk) => { text += chunk; });
      res.on("end", () => {
        try { resolve({ status: res.statusCode, body: JSON.parse(text) }); } catch (e) { resolve({ status: res.statusCode, body: text }); }
      });
    });
    req.on("error", reject);
    req.end(body);
  });
}

async function selfTest() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "pcbridge-ext-"));
  const root = path.join(tmp, "proj");
  const registry = path.join(tmp, "registry");
  fs.mkdirSync(root);
  const a = path.join(root, "a.py");
  const b = path.join(root, "b.py");
  try {
    const { ext, fake } = await start(root, registry);
    const jsons = () => fs.readdirSync(registry).filter((n) => n.endsWith(".json"));
    assert.strictEqual(jsons().length, 1, "one announcement file");
    const ann = JSON.parse(fs.readFileSync(path.join(registry, jsons()[0]), "utf8"));
    assert.deepStrictEqual(ann.folders.map((f) => f.toLowerCase()), [root.toLowerCase()]);
    assert.ok(ann.token.length >= 32 && ann.port > 0 && ann.lastFocused > 0);

    const ok = async (method, params) => {
      const r = await rpc(ann, method, params);
      assert.strictEqual(r.status, 200);
      assert.strictEqual(r.body.ok, true, JSON.stringify(r.body));
      return r.body.result;
    };
    const bad = async (method, params, pattern) => {
      const r = await rpc(ann, method, params);
      assert.strictEqual(r.status, 200);
      assert.strictEqual(r.body.ok, false, `${method} should have failed`);
      assert.match(r.body.error, pattern);
    };

    // callers that must be refused
    assert.strictEqual((await rpc(ann, "ping", {}, { token: null })).status, 401);
    assert.strictEqual((await rpc(ann, "ping", {}, { token: "wrong" })).status, 401);
    assert.strictEqual((await rpc(ann, "ping", {}, { headers: { Origin: "https://evil.example" } })).status, 403);
    assert.strictEqual((await rpc(ann, "ping", {}, { headers: { Host: "evil.example" } })).status, 403);
    assert.strictEqual((await rpc(ann, "ping", {}, { url: "/other" })).status, 404);
    for (const name of ["nope", "__proto__", "toString", "constructor"]) await bad(name, {}, /unknown method/);

    assert.strictEqual((await ok("ping", {})).version, "0.1.0");

    assert.deepStrictEqual(await ok("activeEditor", {}), {
      file: a, languageId: "python", isDirty: true, line: 2, character: 1, selectedText: "x = 1", selStartLine: 2, selEndLine: 2,
    });

    // errors first, then warnings, then hints; the file outside the folders never shows up
    const rows = (list) => list.map((d) => [path.basename(d.file), d.line, d.character, d.severity, d.message, d.source]);
    assert.deepStrictEqual(rows(await ok("diagnostics", {})), [
      ["a.py", 1, 7, "error", "bad thing", "fake"], ["b.py", 3, 5, "warning", "careful", "fake"], ["a.py", 2, 1, "hint", "just a hint", ""]]);
    assert.deepStrictEqual(rows(await ok("diagnostics", { path: b })), [["b.py", 3, 5, "warning", "careful", "fake"]]);

    assert.deepStrictEqual(await ok("documentSymbols", { file: a }), [
      { name: "Outer", kind: "Class", line: 1, depth: 0 }, { name: "inner", kind: "Method", line: 2, depth: 1 }]);

    const at = { file: a, line: 1, character: 7 };
    assert.deepStrictEqual(await ok("definition", at), [{ file: a, line: 1, character: 7 }, { file: b, line: 3, character: 5 }]);
    assert.ok(fake.calls.some((c) => c[0] === "vscode.executeDefinitionProvider" && c[1][1] === "0:6"), "positions are sent 0-based");
    assert.deepStrictEqual(await ok("references", at), [
      { file: a, line: 1, character: 7 }, { file: a, line: 2, character: 9 }, { file: b, line: 1, character: 1 }]);
    assert.deepStrictEqual(await ok("hover", at), ["```python\n(class) Outer\n```", "Docs for **Outer**", "plain text"]);
    assert.ok(fake.calls.some((c) => c[0] === "openTextDocument" && c[1] === a), "the file is opened for the language server");

    // only files inside this window's folders, only sane positions
    await bad("documentSymbols", { file: path.join(tmp, "elsewhere", "x.py") }, /not inside/);
    await bad("documentSymbols", { file: root + "2" + path.sep + "x.py" }, /not inside/);        // sibling with the same prefix
    await bad("references", { file: path.join(root, "..", "elsewhere", "x.py"), line: 1, character: 1 }, /not inside/);
    await bad("definition", { file: "relative.py", line: 1, character: 1 }, /absolute/);
    await bad("hover", { file: a, line: 0, character: 1 }, /starting at 1/);
    await bad("hover", { file: a, line: 1.5, character: 1 }, /starting at 1/);

    ext.deactivate();
    assert.strictEqual(jsons().length, 0, "announcement removed on deactivate");
    console.log("OK: extension self-test passed");
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

async function serve(registry, root) {
  await start(root, registry);
  console.log("serving");
  setInterval(() => {}, 60000);
}

const [mode, registry, root] = process.argv.slice(2);
(mode === "serve" ? serve(registry, root) : selfTest().then(() => process.exit(0)))
  .catch((e) => {
    console.error((e && e.stack) || e);
    process.exit(1);
  });
