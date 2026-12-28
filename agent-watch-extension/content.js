// Read-only: looks at the page and reports. It never clicks, types or navigates.
// The block lets the script be injected again into a tab that already ran an older copy.
{
// Chat text must not look like a notice: messages, titles, links, lists and documents are all skipped.
const SKIP = '[data-testid="user-message"], [data-message-author-role], .font-claude-response, .font-claude-message, ' +
  '[data-is-streaming], .sr-only, h1, h2, h3, a, button, pre, code, table, li, blockquote, nav, ' +
  '[contenteditable="true"], textarea, script, style';
const LIMIT = /out of (free |extra )?(messages|usage)|out of (free|extra)\s*$|(reached|hit) (your|the|our) ((free|plus|pro|team|max|plan|usage|message|rate|chat|daily|weekly|monthly|session|hourly|\d+-hour|opus|sonnet|fable) ){0,3}limit|(message|usage|rate|daily|weekly|session|\d+-hour) limit (reached|exceeded)|usage returns at|limit (will )?resets? (at|in)/i;
// A heads-up or a side limit: the chat can still be used.
const WARNING = /approaching|nearing|close to|running low|\b[1-9]\d?%|\b[1-9]\d* (\w+ )?(left|remaining)\b|(upload|attachment|file|image) limit/i;
const STOP = /^stop( (response|generating|streaming|answering))?$/i;   // not "Stop dictation"
const LONGEST = 250;   // a banner is short; longer text is a document or a chat

function notice() {
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (!LIMIT.test(n.textContent)) continue;
    const el = n.parentElement;
    if (!el || el.closest(SKIP) || !el.getClientRects().length) continue;
    const text = (el.closest("div") || el).innerText.replace(/\s+/g, " ").trim();
    if (text.length > LONGEST || WARNING.test(text) || /^(you said|claude responded):/i.test(text)) continue;
    return text;
  }
  return "";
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
  else if (document.querySelector('[data-is-streaming="true"]') || buttons.some(b => STOP.test(label(b)))) state = "replying";
  else if (limit) state = "limited";
  else if (document.querySelector('[contenteditable="true"], textarea')) state = "quiet";
  return { state, notice: limit, last: lastReply(), hits: limit ? hits : [], url: location.origin + location.pathname };
}

let hits = [];   // exact reset times from reset_hook.js
window.addEventListener("message", e => {
  if (e.source === window && e.origin === location.origin && Array.isArray(e.data?.agentWatchHits)) hits = e.data.agentWatchHits;
});

const timer = setInterval(send, 5000);
function send() {
  try {
    chrome.runtime.sendMessage({ report: read() }).catch(() => {});
  } catch (e) {
    clearInterval(timer);   // the extension was reloaded: this old copy stops
  }
}
send();
}
