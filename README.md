# Automizer

An MCP server that lets Claude see and control your own Windows PC, added to claude.ai as a custom connector, together with a Chrome extension that records how manga sites work.

> **Read this first:** anyone who has your connector URL can run commands on your PC. Keep it as secret as a password, and stay in dry-run mode until you want Claude to act for real.

## What is here

| Folder | What it is |
|---|---|
| `pcbridge/` | The MCP server: screen, mouse, keyboard and window tools, file, git and command tools for folders you approve, and a tray overlay with approval prompts and an emergency stop. See [setup and details](pcbridge/README.md). |
| `scout-extension/` | Manga Scout, a Chrome extension. It records a manga site, explores it by itself, and hands the recording to pcbridge on `127.0.0.1`. See [details](scout-extension/README.md). |
| `scout_sites/` | Helper scripts for the scouting work. |

## License

[MIT](LICENSE), copyright 2026 Rajaneesh Acharya.
