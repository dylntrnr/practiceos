// practiceOS Watcher: page-world hook. The background worker injects this only into frames of watched sites,
// because single-page apps change the URL with history.pushState/replaceState in the page's own JavaScript
// world, which the content script cannot see. It reads nothing and sends nothing: it only fires an event
// that the content script listens for, and the content script reads location itself.
(() => {
  if (window.__practiceosHistoryHook) return;
  window.__practiceosHistoryHook = true;
  const fire = () => window.dispatchEvent(new Event("practiceos-locationchange"));
  for (const name of ["pushState", "replaceState"]) {
    const original = history[name];
    history[name] = function () {
      const result = original.apply(this, arguments);
      try { fire(); } catch (_) {}
      return result;
    };
  }
})();
