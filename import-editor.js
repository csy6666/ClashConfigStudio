(() => {
  const $ = selector => document.querySelector(selector);
  const note = $('#import-status');
  const content = $('#import-content');
  let config = null;
  let revision = 0;
  const node = (tag, text, className) => { const el = document.createElement(tag); if (tag === 'input') el.type = 'text'; if (text !== undefined) el.textContent = text; if (className) el.className = className; return el; };
  function controlLabel(text, control) { const label = node('label', text); label.append(control); return label; }
  function selectValue(values, value) { const select = node('select'); if (!values.includes(value)) values = [value, ...values]; values.forEach(v => select.add(new Option(v, v))); select.value = value; return select; }
  function markChanged() { revision++; invalidatePreview(); $('#import-diagnostics').hidden=true; note.textContent = '配置已修改。'; }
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
  const reservedNames = new Set(['DIRECT','REJECT','REJECT-DROP','PASS','COMPATIBLE','GLOBAL','DNS_OUT']);
  const targetRules = new Set(['MATCH','DOMAIN','DOMAIN-SUFFIX','DOMAIN-KEYWORD','DOMAIN-REGEX','GEOSITE','GEOIP','IP-CIDR','IP-CIDR6','IP-SUFFIX','IP-ASN','SRC-IP-CIDR','SRC-IP-ASN','DST-PORT','SRC-PORT','IN-PORT','PROCESS-NAME','PROCESS-PATH','PROCESS-PATH-REGEX','RULE-SET','NETWORK','UID','INBOUND-TAG']);
  function renameReferences(oldName, newName) {
    for (const group of config['proxy-groups'] || []) if (Array.isArray(group.proxies)) group.proxies = group.proxies.map(name => name === oldName ? newName : name);
    for (const proxy of config.proxies || []) for (const key of ['proxy','dialer-proxy']) if (proxy[key] === oldName) proxy[key] = newName;
    if (config.proxy === oldName) config.proxy = newName;
    if (Array.isArray(config.rules)) config.rules = config.rules.map(rule => {
      if (typeof rule !== 'string') return rule;
      const parts = rule.split(',');
      if (!targetRules.has(parts[0])) return rule;
      const target = parts[0] === 'MATCH' ? 1 : 2;
      if (parts[target] === oldName) parts[target] = newName;
      return parts.join(',');
    });
  }
  function nameField(parent, object, label, refresh) {
    if (typeof object.name !== 'string') return;
    const input = node('input'); input.value = object.name; input.maxLength = 128; input.setAttribute('aria-label', label);
    input.addEventListener('change', () => {
      const next = input.value.trim(), old = object.name;
      const names = [...(config.proxies || []), ...(config['proxy-groups'] || [])].filter(item => item !== object).map(item => item.name).filter(value => typeof value === 'string');
      if (!next || reservedNames.has(next) || /[,\r\n\x00-\x1f\x7f]/.test(next) || names.includes(next)) { input.value = old; note.textContent = '名称不能为空、不能使用内置策略名、不能包含逗号或控制字符，也不能与其他节点或策略组重名。'; return; }
      if (next !== old && (config.rules || []).some(rule => typeof rule === 'string' && !targetRules.has(rule.split(',')[0]) && rule.split(/[,()]/).some(part => part.trim() === old))) { input.value=old; note.textContent='复杂或未知规则可能引用此名称，请先手动处理该规则再重命名。'; return; }
      if (next !== old) { renameReferences(old, next); object.name = next; markChanged(); refresh(); }
    });
    parent.append(controlLabel(label, input));
  }
  function editableFields(parent, object, fields, refresh) {
    const host = node('details', undefined, 'import-advanced'); const summary = node('summary', '常用高级字段（仅编辑原配置中已有的字段）'); host.append(summary);
    const controls = node('div', undefined, 'provider-fields'); let count = 0;
    for (const [key,label,type] of fields) {
      if (!Object.hasOwn(object, key)) continue;
      const value = object[key];
      if (type === 'string' && typeof value === 'string') {
        const input = node('input'); input.value = value; input.setAttribute('aria-label',label);
        input.addEventListener('change', () => { const next=input.value.trim(); if (!next || /[\x00-\x1f\x7f]/.test(next)) { input.value=object[key]; note.textContent='字段不能为空或包含控制字符。'; return; } if (next !== object[key]) { object[key]=next; markChanged(); } });
        controls.append(controlLabel(label,input)); count++;
      } else if (type === 'number' && Number.isSafeInteger(value)) {
        const input=node('input'); input.type='number'; input.step='1'; input.value=String(value); input.setAttribute('aria-label',label);
        input.addEventListener('change',()=>{ const next=Number(input.value); if (input.value==='' || !Number.isSafeInteger(next) || next<0 || next>2147483647) { input.value=String(object[key]); note.textContent='数值必须是 0 至 2147483647 的整数。'; return; } if (next!==object[key]) { object[key]=next; markChanged(); } });
        controls.append(controlLabel(label,input)); count++;
      } else if (type === 'boolean' && typeof value === 'boolean') {
        const input=node('input'); input.type='checkbox'; input.checked=value; input.setAttribute('aria-label',label); input.addEventListener('change',()=>{ if (input.checked!==object[key]) { object[key]=input.checked; markChanged(); } });
        controls.append(controlLabel(label,input)); count++;
      } else if (type === 'string-list' && Array.isArray(value) && value.every(item=>typeof item==='string')) {
        const input=node('textarea'); input.rows=3; input.value=value.join('\n'); input.setAttribute('aria-label',label); input.addEventListener('change',()=>{ const next=input.value.split(/\r?\n/).map(item=>item.trim()).filter(Boolean); if (next.some(item=>/[\x00-\x1f\x7f]/.test(item)) || new Set(next).size!==next.length) { input.value=object[key].join('\n'); note.textContent='列表不能包含控制字符或重复项。'; return; } object[key]=next; markChanged(); });
        controls.append(controlLabel(label+'（每行一项）',input)); count++;
      }
    }
    if (!count) return;
    host.append(controls); parent.append(host);
  }
  function validateReferences() {
    const proxies = config.proxies || [], groups = config['proxy-groups'] || [];
    const errors = [], groupNames = new Set(), proxyNames = new Set();
    for (const [items, names, kind] of [[groups,groupNames,'策略组'],[proxies,proxyNames,'节点']]) for (const item of items) {
      if (typeof item.name !== 'string' || !item.name.trim() || reservedNames.has(item.name)) errors.push(`${kind}名称缺失、无效或与内置策略名冲突。`);
      else if (names.has(item.name)) errors.push(`${kind}名称重复：${item.name}`);
      else names.add(item.name);
    }
    for (const name of groupNames) if (proxyNames.has(name)) errors.push(`节点与策略组名称冲突：${name}`);
    const known = new Set([...groupNames,...proxyNames,...reservedNames]);
    const graph = new Map(groups.map(group => [group.name, (Array.isArray(group.proxies) ? group.proxies : []).filter(name => groupNames.has(name))]));
    const visiting = new Set(), visited = new Set();
    function visit(name) {
      if (visiting.has(name)) return true;
      if (visited.has(name)) return false;
      visiting.add(name);
      for (const child of graph.get(name) || []) if (visit(child)) return true;
      visiting.delete(name); visited.add(name); return false;
    }
    for (const name of graph.keys()) if (visit(name)) { errors.push(`策略组引用存在循环：${name}`); break; }
    for (const group of groups) if (Array.isArray(group.proxies)) for (const member of group.proxies) if (typeof member === 'string' && !known.has(member) && !(Array.isArray(group.use) && group.use.length) && group['include-all'] !== true && group['include-all-providers'] !== true) errors.push(`策略组“${group.name}”引用了不存在的成员“${member}”。`);
    for (const rule of config.rules || []) if (typeof rule === 'string') {
      const parts = rule.split(',');
      if (!targetRules.has(parts[0])) continue;
      const target = parts[0] === 'MATCH' ? parts[1] : parts[2];
      if (target && !known.has(target)) errors.push(`规则“${rule}”的去向“${target}”不存在。`);
    }
    return [...new Set(errors)];
  }
  function referencesReady(action) {
    const errors = validateReferences();
    if (!errors.length) return true;
    note.textContent = `${action}已阻止：${errors.slice(0,3).join(' ')}${errors.length>3?' 还有其他引用问题。':''}`;
    return false;
  }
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
      nameField(body, group, '策略组名称', () => { head.textContent = `${group.name} · ${group.type || '未知类型'}`; renderGroups(); renderRules(); });
      if (typeof group.type === 'string') { const mode = selectValue(['select','url-test','fallback','load-balance'], group.type); mode.addEventListener('change', () => { group.type = mode.value; head.textContent = (group.name || '未命名策略组') + ' · ' + group.type; markChanged(); }); body.append(controlLabel('策略类型', mode)); }
      editableFields(body, group, [['url','测速地址','string'],['interval','测速间隔（秒）','number'],['tolerance','容差（毫秒）','number'],['lazy','按需测速','boolean'],['hidden','隐藏策略组','boolean'],['include-all','包含全部节点','boolean'],['filter','节点筛选表达式','string'],['exclude-filter','排除筛选表达式','string'],['exclude-type','排除节点类型','string-list'],['expected-status','预期 HTTP 状态码','string']], renderGroups);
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
    const targets = [...new Set([...reservedNames,...(config['proxy-groups'] || []).map(g => g.name),...(config.proxies || []).map(n => n.name)].filter(n => typeof n === 'string'))];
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
    (config.proxies || []).forEach(proxy=>{ const item=node('details',undefined,'import-group'); const head=node('summary',`${proxy.name || '未命名节点'} · ${proxy.type || '未知类型'}`); item.append(head); const fields=node('div',undefined,'provider-fields'); nameField(fields,proxy,'节点名称',()=>{ head.textContent=`${proxy.name} · ${proxy.type || '未知类型'}`; renderGroups(); renderRules(); }); inputField(fields,proxy,'server','服务器地址'); inputField(fields,proxy,'port','端口','number'); item.append(fields); editableFields(item,proxy,[['username','用户名','string'],['password','密码','string'],['uuid','UUID','string'],['cipher','加密方式','string'],['network','传输网络','string'],['servername','TLS 服务器名称','string'],['sni','SNI','string'],['client-fingerprint','客户端指纹','string'],['alterId','Alter ID','number'],['tls','启用 TLS','boolean'],['skip-cert-verify','跳过证书验证','boolean'],['udp','启用 UDP','boolean'],['tfo','TCP Fast Open','boolean'],['ip-version','IP 版本','string'],['interface-name','出口网卡','string'],['plugin','插件','string']], renderNodes); host.append(item); });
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
  async function diagnose() {
    const target=$('#import-diagnostic-target').value, host=$('#import-diagnostics'); host.hidden=true; host.replaceChildren();
    const response=await fetch('/api/import-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config,target})});
    if (!response.ok) throw new Error('兼容性诊断失败，请检查配置。');
    const data=await response.json(); host.hidden=!data.diagnostics?.length; if (!data.diagnostics?.length) return data;
    const title=node('strong',`兼容性诊断 · ${target==='clash-meta-legacy'?'旧版 Clash Meta':target==='generic'?'通用结构':'Mihomo / FlClash'}`); host.append(title);
    for(const item of data.diagnostics){const row=node('div',undefined,`diagnostic-item diagnostic-${item.level}`); row.append(node('strong',item.level==='error'?'阻止':'提示'),node('span',`${item.message} 建议：${item.remedy}`)); host.append(row);} return data;
  }
  document.querySelectorAll('[data-import-tab]').forEach(button => button.addEventListener('click', () => { document.querySelectorAll('[data-import-tab]').forEach(tab => tab.setAttribute('aria-selected', String(tab === button))); document.querySelectorAll('.import-panel').forEach(panel => { panel.hidden = panel.id !== 'import-panel-' + button.dataset.importTab; }); }));
  $('#import-diagnostic-target').addEventListener('change',()=>{ revision++; $('#import-diagnostics').hidden=true; invalidatePreview(); });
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
    if (!config || !referencesReady('预览')) return; const button=event.currentTarget, current=revision, previewCurrent=previewRevision; button.disabled=true; note.textContent='正在生成预览...';
    try { const data=await diagnose(); if (revision!==current || previewRevision!==previewCurrent) throw Error('配置已变化，请重新预览。'); showPreview(data); setCenter(true); note.textContent='预览已生成。'; } catch(error) { note.textContent=error.message || '预览失败，请检查配置。'; } finally { button.disabled=false; }
  });
  $('#import-export').addEventListener('click', async event => {
    if (!config || !referencesReady('导出')) return; const button=event.currentTarget, current=revision; button.disabled=true; note.textContent='正在生成配置...';
    try { const diagnostic=await diagnose(); if (revision!==current) throw new Error('配置已变化，请重新下载。'); if (diagnostic.diagnostics?.some(item=>item.level==='error')) throw new Error('兼容性诊断发现阻止项，请先处理诊断中的问题。'); const response=await fetch('/api/import-export',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config})}); if (!response.ok) throw Error(); const blob=await response.blob(); if (revision!==current) throw Error('配置已变化，请重新下载。'); const url=URL.createObjectURL(blob); const a=node('a'); a.href=url; a.download='mihomo-edited.yaml'; a.click(); URL.revokeObjectURL(url); note.textContent='配置已下载，请在客户端检查后使用。'; } catch(error) { note.textContent=error.message || '导出失败，请检查配置。'; } finally { button.disabled=false; }
  });
})();
