# Automizer

An MCP server that lets Claude see and control your own Windows PC, added to claude.ai as a custom connector, together with a Chrome extension that records how manga sites work.

> **Read this first:** anyone who has your connector URL can run commands on your PC. Keep it as secret as a password, and stay in dry-run mode until you want Claude to act for real.

## Phone app
When the user says **the phone app**, they mean `phone-app/` (Android). Read `phone-app/PLAN.md` first.

## What is here

| Folder | What it is |
|---|---|
| `pcbridge/` | The MCP server: screen, mouse, keyboard and window tools, file, git and command tools for folders you approve, and a tray overlay with approval prompts and an emergency stop. See [setup and details](pcbridge/README.md). |
| `phone-app/` | Native Android companion: Home, Projects, Agents, task queue, channel chat with image attachments, wake/status checks, Agent Watch limits and reset times, PC screen/keyboard/mouse, popup teaching and automation settings. See [phone app plan](phone-app/PLAN.md). |
| `scout-extension/` | Manga Scout, a Chrome extension. It records a manga site, explores it by itself, and hands the recording to pcbridge on `127.0.0.1`. See [details](scout-extension/README.md). |
| `agent-watch-extension/` | Agent Watch, a passive Chrome extension for Claude and ChatGPT. It reports chat state and incrementally saves recent conversation context for Automizer. See [setup](pcbridge/README.md#agent-watch-chat-states-from-your-real-chrome). |
| `scout_sites/` | Helper scripts for the scouting work. |

## Why this exists

A chat assistant can tell you how to do something on your computer, but it cannot do it for you. Automizer closes that gap: Claude works on your own Windows PC, and you stay in charge of it.

## Features

- Screenshot, mouse, keyboard, window and clipboard tools
- File, git and command tools limited to folders you approve
- Tray overlay with approval prompts, an audit log and an emergency-stop hotkey
- Starts in dry-run mode, so nothing real happens until you switch it on
- Manga Scout, a Chrome extension that records how a manga site works
- Agent Watch, a passive Claude/ChatGPT monitor that incrementally saves conversation transcripts locally and exposes them to agents for handovers
- Android companion for the PC's owner-facing workflows; its Screen section provides direct remote access to the Windows desktop

## Install

You need Windows, Python 3, a tunnel such as [ngrok](https://ngrok.com/) and a claude.ai account that can add custom connectors.

```powershell
git clone https://github.com/rajaneeshacharya321/automizer.git
cd automizer\pcbridge
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pcbridge init                          # writes pcbridge.toml with your secret
.venv\Scripts\python.exe -m pcbridge set-host <hostname> --ngrok   # your tunnel host
.venv\Scripts\python.exe -m pcbridge doctor                        # checks everything
.venv\Scripts\python.exe -m pcbridge url                           # the connector URL
```

Add that URL in claude.ai as a custom connector. Treat it like a password.

**Manga Scout:** open `chrome://extensions`, turn on Developer mode, choose **Load unpacked** and pick `scout-extension`.

**Agent Watch:** in each Chrome profile used by an AI agent, open `chrome://extensions`, turn on Developer mode, choose **Load unpacked** and pick `agent-watch-extension`. Keep it enabled and allow access to `claude.ai` and `chatgpt.com`. It passively reads rendered chat turns; pcbridge keeps an unbounded local SQLite archive of captured conversations per profile/provider, with up to 100,000 characters per transcript. The default recent-history window is 100 and is editable by the owner or by each agent for its own profile. Agents can browse the date/title/URL index with `agent_chat_history`, search captured text, then fetch selected transcripts with `agent_chat_context`. It preserves turns while a page is open and can add older turns when the provider loads them into the page during scrolling; it cannot recover content the provider never renders.

## How to use

1. Start it with `.venv\Scripts\pythonw.exe pcbridge.pyw`. A tray icon appears and the server runs in **dry-run** mode.
2. Switch on **Real desktop mode** in the tray menu when you are ready.
3. Ask Claude to do something on your PC, and answer the approval prompts.
4. Press `Ctrl+Alt+Insert` to stop everything; `Ctrl+Alt+Shift+Insert` resets it.

## License

[MIT](LICENSE), copyright 2026 Rajaneesh Acharya.
