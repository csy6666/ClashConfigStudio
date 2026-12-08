(() => {
  const key = 'clash-config-studio-subscriptions-v1';
  const $ = selector => document.querySelector(selector);
  const dialog = $('#subscription-dialog');
  const status = $('#subscription-center-status');
  const formStatus = $('#subscription-form-status');
  const backupDialog = $('#subscription-backup-dialog');
  const backupStatus = $('#subscription-backup-status');
  const backupPassword = $('#subscription-backup-password');
  const subscriptionAAD = backupEncoder.encode('clash-config-studio/subscriptions/v1/pbkdf2-sha256-600000/aes-256-gcm');
  let editing = null;
  let pendingRevokeKey = null;
  const checks = new Map();
  const revoking = new Set();
  const icons = {
    check: '<path d="M20 11a8 8 0 1 0-2.4 5.7"/><path d="m16 18 2 2 4-4"/>',
    copy: '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    edit: '<path d="M4 20h4L19 9a2 2 0 0 0-3-3L5 17l-1 3Z"/><path d="m14 8 3 3"/>',
    revoke: '<circle cx="12" cy="12" r="8"/><path d="m6.4 6.4 11.2 11.2"/>',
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
  function shortLinkId(url) {
    try { const parsed = new URL(url); const match = /^\/s\/([A-Za-z0-9_-]{22})$/.exec(parsed.pathname); return match && !parsed.search && !parsed.hash ? match[1] : null; } catch { return null; }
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
        meta.textContent = `${host(item.url)} · ${Number.isNaN(date.valueOf()) ? '时间未知' : date.toLocaleDateString()}${item.revoked ? ' · 已撤销' : ''}`;
        body.append(title, meta);
        const check = checks.get(item.id);
        if (check?.url === item.url) { const result = document.createElement('span'); result.className = 'subscription-check-result'; result.textContent = check.message; body.append(result); }
        const actions = document.createElement('div'); actions.className = 'subscription-actions';
        if (item.revokeKey && shortLinkId(item.url) && new URL(item.url).origin === location.origin && !item.revoked) {
          const revokeButton = iconButton('revoke', '撤销短链接', () => revoke(item));
          revokeButton.disabled = revoking.has(item.id); actions.append(revokeButton);
        }
        const checkButton = iconButton('check', '检测订阅响应', () => checkResponse(item));
        checkButton.disabled = check?.url === item.url && check.pending;
        actions.append(checkButton, iconButton('copy', '复制订阅链接', async () => {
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
  async function revoke(item) {
    if (revoking.has(item.id)) return;
    if (!window.confirm(`撤销短链接“${item.name}”？撤销后客户端将无法继续更新，且无法恢复。`)) return;
    revoking.add(item.id); render();
    try {
      const current = read().find(entry => entry.id === item.id);
      if (!current || current.url !== item.url || current.revokeKey !== item.revokeKey) throw new Error('记录已变化，请重新操作。');
      const response = await fetch('/api/short-link-revoke', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({id:shortLinkId(item.url), revoke_key:item.revokeKey}), cache:'no-store'});
      if (!response.ok) throw new Error('撤销失败，链接可能已撤销、服务不可用或凭据无效。');
      try {
        const entries = read(), index = entries.findIndex(entry => entry.id === item.id && entry.url === item.url && entry.revokeKey === item.revokeKey);
        if (index >= 0) { delete entries[index].revokeKey; entries[index].revoked = true; localStorage.setItem(key, JSON.stringify(entries)); }
      } catch { checks.delete(item.id); status.textContent = '短链接已撤销，但本机记录更新失败，请手动删除该记录。'; return; }
      checks.delete(item.id); status.textContent = '短链接已撤销。'; render();
    } catch (error) { showError(error); }
    finally { revoking.delete(item.id); render(); }
  }
  async function checkResponse(item) {
    const parsed = new URL(item.url);
    if (parsed.origin !== location.origin && parsed.protocol !== 'https:') {
      checks.set(item.id, {url:item.url, message:'仅支持检测本服务链接或 HTTPS 链接。'}); render(); return;
    }
    checks.set(item.id, {url:item.url, pending:true, message:'正在检测响应…'}); render();
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(item.url, {method:'GET', credentials:'omit', redirect:'error', cache:'no-store', referrerPolicy:'no-referrer', signal:controller.signal});
      if (!response.ok || !response.body) throw new Error();
      const reader = response.body.getReader(); let size = 0;
      try { for (;;) { const part = await reader.read(); if (part.done) break; size += part.value.length; if (size > 2 * 1024 * 1024) throw new Error(); } }
      finally { await reader.cancel().catch(() => {}); }
      if (!size) throw new Error();
      checks.set(item.id, {url:item.url, message:'响应成功 · 非空；未验证配置或节点连接'});
    } catch { checks.set(item.id, {url:item.url, message:'检测失败 · 可能受网络、跨域或重定向限制'}); }
    finally { clearTimeout(timer); render(); }
  }
  function open(item = null, url = '', revokeKey = null) {
    editing = item?.id || null;
    pendingRevokeKey = revokeKey;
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
  $('#subscription-backup-open').addEventListener('click', () => { backupStatus.textContent = ''; backupDialog.showModal(); backupPassword.focus(); });
  $('#subscription-backup-close').addEventListener('click', () => backupDialog.close());
  backupDialog.addEventListener('close', () => { backupPassword.value = ''; });
  $('#subscription-backup-export').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    try {
      const entries = read();
      if (!entries.length) throw new Error('没有可备份的订阅。');
      const plaintext = backupEncoder.encode(JSON.stringify(entries));
      if (plaintext.length > 5 * 1024 * 1024) throw new Error('订阅记录过大。');
      const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
      const derived = await backupKey(backupPassword.value, salt, 'encrypt');
      const encrypted = await crypto.subtle.encrypt({name:'AES-GCM', iv, additionalData:subscriptionAAD, tagLength:128}, derived, plaintext);
      const envelope = {format:'clash-config-studio-encrypted-subscriptions', version:1, kdf:'PBKDF2-SHA256', iterations:backupIterations, cipher:'AES-256-GCM', salt:backupBase64(salt), iv:backupBase64(iv), ciphertext:backupBase64(new Uint8Array(encrypted))};
      const url = URL.createObjectURL(new Blob([JSON.stringify(envelope)], {type:'application/json'}));
      const link = document.createElement('a'); link.href = url; link.download = 'clash-subscriptions-encrypted.json'; link.click(); URL.revokeObjectURL(url);
      backupStatus.textContent = '加密备份已下载。';
    } catch (error) { showError(error, backupStatus); }
    finally { backupPassword.value = ''; button.disabled = false; }
  });
  $('#subscription-backup-import').addEventListener('change', async event => {
    const input = event.currentTarget, file = input.files[0]; if (!file) return;
    input.disabled = true;
    try {
      if (file.size > backupLimit) throw new Error('备份文件过大。');
      const envelope = JSON.parse(await file.text());
      if (!envelope || envelope.format !== 'clash-config-studio-encrypted-subscriptions' || envelope.version !== 1 || envelope.kdf !== 'PBKDF2-SHA256' || envelope.iterations !== backupIterations || envelope.cipher !== 'AES-256-GCM') throw new Error('不支持此备份格式。');
      const salt = backupBytes(envelope.salt, 16), iv = backupBytes(envelope.iv, 12), encrypted = backupBytes(envelope.ciphertext);
      if (encrypted.length < 16 || encrypted.length > 5 * 1024 * 1024 + 16) throw new Error('备份格式无效。');
      const derived = await backupKey(backupPassword.value, salt, 'decrypt');
      let decrypted; try { decrypted = await crypto.subtle.decrypt({name:'AES-GCM', iv, additionalData:subscriptionAAD, tagLength:128}, derived, encrypted); } catch { throw new Error('密码错误或备份已损坏。'); }
      const imported = JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(decrypted));
      if (!Array.isArray(imported) || imported.length > 200) throw new Error('订阅备份格式无效。');
      for (const item of imported) {
        if (!item || typeof item.name !== 'string' || !item.name.trim() || item.name !== item.name.trim() || item.name.length > 64 || /[\x00-\x1f\x7f]/.test(item.name) || typeof item.url !== 'string' || item.url.length > 8192 || /[\x00-\x20\x7f]/.test(item.url) || typeof item.updated !== 'string' || Number.isNaN(Date.parse(item.updated))) throw new Error('订阅备份格式无效。');
        let parsed; try { parsed = new URL(item.url); } catch { throw new Error('订阅备份格式无效。'); }
        if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname) throw new Error('订阅备份格式无效。');
        if (item.revokeKey !== undefined && (typeof item.revokeKey !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(item.revokeKey) || !shortLinkId(item.url))) throw new Error('订阅备份格式无效。');
        if (item.revoked !== undefined && typeof item.revoked !== 'boolean') throw new Error('订阅备份格式无效。');
      }
      const entries = read(), known = new Set(entries.map(item => item.url));
      const added = [];
      for (const item of imported) if (!known.has(item.url)) { known.add(item.url); added.push({id:crypto.randomUUID(), name:item.name, url:item.url, updated:item.updated, ...(item.revokeKey ? {revokeKey:item.revokeKey} : {}), ...(item.revoked ? {revoked:true} : {})}); }
      if (entries.length + added.length > 200) throw new Error('导入后超过 200 条订阅，原有记录未更改。');
      if (added.length) localStorage.setItem(key, JSON.stringify([...entries, ...added]));
      render(); backupStatus.textContent = `已导入 ${added.length} 条，跳过 ${imported.length - added.length} 条已有链接。`;
    } catch (error) { showError(error, backupStatus); }
    finally { backupPassword.value = ''; input.value = ''; input.disabled = false; }
  });
  $('#save-subscription').addEventListener('click', () => { const url = $('#auto-link').value; if (!url) return; setCenter('subscriptions'); render(); open(null, url, pendingShortLink?.url === url ? pendingShortLink.revokeKey : null); });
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
      const previous = index >= 0 ? entries[index] : null;
      const revokeKey = previous?.url === url ? previous.revokeKey : (!editing && pendingShortLink?.url === url ? pendingRevokeKey : null);
      const item = {id: editing || crypto.randomUUID(), name, url, updated: new Date().toISOString(), ...(revokeKey ? {revokeKey} : {}), ...(previous?.url === url && previous.revoked ? {revoked:true} : {})};
      if (editing) entries[index] = item; else entries.unshift(item);
      localStorage.setItem(key, JSON.stringify(entries));
      if (revokeKey && pendingShortLink?.url === url) pendingShortLink = null;
      dialog.close(); status.textContent = editing ? '订阅已更新。' : '订阅已保存到当前浏览器。'; render();
    } catch (error) { showError(error, formStatus); }
  });
  window.addEventListener('storage', event => { if (event.key === key) render(); });
  render();
})();
