// Read-only: looks at the page and reports. It never clicks, types or navigates.
// The block lets the script be injected again into a tab that already ran an older copy.
{
// Chat text must not look like a notice: messages, titles, links, lists and documents are all skipped.
const SKIP = '[data-testid="user-message"], [data-message-author-role="user"], ' +
  '[data-message-author-role="assistant"], [data-testid="conversation-turn"], ' +
  '[data-is-streaming], .sr-only, h1, h2, h3, a, button, pre, code, table, li, blockquote, nav, ' +
  '[contenteditable="true"], textarea, script, style';
const LIMIT = /out of (free |extra )?(messages|usage)|out of (free|extra)\s*$|run out of (free |extra )?(messages|usage)|(reached|hit) (your|the|our) ((free|plus|pro|team|max|plan|usage|message|rate|chat|daily|weekly|monthly|session|hourly|\d+-hour|opus|sonnet|fable|current) ){0,3}limit|(?:usage|message|rate|daily|weekly|session|\d+-hour) limit (has been )?(reached|exceeded)|limit has been reached|usage returns at|messages return\b|limit (will )?resets? (at|in)|try again (after|at)\b/i;
// ChatGPT names the model/plan before "limit" (for example, "You've reached the GPT-5.6 limit").
// Keep this separate from the broader Claude wording and only trust it in UI notice surfaces.
const CHATGPT_LIMIT = /(?:you(?:'|’)ve|you have)\s+(?:reached|hit|exceeded)\s+(?:the\s+)?(?:[\w.-]+\s+){0,3}(?:usage\s+)?limit|(?:your|the)\s+(?:[\w.-]+\s+){0,3}(?:usage\s+)?limit\s+(?:has been\s+)?(?:reached|exceeded)|(?:out of|run out of)\s+(?:free\s+|extra\s+)?messages|(?:message|usage) limit\s+(?:reached|exceeded)|try again\s+(?:after|at)\b/i;
// A heads-up or a side limit: the chat can still be used.
const WARNING = /approaching|nearing|close to|running low|\b[1-9]\d?%|\b[1-9]\d* (\w+ )?(left|remaining)\b|(upload|attachment|file|image)( generation)? limit/i;
const STOP = /^stop( (response|generating|streaming|answering))?$/i;   // not "Stop dictation"
const LONGEST = 250;   // a banner is short; longer text is a document or a chat

function notice() {
  // ChatGPT presents account/model limits in alerts, dialogs and usage panels. Do not
  // parse assistant/user conversation turns as account state: they may quote a limit.
  if (location.hostname === "chatgpt.com") {
    const surfaces = [...document.querySelectorAll(
      '[role="alert"], [role="dialog"], [aria-live="polite"], [aria-live="assertive"], ' +
      '[data-testid*="limit" i], [data-testid*="usage" i], [class*="limit" i], [class*="usage" i]'
    )].filter(el => el.getClientRects().length &&
      !el.closest('[data-message-author-role="assistant"], [data-message-author-role="user"], [data-testid="conversation-turn"], [data-testid="user-message"]'));
    const candidates = surfaces.map(el => (el.innerText || "").replace(/\s+/g, " ").trim())
      .filter(text => text && text.length <= LONGEST && CHATGPT_LIMIT.test(text) && !WARNING.test(text));
    if (candidates.length) return candidates.sort((a, b) => a.length - b.length)[0];
  }
  // Claude's free-message notice can split the key phrase across an inline link:
  // "You are out of free " + <a>messages</a> + " until tomorrow at 12:15 AM".
  // A text-node walk cannot match that phrase. Read the smallest visible UI element's
  // combined text instead, while excluding conversation content.
  if (location.hostname === "claude.ai") {
    const excluded = '[data-message-author-role="assistant"], [data-message-author-role="user"], ' +
      '[data-testid="conversation-turn"], [data-testid="user-message"], [data-testid="user-message-container"]';
    const candidates = [...document.querySelectorAll("p, span, div, [role='alert'], [role='dialog']")]
      .filter(el => el.getClientRects().length && !el.closest(excluded))
      .map(el => (el.innerText || "").replace(/\s+/g, " ").trim())
      .filter(text => text && text.length <= LONGEST && LIMIT.test(text) && !WARNING.test(text));
    if (candidates.length) return candidates.sort((a, b) => a.length - b.length)[0];
  }
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (!LIMIT.test(n.textContent) && !(location.hostname === "chatgpt.com" && CHATGPT_LIMIT.test(n.textContent))) continue;
    const el = n.parentElement;
    if (!el || el.closest(SKIP) || !el.getClientRects().length) continue;
    let text = (el.closest('p, [role="alert"], [data-testid*="limit"], [class*="limit"]') || el.closest("div") || el).innerText.replace(/\s+/g, " ").trim();
    // In a popup the box holds prices and features too: take just the sentence's paragraph.
    if (text.length > LONGEST) text = (el.closest("p") || el).innerText.replace(/\s+/g, " ").trim();
    if (text.length > LONGEST || WARNING.test(text) || /^(you said|claude responded):/i.test(text)) continue;
    return text;
  }
  return "";
}

// "Over 90% of your 5-hour limit used · Resets at ...": the chat still works, so this never means limited.
function nearLimit() {
  const el = document.querySelector('[data-testid="near-limit-reply-line"]');
  return el && el.getClientRects().length ? el.innerText.replace(/\s+/g, " ").trim().slice(0, LONGEST) : "";
}

// The last reply is sent only for a chat that Automizer's wake message started. Other chats are never read out.
function lastReply() {
  const first = document.querySelector('[data-testid="user-message"], [data-message-author-role="user"]');
  if (!first || !/log in to Automizer as /i.test(first.innerText)) return "";
  const all = document.querySelectorAll('.font-claude-response, .font-claude-message, [data-message-author-role="assistant"]');
  return all.length ? all[all.length - 1].innerText.replace(/\s+/g, " ").trim().slice(-300) : "";
}

// Capture the visible conversation so a replacement agent can resume with the actual
// discussion, not just the last assistant sentence. This is local to Automizer; it is
// never sent to a third-party service. Keep a bounded snapshot to avoid huge reports.
function conversation() {
  if (!isChatPage()) return { title: "", context: "", links: [] };
  const links = [...document.querySelectorAll('a[href*="/chat/"], a[href*="/c/"]')]
    .filter(a => a.getClientRects().length)
    .map(a => ({ url: new URL(a.getAttribute("href"), location.origin).origin + new URL(a.getAttribute("href"), location.origin).pathname,
      title: (a.innerText || a.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim().slice(0, 180) }))
    .filter((item, index, all) => item.url && all.findIndex(x => x.url === item.url) === index).slice(0, 100);
  const cleanText = el => (el.innerText || el.textContent || "")
    .replace(/[\u200B-\u200D\uFEFF]/g, "")
    .replace(/\r/g, "")
    .split("\n")
    .map(line => line.trimEnd())
    .filter(line => !/^(Copy|Edit|Share|Good response|Bad response|Read aloud|Search|Reasoned for.*|Thought for.*|Stopped thinking|Thinking|Sources|Do you like this personality\?)$/i.test(line.trim()))
    .join("\n").trim();
  const turns = [];
  const addTurn = (el, role, stableId = "") => {
    if (!el || !el.getClientRects().length) return;
    let value = cleanText(el);
    if (location.hostname === "claude.ai") {
      value = value.replace(/^(?:You said|Claude responded):\s*/i, "");
    }
    if (!value) return;
    turns.push({ role, key: `${role}:${stableId || `text:${value}`}`, value, element: el });
  };

  if (location.hostname === "chatgpt.com") {
    // ChatGPT's current DOM no longer exposes data-message-author-role or
    // data-testid="conversation-turn". User prompts have a bubble plus a stable
    // accepted-prompt/search key on an ancestor; assistant messages have UUIDs.
    const userBubbles = [...document.querySelectorAll('[data-user-message-bubble="true"]')];
    const legacyUsers = userBubbles.length ? [] : [...document.querySelectorAll(
      '[data-message-author-role="user"], [data-testid="user-message"]'
    )];
    for (const el of userBubbles.length ? userBubbles : legacyUsers) {
      const identity = el.closest(
        "[data-content-search-unit-key], [data-chatgpt-search-unit-key], " +
        "[data-chatgpt-search-message-ids], [data-accepted-prompt-id]"
      );
      const stableId = identity?.getAttribute("data-content-search-unit-key") ||
        identity?.getAttribute("data-chatgpt-search-unit-key") ||
        identity?.getAttribute("data-chatgpt-search-message-ids") ||
        identity?.getAttribute("data-accepted-prompt-id") || el.id;
      addTurn(el, "user", stableId);
    }

    let assistantNodes = [...document.querySelectorAll('[data-dil-message-id][data-dil-response]')];
    if (!assistantNodes.length) assistantNodes = [...document.querySelectorAll(
      '[data-message-author-role="assistant"], [data-markdown-text-style="assistant-message"]'
    )];
    for (const el of assistantNodes) {
      addTurn(el, "assistant", el.getAttribute("data-dil-message-id") ||
        el.getAttribute("data-message-id") || el.id);
    }
  } else {
    // Claude renders each logical turn inside a transcript-row. Capture that wrapper
    // rather than only the inner user/assistant bubble: user rows can also contain
    // pasted-text/file attachments that are siblings of the user-message node.
    const transcriptRows = [...document.querySelectorAll('[data-testid="transcript-row"]')];
    if (transcriptRows.length) {
      for (const el of transcriptRows) {
        const value = cleanText(el);
        const role = /^(?:You said|You):\s*/i.test(value) ? "user" :
          /^(?:Claude responded|Claude):\s*/i.test(value) ? "assistant" : "";
        if (!role) continue;
        // data-index is the provider's virtual-list index and remains stable while
        // rows are mounted/unmounted. Prefer a real message key if the provider adds one.
        const stableId = el.getAttribute("data-turn-key") ||
          el.getAttribute("data-message-id") ||
          el.getAttribute("data-index") ||
          el.getAttribute("data-rs-index") || el.id;
        addTurn(el, role, stableId);
      }
    } else {
      // Compatibility fallback for older Claude DOMs without transcript-row wrappers.
      const nodes = [...document.querySelectorAll(
        '[data-testid="user-message"], [data-testid="assistant-message"], ' +
        '.font-claude-response, .font-claude-message, ' +
        '[data-message-author-role="user"], [data-message-author-role="assistant"]'
      )];
      for (const el of nodes) {
        const role = el.getAttribute("data-message-author-role") ||
          el.querySelector("[data-message-author-role]")?.getAttribute("data-message-author-role") ||
          (el.matches('[data-testid="user-message"]') ? "user" :
            (el.matches('[data-testid="assistant-message"], .font-claude-response, .font-claude-message') ? "assistant" : ""));
        if (role !== "user" && role !== "assistant") continue;
        const stableId = el.getAttribute("data-turn-key") ||
          el.getAttribute("data-message-id") || el.id;
        addTurn(el, role, stableId);
      }
    }
  }

  // Merge in document order. Stable message IDs let us update a streaming answer
  // without duplicating it and keep old turns when the site virtualizes them away.
  turns.sort((a, b) => {
    if (a.element === b.element) return 0;
    const position = a.element.compareDocumentPosition(b.element);
    return position & Node.DOCUMENT_POSITION_FOLLOWING ? -1 :
      position & Node.DOCUMENT_POSITION_PRECEDING ? 1 : 0;
  });
  // Keep a page-lifetime transcript. ChatGPT sometimes virtualizes older turns out
  // of the DOM, so retain each user prompt and each completed assistant answer as
  // soon as it appears. If older turns are loaded later, insert them before the
  // next already-known turn rather than appending them to the end.
  const currentUrl = location.origin + location.pathname;
  if (transcriptUrl !== currentUrl) {
    transcriptUrl = currentUrl;
    transcriptTurns = [];
    transcriptKeys = new Map();
  }
  turns.forEach((turn, index) => {
    const existing = transcriptKeys.get(turn.key);
    if (existing !== undefined) {
      transcriptTurns[existing] = turn;
      return;
    }
    let insertAt = transcriptTurns.length;
    for (let next = index + 1; next < turns.length; next++) {
      const nextPosition = transcriptKeys.get(turns[next].key);
      if (nextPosition !== undefined) {
        insertAt = nextPosition;
        break;
      }
    }
    transcriptTurns.splice(insertAt, 0, turn);
    for (const [knownKey, position] of transcriptKeys) {
      if (position >= insertAt) transcriptKeys.set(knownKey, position + 1);
    }
    transcriptKeys.set(turn.key, insertAt);
  });
  const context = transcriptTurns.map(turn => `${turn.role}: ${turn.value}`).join("\n\n").slice(-100000);
  return { title: (document.title || "").replace(/\s+/g, " ").slice(0, 180), context, links };
}

function isChatPage() {
  const path = location.pathname;
  return location.hostname === "claude.ai"
    ? /^\/(chat\/[^/]+|new)\/?$/.test(path)
    : /^\/(c\/[^/]+)?$/.test(path) || path === "/";
}

function read() {
  const buttons = [...document.querySelectorAll("button")].filter(b => b.getClientRects().length);
  const label = b => (b.getAttribute("aria-label") || b.innerText || "").trim();
  const limit = notice();
  let state = "unknown";
  if (/\/(log-?in|sign-?in|sign-?up|auth)\b/i.test(location.pathname)) state = "login";
  else if (/^(just a moment|attention required|security check)/i.test(document.title)) state = "verification";
  else if (buttons.some(b => /^(allow|always allow|allow once|allow for this chat)\b/i.test(label(b)))) state = "approval";
  else if (document.querySelector('[data-is-streaming="true"]') || buttons.some(b => STOP.test(label(b)))) state = "replying";   // writing beats a notice left on the page
  else if (limit) state = "limited";
  else if (document.querySelector('[contenteditable="true"], textarea')) state = "quiet";
  const chat = conversation();
  return { state, notice: limit, near: nearLimit(), last: lastReply(), hits: limit ? hits : [],
    url: location.origin + location.pathname, title: chat.title, context: chat.context, chat_links: chat.links,
    chat_page: isChatPage() };
}

let hits = [];   // exact reset times from reset_hook.js
window.addEventListener("message", e => {
  if (e.source === window && e.origin === location.origin && Array.isArray(e.data?.agentWatchHits)) hits = e.data.agentWatchHits;
});

const timer = setInterval(send, 5000);
// Chrome slows timers in background tabs to once a minute; page changes are still seen at once.
let sent = 0, lastContextSignature = "", transcriptUrl = "", transcriptTurns = [], transcriptKeys = new Map();
const observer = new MutationObserver(() => { if (Date.now() - sent > 3000) send(); });
observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-is-streaming", "aria-label"] });
function send() {
  sent = Date.now();
  try {
    const report = read();
    if (report.chat_page) {
      const signature = report.title + "\u0000" + report.context + "\u0000" + JSON.stringify(report.chat_links);
      report.context_changed = signature !== lastContextSignature;
      if (report.context_changed) lastContextSignature = signature;
      else report.context = "";
    }
    chrome.runtime.sendMessage({ report }).catch(() => {});
  } catch (e) {
    clearInterval(timer);   // the extension was reloaded: this old copy stops
    observer?.disconnect();
  }
}
send();
}
