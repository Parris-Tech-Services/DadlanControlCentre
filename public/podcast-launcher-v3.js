/* Josh Podcast Launcher v3.1 — obvious, resilient opt-in entry point for shared podcast docks. */
(function () {
  'use strict';
  if (typeof document === 'undefined') return;

  const source = document.currentScript;
  if (!source) return;
  if (document.getElementById('josh-podcast-launcher-v3')) return;

  const cfg = source.dataset || {};
  const onlyPaths = String(cfg.onlyPaths || '')
    .split('|')
    .map((value) => value.trim())
    .filter(Boolean);
  const quietSelectors = String(cfg.quietSelectors || '')
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean);

  const pathAllowed = () =>
    !onlyPaths.length ||
    onlyPaths.some((rule) => {
      if (rule.endsWith('*')) return location.pathname.startsWith(rule.slice(0, -1));
      return location.pathname === rule;
    });

  const selectorMatches = (selector) => {
    try {
      return !!document.querySelector(selector);
    } catch (_) {
      return false;
    }
  };

  const quietNow = () => quietSelectors.some(selectorMatches);

  const style = document.createElement('style');
  style.textContent = `
    #josh-podcast-launcher-v3{
      position:fixed;z-index:2147481998;left:50%;right:auto;
      bottom:max(12px,env(safe-area-inset-bottom));transform:translateX(-50%);
      min-width:164px;max-width:calc(100vw - 24px);padding:12px 18px;
      border:1px solid rgba(148,163,184,.5);border-radius:999px;
      background:rgba(15,23,42,.97);color:#fff;
      box-shadow:0 12px 34px rgba(2,6,23,.4);backdrop-filter:blur(12px);
      font:750 14px/1.2 system-ui,-apple-system,"Segoe UI",sans-serif;
      cursor:pointer;white-space:nowrap;text-align:center;
      touch-action:manipulation;
    }
    #josh-podcast-launcher-v3:hover{background:#1e293b}
    #josh-podcast-launcher-v3:focus-visible{outline:3px solid #38bdf8;outline-offset:3px}
    #josh-podcast-launcher-v3[hidden]{display:none!important}
    #josh-podcast-launcher-v3[aria-busy="true"]{opacity:.82;cursor:progress}
    #jpd-reopen,#jup-reopen{display:none!important}
    @media(max-width:640px){
      #josh-podcast-launcher-v3{bottom:max(10px,env(safe-area-inset-bottom));min-width:172px;padding:13px 20px;font-size:15px}
    }
    @media(prefers-reduced-motion:reduce){#josh-podcast-launcher-v3{scroll-behavior:auto}}
  `;
  document.head.appendChild(style);

  const launcher = document.createElement('button');
  launcher.id = 'josh-podcast-launcher-v3';
  launcher.type = 'button';
  if (launcher.textContent !== (cfg.launcherLabel || '🎧 Podcasts')) launcher.textContent = cfg.launcherLabel || '🎧 Podcasts';
  launcher.setAttribute('aria-label', 'Open podcasts');
  launcher.hidden = true;
  document.body.appendChild(launcher);

  let ready = false;
  let loading = false;
  let loadFailed = false;
  let requestedOpen = false;
  let runtimeHidden = false;
  let dockScript = null;
  let openAttempt = 0;

  const isDockEnabled = () => !!(
    window.JoshPodcastDock &&
    typeof window.JoshPodcastDock.isEnabled === 'function' &&
    window.JoshPodcastDock.isEnabled()
  );

  const shouldHideLauncher = () =>
    isDockEnabled() ||
    runtimeHidden ||
    !pathAllowed() ||
    quietNow() ||
    (document.body && document.body.dataset.podcastHidden === 'true');

  function setLauncherVisible() {
    launcher.hidden = shouldHideLauncher();
    if (!launcher.hidden && !loading) {
      if (launcher.textContent !== (cfg.launcherLabel || '🎧 Podcasts')) launcher.textContent = cfg.launcherLabel || '🎧 Podcasts';
      launcher.setAttribute('aria-busy', 'false');
    }
  }

  function attemptExpand() {
    if (!requestedOpen || !pathAllowed()) return;
    const main = document.querySelector('#jpd-main,#jup-main');
    if (main && main.offsetParent !== null && !main.disabled) {
      requestedOpen = false;
      openAttempt = 0;
      main.click();
      return;
    }
    openAttempt += 1;
    if (openAttempt <= 20) setTimeout(attemptExpand, 100);
  }

  function enableDock() {
    if (window.JoshPodcastDock && typeof window.JoshPodcastDock.enable === 'function') {
      window.JoshPodcastDock.enable();
    } else {
      document.dispatchEvent(new CustomEvent('josh-podcast:enable'));
    }
    launcher.hidden = true;
    openAttempt = 0;
    setTimeout(attemptExpand, 50);
  }

  function copyDataAttributes(target) {
    Array.from(source.attributes).forEach((attribute) => {
      if (!attribute.name.startsWith('data-')) return;
      if (attribute.name === 'data-mode' || attribute.name === 'data-launcher-label') return;
      target.setAttribute(attribute.name, attribute.value);
    });
  }

  function loadDock(forceRetry) {
    if (ready || loading) return;
    if (loadFailed && !forceRetry) return;

    if (dockScript && dockScript.parentNode) dockScript.remove();
    dockScript = document.createElement('script');
    const universal = !!cfg.bank || cfg.mode === 'universal';
    dockScript.src = new URL(
      universal ? 'podcast-dock-universal.js' : 'podcast-dock.js',
      source.src || document.baseURI
    ).href;
    dockScript.defer = true;
    copyDataAttributes(dockScript);

    loading = true;
    loadFailed = false;
    if (!launcher.hidden) {
      launcher.textContent = 'Loading podcasts…';
      launcher.setAttribute('aria-busy', 'true');
    }

    dockScript.addEventListener('load', () => {
      ready = true;
      loading = false;
      loadFailed = false;
      launcher.setAttribute('aria-busy', 'false');
      setLauncherVisible();
      if (requestedOpen) enableDock();
    }, { once: true });

    dockScript.addEventListener('error', () => {
      ready = false;
      loading = false;
      loadFailed = true;
      if (launcher.textContent !== (cfg.launcherLabel || '🎧 Podcasts')) launcher.textContent = cfg.launcherLabel || '🎧 Podcasts';
      launcher.setAttribute('aria-busy', 'false');
      launcher.title = 'Podcast player could not load. Tap to retry.';
      setLauncherVisible();
    }, { once: true });

    document.body.appendChild(dockScript);
  }

  function openDock() {
    requestedOpen = true;
    launcher.title = '';
    if (!ready) {
      loadDock(true);
      if (!launcher.hidden) {
        launcher.textContent = 'Loading podcasts…';
        launcher.setAttribute('aria-busy', 'true');
      }
      return;
    }
    enableDock();
  }

  launcher.addEventListener('click', openDock);
  document.addEventListener('josh-podcast:ready', attemptExpand);

  document.addEventListener('josh-podcast:enabled-change', () => {
    setLauncherVisible();
    if (isDockEnabled() && requestedOpen) setTimeout(attemptExpand, 50);
  });
  document.addEventListener('josh-podcast:hide', () => {
    runtimeHidden = true;
    setLauncherVisible();
  });
  document.addEventListener('josh-podcast:show', () => {
    runtimeHidden = false;
    setLauncherVisible();
  });

  const refreshRoute = () => {
    setLauncherVisible();
    if (requestedOpen && pathAllowed() && ready && !isDockEnabled()) enableDock();
  };

  window.addEventListener('popstate', refreshRoute);
  window.addEventListener('hashchange', refreshRoute);
  window.addEventListener('josh-podcast:route-change', refreshRoute);
  document.addEventListener('click', () => setTimeout(refreshRoute, 0), true);

  if (window.history && !window.history.__joshPodcastPatched) {
    try {
      const notify = () => window.dispatchEvent(new Event('josh-podcast:route-change'));
      ['pushState', 'replaceState'].forEach((method) => {
        const original = window.history[method];
        if (typeof original !== 'function') return;
        window.history[method] = function () {
          const result = original.apply(this, arguments);
          setTimeout(notify, 0);
          return result;
        };
      });
      Object.defineProperty(window.history, '__joshPodcastPatched', {
        value: true,
        configurable: true
      });
    } catch (_) {}
  }

  if (window.MutationObserver) {
    new MutationObserver(() => setLauncherVisible()).observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-child-only','data-safety-critical','open','data-podcast-hidden', 'class', 'aria-hidden']
    });
  }

  setLauncherVisible();
  loadDock(false);
})();
