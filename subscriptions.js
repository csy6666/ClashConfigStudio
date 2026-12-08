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
  const selected = new Set();
  const revoking = new Set();
  let bulkChecking = false;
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
  function normalizeTags(value) {
    const tags = [...new Set(String(value || '').split(/[,，]/).map(tag => tag.trim()).filter(Boolean))];
    if (tags.length > 8 || tags.some(tag => tag.length > 24 || /[\x00-\x1f\x7f]/.test(tag))) throw new Error('最多设置 8 个分类标签，每个标签不能超过 24 个字符。');
    return tags;
  }
  function visibleEntries(entries) {
    const query = $('#subscription-search').value.trim().toLocaleLowerCase(), tag = $('#subscription-tag-filter').value;
    const filtered = entries.filter(item => `${item.name} ${host(item.url)} ${(item.tags || []).join(' ')}`.toLocaleLowerCase().includes(query) && (!tag || (item.tags || []).includes(tag)));
    const mode = $('#subscription-sort').value;
    return filtered.sort((a,b) => {
      if (mode === 'name-asc' || mode === 'name-desc') return a.name.localeCompare(b.name, undefined, {sensitivity:'base'}) * (mode === 'name-asc' ? 1 : -1);
      const aDate = Date.parse(mode === 'checked-desc' ? (a.checkedAt || '') : a.updated) || 0;
      const bDate = Date.parse(mode === 'checked-desc' ? (b.checkedAt || '') : b.updated) || 0;
      return bDate - aDate || a.name.localeCompare(b.name, undefined, {sensitivity:'base'});
    });
  }
  function updateBatchControls(filtered) {
    const ids = new Set(filtered.map(item => item.id));
    for (const id of selected) if (!ids.has(id)) selected.delete(id);
    const count = selected.size;
    $('#subscription-selection-count').textContent = count ? `已选择 ${count} 条` : '';
    $('#subscription-bulk-check').disabled = !count || bulkChecking;
    $('#subscription-bulk-delete').disabled = !count || bulkChecking;
    const selectAll = $('#subscription-select-all');
    selectAll.checked = filtered.length > 0 && filtered.every(item => selected.has(item.id));
    selectAll.indeterminate = count > 0 && !selectAll.checked;
    selectAll.disabled = filtered.length === 0 || bulkChecking;
  }
  function saveCheck(item, message, ok) {
    try {
      const entries = read(), index = entries.findIndex(entry => entry.id === item.id && entry.url === item.url);
      if (index < 0) return false;
      entries[index] = {...entries[index], checkedUrl:item.url, checkedAt:new Date().toISOString(), checkOk:ok, checkMessage:message};
      localStorage.setItem(key, JSON.stringify(entries));
      return true;
    } catch (error) { showError(error); return false; }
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
      const entries = read();
      const tags = [...new Set(entries.flatMap(item => Array.isArray(item.tags) ? item.tags : []))].sort((a,b) => a.localeCompare(b));
      const tagFilter = $('#subscription-tag-filter'), currentTag = tagFilter.value;
      tagFilter.replaceChildren(new Option('全部分类',''), ...tags.map(tag => new Option(tag,tag)));
      if (tags.includes(currentTag)) tagFilter.value = currentTag;
      const filtered = visibleEntries(entries);
      $('#subscription-count').textContent = `(${entries.length})`;
      empty.hidden = filtered.length > 0;
      empty.textContent = entries.length ? '没有匹配的订阅。' : '还没有保存的订阅。';
      list.replaceChildren(...filtered.map(item => {
        const row = document.createElement('article'); row.className = 'subscription-row-item';
        const selection = document.createElement('input'); selection.type='checkbox'; selection.className='subscription-select'; selection.checked=selected.has(item.id); selection.setAttribute('aria-label',`选择订阅“${item.name}”`); selection.disabled=bulkChecking; selection.addEventListener('change',()=>{if(selection.checked)selected.add(item.id);else selected.delete(item.id);updateBatchControls(filtered);});
        const mark = document.createElement('span'); mark.className = 'subscription-mark'; mark.textContent = item.name.slice(0, 1);
        const body = document.createElement('div'); body.className = 'subscription-row-body';
        const title = document.createElement('strong'); title.textContent = item.name;
        const meta = document.createElement('span'); meta.className = 'subscription-meta';
        const date = new Date(item.updated);
        meta.textContent = `${host(item.url)} · 更新于 ${Number.isNaN(date.valueOf()) ? '时间未知' : date.toLocaleDateString()}${item.revoked ? ' · 已撤销' : ''}`;
        body.append(title, meta);
        if (item.tags?.length) { const tagList = document.createElement('span'); tagList.className='subscription-tags'; tagList.textContent=item.tags.map(tag=>`#${tag}`).join(' '); body.append(tagList); }
        if (item.checkedAt && item.checkedUrl === item.url) { const result = document.createElement('span'); result.className = `subscription-check-result${item.checkOk ? ' is-success' : ' is-failure'}`; const checked=new Date(item.checkedAt), label=item.checkOk?'响应成功':item.checkMessage==='仅支持检测本服务链接或 HTTPS 链接。'?'不支持的检测地址':'检测失败'; result.textContent = `${label} · ${Number.isNaN(checked.valueOf()) ? '检测时间未知' : checked.toLocaleString()} · 未验证配置或节点连接`; body.append(result); }
        const actions = document.createElement('div'); actions.className = 'subscription-actions';
        if (item.revokeKey && shortLinkId(item.url) && new URL(item.url).origin === location.origin && !item.revoked) {
          const revokeButton = iconButton('revoke', '撤销短链接', () => revoke(item));
          revokeButton.disabled = revoking.has(item.id); actions.append(revokeButton);
        }
        const checkButton = iconButton('check', '检测订阅响应', () => checkResponse(item));
        checkButton.disabled = bulkChecking;
        actions.append(checkButton, iconButton('copy', '复制订阅链接', async () => {
          try { await navigator.clipboard.writeText(item.url); status.textContent = `已复制“${item.name}”的链接。`; }
          catch { status.textContent = '复制失败，请打开编辑界面手动复制。'; }
        }), iconButton('edit', '编辑订阅', () => open(item)), iconButton('delete', '删除订阅', () => {
          if (!window.confirm(`删除本机记录“${item.name}”？链接本身不会被撤销。`)) return;
          try { const entries = read(); if (!entries.some(entry => entry.id === item.id)) throw new Error('记录已不存在，请刷新列表。'); localStorage.setItem(key, JSON.stringify(entries.filter(entry => entry.id !== item.id))); status.textContent = '本机记录已删除。'; render(); }
          catch (error) { showError(error); }
        }));
        row.append(selection, mark, body, actions); return row;
      }));
      updateBatchControls(filtered);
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
      } catch { status.textContent = '短链接已撤销，但本机记录更新失败，请手动删除该记录。'; return; }
      status.textContent = '短链接已撤销。'; render();
    } catch (error) { showError(error); }
    finally { revoking.delete(item.id); render(); }
  }
  async function checkResponse(item, updateStatus = true) {
    const parsed = new URL(item.url);
    if (parsed.origin !== location.origin && parsed.protocol !== 'https:') {
      const saved=saveCheck(item,'仅支持检测本服务链接或 HTTPS 链接。',false); if (updateStatus) status.textContent=saved?`“${item.name}”仅支持检测本服务链接或 HTTPS 链接。`:'检测完成，但检测时间未能保存。'; render(); return saved;
    }
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(item.url, {method:'GET', credentials:'omit', redirect:'error', cache:'no-store', referrerPolicy:'no-referrer', signal:controller.signal});
      if (!response.ok || !response.body) throw new Error();
      const reader = response.body.getReader(); let size = 0;
      try { for (;;) { const part = await reader.read(); if (part.done) break; size += part.value.length; if (size > 2 * 1024 * 1024) throw new Error(); } }
      finally { await reader.cancel().catch(() => {}); }
      if (!size) throw new Error();
      const saved=saveCheck(item,'响应成功',true); if (updateStatus) status.textContent=saved?`“${item.name}”响应成功，检测时间已保存。`:'响应成功，但检测时间未能保存。'; return saved;
    } catch { const saved=saveCheck(item,'检测失败',false); if (updateStatus) status.textContent=saved?`“${item.name}”检测失败，可能受网络、跨域或重定向限制。检测时间已保存。`:'检测失败，且检测时间未能保存。'; return saved; }
    finally { clearTimeout(timer); render(); }
  }
  function open(item = null, url = '', revokeKey = null) {
    editing = item?.id || null;
    pendingRevokeKey = revokeKey;
    $('#subscription-dialog-title').textContent = item ? '编辑订阅' : '添加订阅';
    $('#subscription-name').value = item?.name || '';
    $('#subscription-tags').value = (item?.tags || []).join(', ');
    $('#subscription-link').value = item?.url || url;
    formStatus.textContent = '';
    dialog.showModal(); $('#subscription-name').focus();
  }
  $('#subscription-center-tab').addEventListener('click', () => { setCenter('subscriptions'); render(); });
  $('#subscription-add').addEventListener('click', () => open());
  $('#subscription-cancel').addEventListener('click', () => dialog.close());
  $('#subscription-search').addEventListener('input', render);
  $('#subscription-sort').addEventListener('change', render);
  $('#subscription-tag-filter').addEventListener('change', render);
  $('#subscription-select-all').addEventListener('change', event => {
    try { const filtered=visibleEntries(read()); if (event.currentTarget.checked) filtered.forEach(item=>selected.add(item.id)); else filtered.forEach(item=>selected.delete(item.id)); render(); }
    catch(error) { showError(error); }
  });
  $('#subscription-bulk-delete').addEventListener('click', () => {
    if (bulkChecking || !selected.size) return;
    try {
      const ids=new Set(selected), entries=read(), matches=entries.filter(item=>ids.has(item.id));
      if (!matches.length) { selected.clear(); render(); return; }
      if (!window.confirm(`删除选中的 ${matches.length} 条本机订阅记录？链接和短链接不会被撤销。`)) return;
      localStorage.setItem(key,JSON.stringify(entries.filter(item=>!ids.has(item.id)))); selected.clear(); status.textContent=`已删除 ${matches.length} 条本机记录，链接本身未撤销。`; render();
    }
    catch(error) { showError(error); }
  });
  $('#subscription-bulk-check').addEventListener('click', async () => {
    if (bulkChecking || !selected.size) return;
    const ids=new Set(selected), entries=read().filter(item=>ids.has(item.id));
    bulkChecking=true; render(); let cursor=0, done=0, saved=0;
    const worker=async()=>{ for (;;) { const index=cursor++; if (index>=entries.length) return; if (await checkResponse(entries[index],false)) saved++; done++; status.textContent=`批量检测进度：${done}/${entries.length}`; } };
    try { await Promise.all(Array.from({length:Math.min(3,entries.length)},worker)); status.textContent=saved===done?`批量检测完成：${done} 条，结果和检测时间已保存。`:`批量检测完成：${done} 条，已保存 ${saved} 条结果。`; }
    finally { bulkChecking=false; render(); }
  });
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
        if (item.tags !== undefined && (!Array.isArray(item.tags) || item.tags.length>8 || item.tags.some(tag=>typeof tag!=='string' || !tag.trim() || tag.length>24 || /[\x00-\x1f\x7f]/.test(tag)) || new Set(item.tags).size!==item.tags.length)) throw new Error('订阅备份格式无效。');
        if (item.checkedAt !== undefined && (typeof item.checkedAt!=='string' || Number.isNaN(Date.parse(item.checkedAt)) || item.checkedUrl!==item.url || typeof item.checkOk!=='boolean' || !['响应成功','检测失败','仅支持检测本服务链接或 HTTPS 链接。'].includes(item.checkMessage))) throw new Error('订阅备份格式无效。');
      }
      const entries = read(), known = new Set(entries.map(item => item.url));
      const added = [];
      for (const item of imported) if (!known.has(item.url)) { known.add(item.url); added.push({id:crypto.randomUUID(), name:item.name, url:item.url, updated:item.updated, ...(item.tags ? {tags:item.tags} : {}), ...(item.checkedAt ? {checkedUrl:item.checkedUrl,checkedAt:item.checkedAt,checkOk:item.checkOk,checkMessage:item.checkMessage} : {}), ...(item.revokeKey ? {revokeKey:item.revokeKey} : {}), ...(item.revoked ? {revoked:true} : {})}); }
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
      const name = $('#subscription-name').value.trim(), url = $('#subscription-link').value.trim(), tags=normalizeTags($('#subscription-tags').value);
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
      const item = {id: editing || crypto.randomUUID(), name, url, updated: new Date().toISOString(), ...(tags.length ? {tags} : {}), ...(previous?.url === url && previous.checkedUrl === url ? {checkedUrl:previous.checkedUrl,checkedAt:previous.checkedAt,checkOk:previous.checkOk,checkMessage:previous.checkMessage} : {}), ...(revokeKey ? {revokeKey} : {}), ...(previous?.url === url && previous.revoked ? {revoked:true} : {})};
      if (editing) entries[index] = item; else entries.unshift(item);
      localStorage.setItem(key, JSON.stringify(entries));
      if (revokeKey && pendingShortLink?.url === url) pendingShortLink = null;
      dialog.close(); status.textContent = editing ? '订阅已更新。' : '订阅已保存到当前浏览器。'; render();
    } catch (error) { showError(error, formStatus); }
  });
  window.addEventListener('storage', event => { if (event.key === key) render(); });
  render();
})();
