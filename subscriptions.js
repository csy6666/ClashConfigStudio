(() => {
  const key = 'clash-config-studio-subscriptions-v1';
  const $ = selector => document.querySelector(selector);
  const dialog = $('#subscription-dialog');
  const status = $('#subscription-center-status');
  const formStatus = $('#subscription-form-status');
  let editing = null;
  const icons = {
    copy: '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    edit: '<path d="M4 20h4L19 9a2 2 0 0 0-3-3L5 17l-1 3Z"/><path d="m14 8 3 3"/>',
    delete: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"/>'
  };
  function read() {
    const value = JSON.parse(localStorage.getItem(key) || '[]');
    if (!Array.isArray(value) || value.some(item => !item || typeof item.id !== 'string' || typeof item.name !== 'string' || typeof item.url !== 'string' || typeof item.updated !== 'string')) throw new Error('订阅记录无法读取，请检查浏览器存储。');
    return value;
  }
  function showError(error, target = status) {
    target.textContent = error.name === 'QuotaExceededError' ? '浏览器存储空间不足，原有记录未更改。' : error.message || '操作失败，请检查浏览器存储。';
  }
  function host(url) {
    try { return new URL(url).host; } catch { return '地址无效'; }
  }
  function iconButton(icon, label, action) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'subscription-icon-button'; button.title = label; button.setAttribute('aria-label', label);
    button.innerHTML = `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[icon]}</svg>`;
    button.addEventListener('click', action); return button;
  }
  function render() {
    const list = $('#subscription-list'), empty = $('#subscription-empty');
    try {
      const entries = read(), query = $('#subscription-search').value.trim().toLocaleLowerCase();
      const filtered = entries.filter(item => `${item.name} ${host(item.url)}`.toLocaleLowerCase().includes(query));
      $('#subscription-count').textContent = `(${entries.length})`;
      empty.hidden = filtered.length > 0;
      empty.textContent = entries.length ? '没有匹配的订阅。' : '还没有保存的订阅。';
      list.replaceChildren(...filtered.map(item => {
        const row = document.createElement('article'); row.className = 'subscription-row-item';
        const mark = document.createElement('span'); mark.className = 'subscription-mark'; mark.textContent = item.name.slice(0, 1);
        const body = document.createElement('div'); body.className = 'subscription-row-body';
        const title = document.createElement('strong'); title.textContent = item.name;
        const meta = document.createElement('span'); meta.className = 'subscription-meta';
        const date = new Date(item.updated);
        meta.textContent = `${host(item.url)} · ${Number.isNaN(date.valueOf()) ? '时间未知' : date.toLocaleDateString()}`;
        body.append(title, meta);
        const actions = document.createElement('div'); actions.className = 'subscription-actions';
        actions.append(iconButton('copy', '复制订阅链接', async () => {
          try { await navigator.clipboard.writeText(item.url); status.textContent = `已复制“${item.name}”的链接。`; }
          catch { status.textContent = '复制失败，请打开编辑界面手动复制。'; }
        }), iconButton('edit', '编辑订阅', () => open(item)), iconButton('delete', '删除订阅', () => {
          if (!window.confirm(`删除本机记录“${item.name}”？链接本身不会被撤销。`)) return;
          try { const entries = read(); if (!entries.some(entry => entry.id === item.id)) throw new Error('记录已不存在，请刷新列表。'); localStorage.setItem(key, JSON.stringify(entries.filter(entry => entry.id !== item.id))); status.textContent = '本机记录已删除。'; render(); }
          catch (error) { showError(error); }
        }));
        row.append(mark, body, actions); return row;
      }));
    } catch (error) { list.replaceChildren(); empty.hidden = true; showError(error); }
  }
  function open(item = null, url = '') {
    editing = item?.id || null;
    $('#subscription-dialog-title').textContent = item ? '编辑订阅' : '添加订阅';
    $('#subscription-name').value = item?.name || '';
    $('#subscription-link').value = item?.url || url;
    formStatus.textContent = '';
    dialog.showModal(); $('#subscription-name').focus();
  }
  $('#subscription-center-tab').addEventListener('click', () => { setCenter('subscriptions'); render(); });
  $('#subscription-add').addEventListener('click', () => open());
  $('#subscription-cancel').addEventListener('click', () => dialog.close());
  $('#subscription-search').addEventListener('input', render);
  $('#save-subscription').addEventListener('click', () => { const url = $('#auto-link').value; if (!url) return; setCenter('subscriptions'); render(); open(null, url); });
  $('#subscription-form').addEventListener('submit', event => {
    event.preventDefault();
    try {
      const name = $('#subscription-name').value.trim(), url = $('#subscription-link').value.trim();
      if (!name || name.length > 64 || /[\x00-\x1f\x7f]/.test(name)) throw new Error('请填写有效名称，最多 64 个字符。');
      if (url.length > 8192 || /[\x00-\x20\x7f]/.test(url)) throw new Error('订阅链接无效或过长。');
      let parsed; try { parsed = new URL(url); } catch { throw new Error('请填写有效的 HTTP 或 HTTPS 订阅链接。'); }
      if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname) throw new Error('请填写有效的 HTTP 或 HTTPS 订阅链接。');
      const entries = read(), index = entries.findIndex(item => item.id === editing);
      if (editing && index < 0) throw new Error('记录已不存在，请关闭后重新操作。');
      if (entries.some(item => item.url === url && item.id !== editing)) throw new Error('该链接已保存在订阅中心。');
      if (!editing && entries.length >= 200) throw new Error('最多保存 200 条订阅。');
      const item = {id: editing || crypto.randomUUID(), name, url, updated: new Date().toISOString()};
      if (editing) entries[index] = item; else entries.unshift(item);
      localStorage.setItem(key, JSON.stringify(entries));
      dialog.close(); status.textContent = editing ? '订阅已更新。' : '订阅已保存到当前浏览器。'; render();
    } catch (error) { showError(error, formStatus); }
  });
  window.addEventListener('storage', event => { if (event.key === key) render(); });
  render();
})();
