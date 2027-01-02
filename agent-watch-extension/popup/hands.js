// Agent control switches. In a function so the names don't collide with popup.js.
(() => {
  const box = id => document.getElementById(id);
  const show = async () => {
    const s = await chrome.storage.local.get(["handsOn", "linked", "cookies"]);
    box("handsOn").checked = !!s.handsOn;
    box("cookies").checked = !!s.cookies;
    box("state").textContent = !s.handsOn ? "" : s.linked ? "(agents connected)" : "(waiting for Automizer)";
  };
  for (const id of ["handsOn", "cookies"]) box(id).onchange = () => chrome.storage.local.set({ [id]: box(id).checked });
  chrome.storage.onChanged.addListener((changes, area) => area === "local" && show());
  show();
  // No answer from the tab means the sniffer's scripts are not in it; the recorder only works if they load with the page.
  chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
    if (!/^https?:/.test(tab?.url || "")) return;
    chrome.tabs.sendMessage(tab.id, { type: "ping" }, { frameId: 0 }).catch(() => { box("stale").hidden = false; });
    box("reload").onclick = () => chrome.tabs.reload(tab.id).then(() => window.close());
  });
})();
