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
  return { state, notice: limit, near: nearLimit(), last: lastReply(), hits: limit ? hits : [], url: location.origin + location.pathname };
}

let hits = [];   // exact reset times from reset_hook.js
window.addEventListener("message", e => {
  if (e.source === window && e.origin === location.origin && Array.isArray(e.data?.agentWatchHits)) hits = e.data.agentWatchHits;
});

const timer = setInterval(send, 5000);
// Chrome slows timers in background tabs to once a minute; page changes are still seen at once.
let sent = 0;
const observer = new MutationObserver(() => { if (Date.now() - sent > 3000) send(); });
observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-is-streaming", "aria-label"] });
function send() {
  sent = Date.now();
  try {
    chrome.runtime.sendMessage({ report: read() }).catch(() => {});
  } catch (e) {
    clearInterval(timer);   // the extension was reloaded: this old copy stops
    observer?.disconnect();
  }
}
send();
}
