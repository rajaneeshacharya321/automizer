"use strict";
// Just enough of the `vscode` API for extension.js to run under plain Node. Tests only, never shipped in the .vsix.
const path = require("path");

const KIND_NAMES = ["File", "Module", "Namespace", "Package", "Class", "Method", "Property", "Field", "Constructor",
  "Enum", "Interface", "Function", "Variable", "Constant", "String", "Number", "Boolean", "Array", "Object", "Key",
  "Null", "EnumMember", "Struct", "Event", "Operator", "TypeParameter"];

function build(root, registry) {
  const SymbolKind = {};
  KIND_NAMES.forEach((name, i) => { SymbolKind[name] = i; SymbolKind[i] = name; });
  const Uri = { file: (p) => ({ scheme: "file", fsPath: p }) };
  class Position {
    constructor(line, character) { this.line = line; this.character = character; }
  }
  const range = (l1, c1, l2, c2) => ({ start: new Position(l1, c1), end: new Position(l2, c2) });

  const a = Uri.file(path.join(root, "a.py"));
  const b = Uri.file(path.join(root, "b.py"));
  const elsewhere = Uri.file(path.join(path.dirname(root), "elsewhere", "x.py"));
  const calls = [];

  const answers = {
    "vscode.executeDocumentSymbolProvider": () => [
      { name: "Outer", kind: SymbolKind.Class, range: range(0, 0, 4, 0), selectionRange: range(0, 6, 0, 11),
        children: [{ name: "inner", kind: SymbolKind.Method, range: range(1, 4, 2, 0), selectionRange: range(1, 8, 1, 13), children: [] }] },
    ],
    // one Location, one LocationLink, one result that is not a file (must be dropped)
    "vscode.executeDefinitionProvider": () => [
      { uri: a, range: range(0, 6, 0, 11) },
      { targetUri: b, targetRange: range(2, 0, 3, 0), targetSelectionRange: range(2, 4, 2, 9) },
      { uri: { scheme: "untitled", fsPath: "Untitled-1" }, range: range(0, 0, 0, 1) },
    ],
    "vscode.executeReferenceProvider": () => [
      { uri: a, range: range(0, 6, 0, 11) }, { uri: a, range: range(1, 8, 1, 13) }, { uri: b, range: range(0, 0, 0, 5) },
    ],
    "vscode.executeHoverProvider": () => [
      { contents: [{ language: "python", value: "(class) Outer" }, { value: "Docs for **Outer**" }, "plain text"] },
    ],
  };

  return {
    calls,
    SymbolKind,
    Uri,
    Position,
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    workspace: {
      workspaceFolders: [{ uri: Uri.file(root) }],
      getConfiguration: () => ({ get: (key, fallback) => (key === "announceFolder" ? registry : fallback) }),
      openTextDocument: async (uri) => { calls.push(["openTextDocument", uri.fsPath]); return { uri }; },
      onDidChangeWorkspaceFolders: () => ({ dispose() {} }),
    },
    window: {
      state: { focused: true },
      activeTextEditor: {
        document: { uri: a, languageId: "python", isDirty: true, getText: () => "x = 1" },
        selection: { isEmpty: false, active: new Position(1, 0), start: new Position(1, 0), end: new Position(1, 5) },
      },
      onDidChangeWindowState: () => ({ dispose() {} }),
      showInformationMessage: async () => undefined,
    },
    languages: {
      getDiagnostics: () => [
        [a, [{ range: range(0, 6, 0, 11), message: "bad thing", severity: 0, source: "fake" },
          { range: range(1, 0, 1, 1), message: "just a hint", severity: 3 }]],
        [b, [{ range: range(2, 4, 2, 5), message: "careful", severity: 1, source: "fake" }]],
        [elsewhere, [{ range: range(0, 0, 0, 1), message: "not in this window's folders", severity: 0 }]],
      ],
    },
    commands: {
      registerCommand: () => ({ dispose() {} }),
      executeCommand: async (name, ...args) => {
        calls.push([name, args.map((x) => (x && x.fsPath) || (x && x.line !== undefined ? `${x.line}:${x.character}` : String(x)))]);
        return answers[name] ? answers[name]() : [];
      },
    },
  };
}

module.exports = { build };
