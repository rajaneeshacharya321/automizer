const $ = id => document.getElementById(id);
const show = async () => {
  const s = await chrome.storage.local.get(["handsOn", "linked", "cookies"]);
  $("handsOn").checked = !!s.handsOn;
  $("cookies").checked = !!s.cookies;
  $("state").textContent = !s.handsOn ? "" : s.linked ? "- connected" : "- waiting for Automizer";
};
for (const id of ["handsOn", "cookies"]) $(id).onchange = () => chrome.storage.local.set({ [id]: $(id).checked });
chrome.storage.onChanged.addListener(show);
show();