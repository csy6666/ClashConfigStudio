/* =========================================================================
   Clash Config Studio — interaction layer
   Theme, toast feedback, navigation, busy states and unsaved-change hints.
   Loaded after app.js / backup.js; it never changes generated payloads.
   ========================================================================= */
(() => {
  'use strict';

  const root = document.documentElement;
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const scrollBehavior = () => (reduceMotion.matches ? 'auto' : 'smooth');

  /* ---------- Theme ---------- */
  const THEME_KEY = 'clash-config-studio-theme-v1';
  const darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
  const themeToggle = document.getElementById('theme-toggle');

  function readPreference() {
    try {
      const value = localStorage.getItem(THEME_KEY);
      return value === 'light' || value === 'dark' ? value : 'auto';
    } catch {
      return 'auto';
    }
  }

  function applyTheme(preference) {
    const dark = preference === 'dark' || (preference === 'auto' && darkQuery.matches);
    root.dataset.theme = dark ? 'dark' : 'light';
    if (themeToggle) {
      const label = dark ? '切换到浅色模式' : '切换到深色模式';
      themeToggle.setAttribute('aria-label', label);
      themeToggle.title = label;
      themeToggle.setAttribute('aria-pressed', String(dark));
    }
  }

  let themePreference = readPreference();
  applyTheme(themePreference);

  themeToggle?.addEventListener('click', () => {
    const dark = root.dataset.theme === 'dark';
    themePreference = dark ? 'light' : 'dark';
    applyTheme(themePreference);
    try {
      localStorage.setItem(THEME_KEY, themePreference);
    } catch {
      /* A blocked storage backend must not break the toggle. */
    }
  });

  darkQuery.addEventListener?.('change', () => {
    if (themePreference === 'auto') applyTheme(themePreference);
  });

  /* ---------- Toast feedback ----------
     Mirrors the inline status regions so feedback is visible wherever the
     user is on the page. The regions keep their live-region semantics. */
  const toastRegion = document.getElementById('toast-region');
  const recent = new Map();
  const visible = [];

  function dismissToast(node) {
    node.classList.add('is-leaving');
    node.addEventListener('animationend', () => node.remove(), { once: true });
  }

  function showToast(message, tone) {
    if (!toastRegion || !message) return;
    const now = Date.now();
    if (recent.get(message) && now - recent.get(message) < 2500) return;
    recent.set(message, now);
    if (recent.size > 40) recent.clear();

    const toast = document.createElement('p');
    toast.className = 'toast';
    toast.dataset.tone = tone;
    toast.textContent = message;
    toastRegion.append(toast);
    visible.push(toast);

    const forget = () => {
      const index = visible.indexOf(toast);
      if (index >= 0) visible.splice(index, 1);
    };
    let timer = setTimeout(() => {
      forget();
      if (toast.isConnected) dismissToast(toast);
    }, 3600);

    toast.addEventListener('mouseenter', () => clearTimeout(timer));
    toast.addEventListener('mouseleave', () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        forget();
        if (toast.isConnected) dismissToast(toast);
      }, 1600);
    });
    toast.addEventListener('click', () => {
      clearTimeout(timer);
      forget();
      dismissToast(toast);
    });

    while (visible.length > 3) {
      const oldest = visible.shift();
      if (oldest.isConnected) dismissToast(oldest);
    }
  }

  const warningPattern = /失败|错误|无效|无法|不可用|不支持|冲突|超时|过大|超长|不足|最多|至少|重复|请填写|请选择|请先|请检查|已更改|已变化|未覆盖|撤销|过期/;
  const savedPattern = /^(草稿已保存|配置已保存在|草稿已恢复|配置已打开|本机草稿已删除|本机配置已删除|备份已导入本机配置)/;

  function toneOf(message) {
    return warningPattern.test(message) ? 'warn' : 'ok';
  }

  function watchStatus(node, options = {}) {
    let last = node.textContent.trim();
    const observer = new MutationObserver(() => {
      const text = node.textContent.trim();
      if (text === last) return;
      last = text;
      if (!text) return;
      if (options.skip?.test(text)) return;
      if (/^正在|…$|\.\.\.$/.test(text)) return;
      showToast(text, toneOf(text));
      if (savedPattern.test(text)) setDirty(false);
    });
    observer.observe(node, { childList: true, characterData: true, subtree: true });
  }

  document.querySelectorAll('[role="status"]').forEach(node => {
    // The action bar already sits in view; its inline text is the source of truth.
    if (node.id === 'status') return;
    watchStatus(node);
  });

  const statusNode = document.getElementById('status');
  const statusPulse = document.querySelector('.status-pulse');
  if (statusNode) {
    let lastStatus = statusNode.textContent.trim();
    new MutationObserver(() => {
      const text = statusNode.textContent.trim();
      if (text === lastStatus) return;
      lastStatus = text;
      const warn = warningPattern.test(text);
      statusNode.classList.toggle('is-warn', warn);
      if (statusPulse) statusPulse.dataset.tone = warn ? 'warn' : 'ok';
    }).observe(statusNode, { childList: true, characterData: true, subtree: true });
  }

  /* ---------- Busy buttons ---------- */
  const busySelectors = [
    '#load-nodes',
    '#load-nodes-from-input',
    '#fetch-subscription',
    '#fetch-subscription-server',
    '#preview',
    '#generate',
    '#create-link',
    '#create-short-link',
    '#export-profile',
    '#import-fetch',
    '#import-parse',
    '#import-export',
  ];

  busySelectors.forEach(selector => {
    const button = document.querySelector(selector);
    if (!button) return;
    const sync = () => {
      const busy = button.disabled;
      button.classList.toggle('is-busy', busy);
      button.setAttribute('aria-busy', String(busy));
    };
    new MutationObserver(sync).observe(button, { attributes: true, attributeFilter: ['disabled'] });
    sync();
  });

  /* ---------- Scroll-spy navigation ---------- */
  const tocNav = document.querySelector('.toc');
  const sidebar = document.querySelector('.sidebar');
  const tocLinks = [...document.querySelectorAll('[data-toc-link]')];
  const chapters = [...document.querySelectorAll('[data-chapter]')];
  const tocBody = document.querySelector('.toc-body');
  const tocCount = document.getElementById('toc-count');
  const tocSheet = document.getElementById('toc-sheet');
  const tocSheetBody = document.getElementById('toc-sheet-body');
  const tocSheetCount = document.getElementById('toc-sheet-count');
  const tocSheetClose = document.getElementById('toc-sheet-close');
  const tocTrigger = document.getElementById('toc-trigger');
  const tocTriggerLabel = document.getElementById('toc-trigger-label');
  const mobileToc = window.matchMedia('(max-width: 980px)');

  let activeChapter = null;
  let activeTocLink = null;

  function placeToc() {
    if (!tocNav || !sidebar || !tocSheetBody) return;
    if (mobileToc.matches) {
      if (tocNav.parentElement !== tocSheetBody) tocSheetBody.append(tocNav);
      document.body.classList.add('moved-toc');
    } else {
      if (tocNav.parentElement !== sidebar) sidebar.insertBefore(tocNav, sidebar.firstElementChild);
      document.body.classList.remove('moved-toc');
      if (tocSheet?.open) tocSheet.close();
    }
  }

  function nearestScroller(el) {
    for (let node = el?.parentElement; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && node.scrollHeight > node.clientHeight + 2) return node;
    }
    return null;
  }

  function revealTocLink(link) {
    if (!link || !tocBody || !link.getClientRects().length) return;
    const linkRect = link.getBoundingClientRect();
    const bodyRect = tocBody.getBoundingClientRect();
    const verticalScroller = nearestScroller(tocBody);
    if (verticalScroller) {
      const viewRect = verticalScroller.getBoundingClientRect();
      if (linkRect.top < viewRect.top + 8 || linkRect.bottom > viewRect.bottom - 8) {
        verticalScroller.scrollTop += linkRect.top - viewRect.top - viewRect.height / 2 + linkRect.height / 2;
      }
    }
    if (tocBody.scrollWidth > tocBody.clientWidth + 2 && (linkRect.left < bodyRect.left + 8 || linkRect.right > bodyRect.right - 8)) {
      tocBody.scrollLeft += linkRect.left - bodyRect.left - bodyRect.width / 2 + linkRect.width / 2;
    }
  }

  function setActiveChapter(value) {
    if (value === activeChapter) return;
    activeChapter = value;
    activeTocLink = null;
    tocLinks.forEach(link => {
      const active = link.dataset.tocLink === value;
      link.classList.toggle('is-active', active);
      if (active) {
        activeTocLink = link;
        link.setAttribute('aria-current', 'true');
      } else {
        link.removeAttribute('aria-current');
      }
    });
    if (tocTriggerLabel && activeTocLink) tocTriggerLabel.textContent = activeTocLink.textContent.trim();
    revealTocLink(activeTocLink);
  }

  let scrollQueued = false;
  function updateActiveChapter() {
    scrollQueued = false;
    const visible = chapters.filter(card => !card.hidden && card.offsetParent !== null);
    if (!visible.length) return;
    const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
    let current = null;
    if (atBottom) {
      current = visible[visible.length - 1];
    } else {
      for (const card of visible) {
        if (card.getBoundingClientRect().top <= 150) current = card;
      }
    }
    if (!current) current = visible[0];
    setActiveChapter(current.dataset.chapter);
  }

  function queueChapterUpdate() {
    if (scrollQueued) return;
    scrollQueued = true;
    requestAnimationFrame(updateActiveChapter);
  }

  if (tocLinks.length) {
    window.addEventListener('scroll', queueChapterUpdate, { passive: true });
    window.addEventListener('resize', queueChapterUpdate, { passive: true });
    queueChapterUpdate();
  }

  /* Mobile: the table of contents lives in a bottom sheet opened from a
     floating trigger that also shows the current section. */
  function openTocSheet() {
    if (!tocSheet || tocSheet.open) return;
    if (typeof tocSheet.showModal === 'function') tocSheet.showModal();
    else tocSheet.setAttribute('open', '');
    requestAnimationFrame(() => revealTocLink(activeTocLink));
  }

  tocTrigger?.addEventListener('click', openTocSheet);
  tocSheetClose?.addEventListener('click', () => tocSheet?.close());

  tocSheet?.addEventListener('click', event => {
    if (event.target === tocSheet) {
      tocSheet.close();
      return;
    }
    const link = event.target.closest('a[data-toc-link]');
    if (!link) return;
    event.preventDefault();
    const id = link.dataset.tocLink;
    const target = document.getElementById(id);
    tocSheet.close();
    if (!target) return;
    if (target.tagName === 'DETAILS') target.open = true;
    target.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
    history.replaceState(null, '', `#${id}`);
  });

  mobileToc.addEventListener?.('change', placeToc);
  placeToc();

  /* Sections that depend on the selected mode stay visible in the map, but
     they cannot be jumped to while the mode hides them. */
  function syncTocAvailability() {
    let availableCount = 0;
    tocLinks.forEach(link => {
      const related = chapters.filter(card => card.dataset.chapter === link.dataset.tocLink);
      const available = related.some(card => !card.hidden);
      link.classList.toggle('is-unavailable', !available);
      if (available) {
        availableCount++;
        link.removeAttribute('aria-disabled');
        link.removeAttribute('title');
      } else {
        link.setAttribute('aria-disabled', 'true');
        link.title = '切换到「带节点配置」后可用';
      }
    });
    if (tocCount) tocCount.textContent = `${availableCount} 项`;
    if (tocSheetCount) tocSheetCount.textContent = `${availableCount} 项`;
  }

  tocLinks.forEach(link => link.addEventListener('click', event => {
    if (link.getAttribute('aria-disabled') === 'true') { event.preventDefault(); return; }
    const target = document.getElementById(link.dataset.tocLink);
    if (target && target.tagName === 'DETAILS') target.open = true;
  }));

  const contentRoot = document.querySelector('.content');
  if (contentRoot) {
    new MutationObserver(syncTocAvailability).observe(contentRoot, {
      attributes: true,
      attributeFilter: ['hidden'],
      subtree: true,
    });
  }
  syncTocAvailability();

  /* ---------- Node list: optional rename column ---------- */
  const renameToggle = document.getElementById('show-renames');
  const nodeList = document.getElementById('node-selection-list');
  if (renameToggle && nodeList) {
    const sync = () => nodeList.classList.toggle('hide-renames', !renameToggle.checked);
    renameToggle.addEventListener('change', sync);
    sync();
  }

  /* ---------- Live summary counts ---------- */
  const ruleList = document.getElementById('rule-list');
  const providerList = document.getElementById('provider-list');
  const summaryRules = document.getElementById('summary-rules');
  const summaryProviders = document.getElementById('summary-providers');

  function updateSummaryCounts() {
    if (summaryRules) {
      const count = ruleList ? ruleList.children.length : 0;
      summaryRules.textContent = count ? `${count} 条` : '无';
    }
    if (summaryProviders) {
      const count = providerList ? providerList.children.length : 0;
      summaryProviders.textContent = count ? `${count} 个` : '无';
    }
  }

  [ruleList, providerList].forEach(list => {
    if (!list) return;
    new MutationObserver(updateSummaryCounts).observe(list, { childList: true });
  });
  updateSummaryCounts();

  /* ---------- Preview: reveal and dismiss ---------- */
  const preview = document.getElementById('preview-result');
  const closePreview = document.getElementById('close-preview');

  if (preview) {
    let wasHidden = preview.hidden;
    new MutationObserver(() => {
      const hidden = preview.hidden;
      if (wasHidden && !hidden && !document.body.classList.contains('preview-mode')) {
        preview.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      }
      wasHidden = hidden;
    }).observe(preview, { attributes: true, attributeFilter: ['hidden'] });
  }

  closePreview?.addEventListener('click', () => {
    preview.hidden = true;
    closePreview.blur();
  });

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && preview && !preview.hidden) preview.hidden = true;
  });

  /* ---------- Preview center ---------- */
  const clientGrid = document.getElementById('client-group-grid');
  const clientCount = document.getElementById('client-preview-count');
  if (clientGrid && clientCount) {
    const sync = () => {
      const total = clientGrid.children.length;
      clientCount.textContent = total ? ` · ${total}` : '';
    };
    new MutationObserver(sync).observe(clientGrid, { childList: true });
    sync();
  }

  /* Jump to the import workspace once the mode makes it available. */
  document.querySelectorAll('input[name="mode"]').forEach(input => {
    input.addEventListener('change', () => {
      if (!input.checked || input.value !== 'import') return;
      const section = document.getElementById('import-editor-section');
      if (!section) return;
      const rect = section.getBoundingClientRect();
      if (rect.top < 0 || rect.top > window.innerHeight - 240) {
        section.scrollIntoView({ behavior: scrollBehavior(), block: 'start' });
      }
    });
  });

  /* ---------- Unsaved changes ---------- */
  const dirtyChip = document.getElementById('dirty-chip');
  const ignoreInputSelectors = new Set(['#node-search', '#node-protocol', '#show-renames']);
  let dirty = false;

  function setDirty(value) {
    dirty = value;
    if (dirtyChip) dirtyChip.hidden = !value;
  }

  document.querySelector('main')?.addEventListener('input', event => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (ignoreInputSelectors.has(`#${target.id}`) || target.closest('[data-no-invalidate]')) return;
    setDirty(true);
  });

  document.querySelector('main')?.addEventListener('change', event => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (ignoreInputSelectors.has(`#${target.id}`) || target.closest('[data-no-invalidate]')) return;
    setDirty(true);
  });

  document.getElementById('import-profile')?.addEventListener('change', () => setDirty(false));

  window.addEventListener('beforeunload', event => {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = '';
  });

  /* ---------- Keyboard shortcuts ---------- */
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      if (document.body.classList.contains('subscription-mode')) return;
      const importing = document.body.classList.contains('import-mode');
      if (importing && document.getElementById('import-workspace').hidden) return;
      const target = document.getElementById(importing ? (event.shiftKey ? 'import-export' : 'import-preview') : (event.shiftKey ? 'generate' : 'preview'));
      if (target && !target.disabled) {
        event.preventDefault();
        target.click();
      }
    }
  });

  document.getElementById('subscription-url')?.addEventListener('keydown', event => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    const button = document.getElementById('fetch-subscription');
    if (button && !button.disabled) button.click();
  });
})();
