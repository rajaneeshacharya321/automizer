// Closes upsell popups on the chat sites, so they don't sit over the message box when a prompt is pasted.
// It only presses "Not now" / "Maybe later" in a dialog that advertises an upgrade; limit, login and
// permission dialogs are left alone.
(() => {
  const ADVERT = /upgrade to (pro|max|plus)|with claude (pro|max)|get (chatgpt )?plus/i;
  const DISMISS = /^(not now|maybe later)$/i;
  const close = () => {
    for (const dialog of document.querySelectorAll('[role="dialog"]')) {
      if (!ADVERT.test(dialog.textContent)) continue;
      const button = [...dialog.querySelectorAll('button, [role="button"], a')].find(b => DISMISS.test(b.textContent.trim()));
      if (button) button.click();
    }
  };
  new MutationObserver(close).observe(document.documentElement, { childList: true, subtree: true });
  close();
})();
