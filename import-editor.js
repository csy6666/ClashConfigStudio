(() => {
  const $ = selector => document.querySelector(selector);
  const note = $('#import-status');
  const content = $('#import-content');
  let config = null;
  let revision = 0;
  const node = (tag, text, className) => { const el = document.createElement(tag); if (tag === 'input') el.type = 'text'; if (text !== undefined) el.textContent = text; if (className) el.className = className; return el; };
  function controlLabel(text, control) { const label = node('label', text); label.append(control); return label; }
  function selectValue(values, value) { const select = node('select'); if (!values.includes(value)) values = [value, ...values]; values.forEach(v => select.add(new Option(v, v))); select.value = value; return select; }
  function markChanged() { revision++; invalidatePreview(); note.textContent = '配置已修改。'; }
  function inputField(parent, obj, key, label, type = 'text') {
    if (!Object.hasOwn(obj, key) || (type === 'checkbox' ? typeof obj[key] !== 'boolean' : type === 'number' ? !Number.isInteger(obj[key]) : typeof obj[key] !== 'string')) return;
    const input = node('input'); input.type = type;
    if (type === 'checkbox') input.checked = obj[key]; else input.value = obj[key];
    if (type === 'number') { input.min = '1'; input.max = '65535'; }
    input.addEventListener('change', () => { if (type === 'number' && (!input.value || !Number.isInteger(Number(input.value)) || Number(input.value) < 1 || Number(input.value) > 65535)) { input.value = obj[key]; note.textContent = '端口必须在 1 至 65535 之间。'; return; } obj[key] = type === 'checkbox' ? input.checked : type === 'number' ? Number(input.value) : input.value; markChanged(); });
    parent.append(controlLabel(label, input));
  }
  function renderBasic() {
    const host = $('#import-panel-basic'); host.replaceChildren(); const fields = node('div', undefined, 'provider-fields');
    for (const [key, label, type] of [['mixed-port','混合端口','number'], ['port','HTTP 端口','number'], ['socks-port','SOCKS 端口','number'], ['allow-lan','允许局域网','checkbox'], ['ipv6','IPv6','checkbox'], ['log-level','日志级别','text']]) inputField(fields, config, key, label, type);
    if (typeof config.mode === 'string') { const input = selectValue(['rule','global','direct'], config.mode); input.addEventListener('change', () => { config.mode = input.value; markChanged(); }); fields.append(controlLabel('运行模式', input)); }
    host.append(fields); if (!fields.children.length) host.append(node('p', '原配置未提供可编辑的基础设置。', 'hint'));
  }
  function renderDns() {
    const host = $('#import-panel-dns'); host.replaceChildren(); const dns = config.dns;
    if (!dns || typeof dns !== 'object' || Array.isArray(dns)) { host.append(node('p', '原配置未设置 DNS。', 'hint')); return; }
    const fields = node('div', undefined, 'provider-fields');
    [['enable','启用 DNS'], ['ipv6','DNS IPv6'], ['respect-rules','遵循规则']].forEach(([key,label]) => inputField(fields, dns, key, label, 'checkbox'));
    if (typeof dns['enhanced-mode'] === 'string') { const input = selectValue(['fake-ip','redir-host'], dns['enhanced-mode']); input.addEventListener('change', () => { dns['enhanced-mode'] = input.value; markChanged(); }); fields.append(controlLabel('增强模式', input)); }
    host.append(fields);
    for (const [key,label] of [['default-nameserver','默认 DNS'], ['nameserver','DNS 服务器'], ['fallback','备用 DNS'], ['proxy-server-nameserver','代理节点 DNS'], ['direct-nameserver','直连 DNS']]) {
      if (!Array.isArray(dns[key]) || dns[key].some(value => typeof value !== 'string')) continue;
      const input = node('textarea'); input.value = dns[key].join('\n'); input.rows = 3; input.addEventListener('change', () => { dns[key] = input.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean); markChanged(); });
      host.append(controlLabel(label + '（每行一个）', input));
    }
  }
  function move(items, index, delta, refresh) { const next = index + delta; if (next < 0 || next >= items.length) return; [items[index], items[next]] = [items[next], items[index]]; markChanged(); refresh(); }
  function command(text, label, callback, disabled = false) { const button = node('button', text, 'remove-rule'); button.type = 'button'; button.title = label; button.setAttribute('aria-label', label); button.disabled = disabled; button.addEventListener('click', callback); return button; }
  function groupReaches(groups, start, target) {
    const pending = [start], visited = new Set();
    while (pending.length) {
      const name = pending.pop();
      if (name === target) return true;
      if (visited.has(name)) continue;
      visited.add(name);
      for (const group of groups) if (group.name === name && Array.isArray(group.proxies)) {
        for (const member of group.proxies) if (typeof member === 'string') pending.push(member);
      }
    }
    return false;
  }
  function renderGroups() {
    const host = $('#import-panel-groups'); host.replaceChildren(); const groups = config['proxy-groups'] || [];
    if (!groups.length) { host.append(node('p', '原配置没有策略组。', 'hint')); return; }
    groups.forEach(group => {
      const section = node('details', undefined, 'import-group'); const head = node('summary'); head.textContent = (typeof group.name === 'string' ? group.name : '未命名策略组') + ' · ' + (group.type || '未知类型'); section.append(head);
      const body = node('div', undefined, 'import-group-body');
      if (typeof group.type === 'string') { const mode = selectValue(['select','url-test','fallback','load-balance'], group.type); mode.addEventListener('change', () => { group.type = mode.value; head.textContent = (group.name || '未命名策略组') + ' · ' + group.type; markChanged(); }); body.append(controlLabel('策略类型', mode)); }
      if (Array.isArray(group.proxies) && group.proxies.every(v => typeof v === 'string')) {
        const members = node('div', undefined, 'import-rows');
        function drawMembers() {
          members.replaceChildren(); group.proxies.forEach((name, index) => { const row = node('div', undefined, 'import-row'); row.append(node('span', name, 'import-value'), command('↑', '上移成员', () => move(group.proxies,index,-1,drawMembers), index === 0), command('↓', '下移成员', () => move(group.proxies,index,1,drawMembers), index === group.proxies.length-1), command('×', '移除成员', () => { group.proxies.splice(index,1); markChanged(); drawMembers(); })); members.append(row); });
        }
        body.append(node('p', '策略成员', 'field'), members); drawMembers();
        const available = [...new Set(['DIRECT','REJECT',...(config.proxies || []).map(n => n.name),...groups.map(g => g.name)].filter(n => typeof n === 'string' && n !== group.name))];
        const addRow = node('div', undefined, 'import-add-row'); const choices = selectValue(available, available[0]); const add = node('button','添加成员','button button--secondary'); add.type = 'button'; add.addEventListener('click', () => { if (!group.proxies.includes(choices.value)) { if (typeof group.name === 'string' && groupReaches(groups, choices.value, group.name)) { note.textContent = '无法添加：策略组引用会形成循环。'; return; } group.proxies.push(choices.value); markChanged(); drawMembers(); } }); addRow.append(choices,add); body.append(addRow);
      } else body.append(node('p', '该策略组使用其他成员方式，原配置会保留。', 'hint'));
      section.append(body); host.append(section);
    });
  }
  function renderRules() {
    const host = $('#import-panel-rules'); host.replaceChildren(); const rules = config.rules;
    if (!Array.isArray(rules)) { host.append(node('p', '原配置未设置规则。', 'hint')); return; }
    const targets = [...new Set(['DIRECT','REJECT',...(config['proxy-groups'] || []).map(g => g.name),...(config.proxies || []).map(n => n.name)].filter(n => typeof n === 'string'))];
    const list = node('div', undefined, 'import-rows');
    function draw() {
      list.replaceChildren(); rules.forEach((rule,index) => {
        const row = node('div', undefined, 'import-rule-row'); const parts = rule.split(','); const targetIndex = parts[0] === 'MATCH' ? 1 : 2;
        row.append(node('span', String(index+1), 'import-rule-index'));
        const kinds = ['DOMAIN','DOMAIN-SUFFIX','DOMAIN-KEYWORD','IP-CIDR','IP-CIDR6','GEOSITE','GEOIP','RULE-SET'];
        const resolveKinds = ['IP-CIDR','IP-CIDR6','GEOIP'];
        const editable = kinds.includes(parts[0]) && Boolean(parts[1] && parts[2]) && (parts.length === 3 || (parts.length === 4 && parts[3] === 'no-resolve' && resolveKinds.includes(parts[0])));
        const editableMatch = parts[0] === 'MATCH' && parts.length === 2 && Boolean(parts[1]);
        if (editable) { const kind = selectValue(parts.length === 4 ? resolveKinds : kinds,parts[0]); kind.setAttribute('aria-label','规则类型'); kind.addEventListener('change',()=>{parts[0]=kind.value;rules[index]=parts.join(',');markChanged();}); const value=node('input'); value.className='import-value'; value.value=parts[1]; value.setAttribute('aria-label','规则匹配内容'); value.addEventListener('change',()=>{if (!value.value.trim() || /[,\r\n]/.test(value.value)) {value.value=parts[1];note.textContent='规则匹配内容无效。';return;} parts[1]=value.value.trim();rules[index]=parts.join(',');markChanged();}); row.append(kind,value); }
        else row.append(node('span', editableMatch ? 'MATCH' : rule, 'import-value'));
        if (editable || editableMatch) { const target = selectValue(targets, parts[targetIndex]); target.setAttribute('aria-label','规则去向'); target.addEventListener('change', () => { parts[targetIndex] = target.value; rules[index] = parts.join(','); markChanged(); }); row.append(target); } else row.append(node('span','原样保留','hint'));
        row.append(command('↑','上移规则',()=>move(rules,index,-1,draw),index===0),command('↓','下移规则',()=>move(rules,index,1,draw),index===rules.length-1),command('×','删除规则',()=>{rules.splice(index,1);markChanged();draw();})); list.append(row);
      });
    }
    host.append(list); draw();
    const add = node('div', undefined, 'import-add-row'); const kind = selectValue(['DOMAIN','DOMAIN-SUFFIX','DOMAIN-KEYWORD','IP-CIDR','IP-CIDR6','GEOSITE','GEOIP'], 'DOMAIN-SUFFIX'); const value = node('input'); value.placeholder = '匹配内容'; value.setAttribute('aria-label','规则匹配内容'); const target = selectValue(targets, targets[0]); target.setAttribute('aria-label','新规则去向'); const button = node('button','添加规则','button button--secondary'); button.type='button'; button.addEventListener('click',()=>{ const v=value.value.trim(); if (!v || /[,\r\n]/.test(v)) { note.textContent='请填写有效的规则匹配内容。'; return; } const match=rules.findIndex(rule=>rule.startsWith('MATCH,')); rules.splice(match < 0 ? rules.length : match,0,`${kind.value},${v},${target.value}`); value.value=''; markChanged(); draw(); }); add.append(kind,value,target,button); host.append(add);
  }
  function renderNodes() {
    const host = $('#import-panel-nodes'); host.replaceChildren();
    host.append(node('h3','节点'));
    if (!config.proxies?.length) host.append(node('p','无内置节点','hint'));
    (config.proxies || []).forEach(proxy=>{ const item=node('details',undefined,'import-group'); item.append(node('summary',`${proxy.name || '未命名节点'} · ${proxy.type || '未知类型'}`)); const fields=node('div',undefined,'provider-fields'); inputField(fields,proxy,'server','服务器地址'); inputField(fields,proxy,'port','端口','number'); item.append(fields); host.append(item); });
    function providerField(parent, object, key, label, type) {
      if (!Object.hasOwn(object, key)) return;
      const value = object[key];
      if ((type === 'checkbox' && typeof value !== 'boolean') || (type === 'number' && !Number.isSafeInteger(value)) || (type !== 'checkbox' && type !== 'number' && typeof value !== 'string')) return;
      const input = node('input'); input.type = type === 'url' ? 'url' : type;
      if (type === 'checkbox') input.checked = value; else input.value = value;
      if (type === 'number') { input.min = '0'; input.max = '2147483647'; input.step = '1'; }
      input.addEventListener('change', () => {
        let next = type === 'checkbox' ? input.checked : type === 'number' ? Number(input.value) : input.value.trim();
        let valid = true;
        if (type === 'number') valid = input.value !== '' && Number.isSafeInteger(next) && next >= 0 && next <= 2147483647;
        if (type === 'text' || type === 'url') valid = next.length > 0 && !/[\x00-\x1f\x7f]/.test(next);
        if (valid && type === 'url') { try { const parsed = new URL(next); valid = ['http:', 'https:'].includes(parsed.protocol) && Boolean(parsed.hostname); } catch { valid = false; } }
        if (!valid) { if (type === 'checkbox') input.checked = object[key]; else input.value = object[key]; note.textContent = '资源字段无效，请检查地址、路径或时间间隔。'; return; }
        if (next !== object[key]) { object[key] = next; markChanged(); }
      });
      parent.append(controlLabel(label, input));
    }
    for (const [title, data, isProxy] of [['节点订阅资源',config['proxy-providers'],true], ['规则资源',config['rule-providers'],false]]) {
      host.append(node('h3',title));
      if (!data || typeof data !== 'object' || Array.isArray(data)) { host.append(node('p', data == null ? '无' : '资源格式未识别，原样保留。', 'hint')); continue; }
      const entries = Object.entries(data);
      if (!entries.length) { host.append(node('p','无','hint')); continue; }
      entries.forEach(([name, provider]) => {
        const item = node('details', undefined, 'import-group import-provider');
        item.append(node('summary', name));
        if (!provider || typeof provider !== 'object' || Array.isArray(provider)) { item.append(node('p','资源格式未识别，原样保留。','hint')); host.append(item); return; }
        const fields = node('div', undefined, 'provider-fields');
        if (typeof provider.type === 'string') fields.append(node('p', '类型：' + provider.type, 'hint'));
        providerField(fields, provider, 'url', '资源地址', 'url');
        providerField(fields, provider, 'path', '本地路径', 'text');
        providerField(fields, provider, 'interval', '更新间隔（秒）', 'number');
        if (isProxy && provider['health-check'] && typeof provider['health-check'] === 'object' && !Array.isArray(provider['health-check'])) {
          const health = provider['health-check'];
          providerField(fields, health, 'enable', '启用健康检查', 'checkbox');
          providerField(fields, health, 'url', '健康检查地址', 'url');
          providerField(fields, health, 'interval', '健康检查间隔（秒）', 'number');
          providerField(fields, health, 'lazy', '按需健康检查', 'checkbox');
        }
        item.append(fields); host.append(item);
      });
    }
  }
  function render() { $('#import-summary').textContent = `节点 ${(config.proxies || []).length} 个 · 策略组 ${(config['proxy-groups'] || []).length} 个 · 规则 ${(config.rules || []).length} 条`; renderBasic(); renderDns(); renderGroups(); renderRules(); renderNodes(); }
  document.querySelectorAll('[data-import-tab]').forEach(button => button.addEventListener('click', () => { document.querySelectorAll('[data-import-tab]').forEach(tab => tab.setAttribute('aria-selected', String(tab === button))); document.querySelectorAll('.import-panel').forEach(panel => { panel.hidden = panel.id !== 'import-panel-' + button.dataset.importTab; }); }));
  function invalidateInput() { revision++; invalidatePreview(); config=null; $('#import-workspace').hidden=true; }
  $('#import-file').addEventListener('change', async event => {
    const input = event.currentTarget, file = input.files[0]; if (!file) return;
    if (file.size > 1500000) { note.textContent='文件过大，最大支持 1.5 MB。'; input.value=''; return; }
    const current = revision, before = content.value;
    try {
      const text = await file.text();
      if (revision !== current || content.value !== before || input.files[0] !== file) { note.textContent='输入已变化，未覆盖当前内容。'; return; }
      content.value = text; invalidateInput(); note.textContent='文件已读取，请解析配置。';
    } catch { note.textContent='文件读取失败，请重试。'; }
    finally { if (input.files[0] === file) input.value = ''; }
  });
  content.addEventListener('input', invalidateInput);
  $('#import-fetch').addEventListener('click', async event => {
    const button=event.currentTarget, url=$('#import-url').value.trim(), before=content.value; const current=revision; button.disabled=true; note.textContent='正在读取远程配置...';
    try { const response=await fetch('/api/fetch-subscription',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})}); if (!response.ok) throw Error(); const text=await response.text(); if (revision!==current || content.value!==before || $('#import-url').value.trim()!==url) throw Error('内容已变化，未覆盖当前输入。'); content.value=text; invalidateInput(); note.textContent='远程配置已读取，请解析配置。'; } catch(error) { note.textContent=error.message || '读取失败，请检查 HTTPS 地址，或下载文件后导入。'; } finally { button.disabled=false; }
  });
  $('#import-parse').addEventListener('click', async event => {
    const button=event.currentTarget, current=revision, text=content.value; button.disabled=true; note.textContent='正在解析配置...';
    try { const response=await fetch('/api/import-parse',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({content:text})}); if (!response.ok) throw Error(); const data=await response.json(); if (revision!==current) throw Error('输入已变化，请重新解析。'); config=data.config; render(); $('#import-workspace').hidden=false; note.textContent='解析完成，可以编辑并下载。'; } catch(error) { note.textContent=error.message || '无法解析配置，请检查是否为有效的 Mihomo YAML。'; } finally { button.disabled=false; }
  });
  $('#import-preview').addEventListener('click', async event => {
    if (!config) return; const button=event.currentTarget, current=revision, previewCurrent=previewRevision; button.disabled=true; note.textContent='正在生成预览...';
    try { const response=await fetch('/api/import-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config})}); if (!response.ok) throw Error(); const data=await response.json(); if (revision!==current || previewRevision!==previewCurrent) throw Error('配置已变化，请重新预览。'); showPreview(data); setCenter(true); note.textContent='预览已生成。'; } catch(error) { note.textContent=error.message || '预览失败，请检查配置。'; } finally { button.disabled=false; }
  });
  $('#import-export').addEventListener('click', async event => {
    if (!config) return; const button=event.currentTarget, current=revision; button.disabled=true; note.textContent='正在生成配置...';
    try { const response=await fetch('/api/import-export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config})}); if (!response.ok) throw Error(); const blob=await response.blob(); if (revision!==current) throw Error('配置已变化，请重新下载。'); const url=URL.createObjectURL(blob); const a=node('a'); a.href=url; a.download='mihomo-edited.yaml'; a.click(); URL.revokeObjectURL(url); note.textContent='配置已下载，请在客户端检查后使用。'; } catch(error) { note.textContent=error.message || '导出失败，请检查配置。'; } finally { button.disabled=false; }
  });
})();
