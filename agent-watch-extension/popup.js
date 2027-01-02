const $ = id => document.getElementById(id);
const el = (tag, text) => { const e = document.createElement(tag); if (text) e.textContent = text; return e; };
const ORDER = { master: 0, video: 1, stream: 2, audio: 3, sub: 4 };
const LABEL = { master: "Stream (all qualities)", video: "Video file", stream: "Single track", audio: "Audio file", sub: "Subtitles" };
const send = message => chrome.runtime.sendMessage(message);

const show = async () => {
  const s = await chrome.storage.local.get(["handsOn", "linked", "cookies"]);
  $("handsOn").checked = !!s.handsOn;
  $("cookies").checked = !!s.cookies;
  $("state").textContent = !s.handsOn ? "" : s.linked ? "agents connected" : "waiting for Automizer";

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const session = await chrome.storage.session.get(["media:" + tab.id, "jobs"]);
  const items = [...(session["media:" + tab.id] || [])].sort((a, b) => ORDER[a.type] - ORDER[b.type]);
  $("media").replaceChildren(...items.map(item => {
    const row = el("div"), name = el("div", `${LABEL[item.type]}: ${new URL(item.url).pathname.split("/").slice(-2).join("/")}`);
    row.className = "row";
    name.title = item.url;
    row.append(name);
    const kinds = item.type === "sub" ? [["sub", "Save"]] : item.type === "audio" ? [["mp3", "MP3"]] : [["video", "Video"], ["mp3", "MP3"]];
    for (const [kind, text] of kinds) {
      const button = el("button", text);
      button.onclick = () => send({ media: "download", tabId: tab.id, kind, url: item.url });
      row.append(button);
    }
    return row;
  }));
  if (!items.length) $("media").append(el("small", "Nothing found yet. Play the video, or reload the page."));
  $("jobs").replaceChildren(...Object.values(session.jobs || {}).slice(-4).map(j => {
    const row = el("div", `${j.kind === "mp3" ? "MP3" : j.kind === "sub" ? "Subtitles" : "Video"}: ${j.state}`);
    row.className = "row";
    row.title = j.name;
    return row;
  }));
};

for (const id of ["handsOn", "cookies"]) $(id).onchange = () => chrome.storage.local.set({ [id]: $(id).checked });
for (const button of document.querySelectorAll("[data-all]")) button.onclick = () => send({ media: "all", kind: button.dataset.all });
chrome.storage.onChanged.addListener(show);
show();