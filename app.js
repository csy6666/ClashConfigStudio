const modes = document.querySelectorAll('input[name="mode"]');
const presets = document.querySelectorAll('input[name="preset"]');
const input = document.querySelector('#content');
const status = document.querySelector('#status');
const selected = name => document.querySelector(`input[name="${name}"]:checked`).value;
let catalog = null;
let loadedNodes = [];
let loadedContent = '';
let loadedSubscriptionContent = null;
let loadedSubscriptionUrl = null;
let pendingShortLink = null;
function sourceContents() { return [input.value, ...[...document.querySelectorAll('.extra-source-content')].map(field => field.value)]; }
function sourceSnapshot() { return JSON.stringify(sourceContents()); }
function addSource(value = '', savedUrl = '') {
  const row = document.createElement('div'); row.className = 'extra-source';
  const heading = document.createElement('div'); heading.className = 'provider-heading';
  const label = document.createElement('strong'); label.textContent = '节点来源';
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除节点来源'; remove.setAttribute('aria-label', '删除节点来源'); remove.addEventListener('click', () => row.remove()); heading.append(label, remove);
  const content = document.createElement('textarea'); content.className = 'extra-source-content'; content.value = value; content.setAttribute('aria-label', '其他节点来源内容'); content.placeholder = '粘贴订阅内容或节点链接';
  const urlLabel = document.createElement('label'); urlLabel.className = 'field'; urlLabel.textContent = '订阅地址（可选）';
  const urlRow = document.createElement('div'); urlRow.className = 'subscription-row';
  const url = document.createElement('input'); url.type = 'url'; url.className = 'extra-source-url'; url.value = savedUrl; url.placeholder = 'https://example.com/sub'; url.setAttribute('aria-label', '其他订阅地址'); url.autocomplete = 'off';
  const fetchButton = document.createElement('button'); fetchButton.type = 'button'; fetchButton.className = 'button button--secondary'; fetchButton.textContent = '服务器读取';
  let fetchedContent = null, fetchedUrl = null;
  fetchButton.addEventListener('click', async () => {
    const requestedUrl = url.value.trim(), before = content.value;
    let parsed; try { parsed = new URL(requestedUrl); if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.hash || (parsed.port && parsed.port !== '443')) throw new Error(); } catch { status.textContent = '请填写有效的 HTTPS 443 订阅地址。'; return; }
    fetchButton.disabled = true; status.textContent = '正在读取其他订阅...';
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch('/api/fetch-subscription', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({url:requestedUrl}), cache:'no-store', signal:controller.signal});
      if (!response.ok) throw new Error();
      const text = await response.text();
      if (!row.isConnected || content.value !== before || url.value.trim() !== requestedUrl) throw new Error('来源已变化，读取结果未覆盖当前内容。');
      if (!text.trim()) throw new Error('订阅内容为空。');
      content.value = text; fetchedContent = text; fetchedUrl = requestedUrl; content.dispatchEvent(new Event('input', {bubbles:true}));
      status.textContent = '其他订阅已读取，请重新加载节点。';
    } catch (error) { status.textContent = error.message || '读取失败，请检查订阅地址和服务器网络。'; }
    finally { clearTimeout(timer); fetchButton.disabled = false; }
  });
  row.currentSubscriptionUrl = () => content.value === fetchedContent && url.value.trim() === fetchedUrl ? fetchedUrl : null;
  const fileLabel = document.createElement('label'); fileLabel.className = 'file-button source-file-label'; fileLabel.textContent = '选择文件';
  const file = document.createElement('input'); file.type = 'file'; file.accept = '.yaml,.yml,.txt,text/plain'; file.className = 'source-file';
  file.addEventListener('change', async () => {
    const selectedFile = file.files[0]; if (!selectedFile) return;
    if (selectedFile.size > 1900000) { status.textContent = '文件过大，请选择较小的文件。'; file.value = ''; return; }
    const before = content.value;
    try {
      const text = await selectedFile.text();
      if (!row.isConnected || file.files[0] !== selectedFile || content.value !== before) { status.textContent = '来源已变化，文件内容未覆盖当前输入。'; return; }
      content.value = text; content.dispatchEvent(new Event('input', {bubbles:true}));
    } catch { status.textContent = '文件读取失败，请重试。'; }
    finally { if (file.files[0] === selectedFile) file.value = ''; }
  });
  fileLabel.append(file); urlRow.append(url, fetchButton); row.append(heading, urlLabel, urlRow, content, fileLabel); document.querySelector('#additional-sources').append(row);
}
document.querySelector('#add-source').addEventListener('click', () => { if (document.querySelectorAll('.extra-source').length >= 7) { status.textContent = '最多添加 8 个节点来源。'; return; } addSource(); });
function renderNodeSelection(excluded = [], renames = []) {
  const list = document.querySelector('#node-selection-list');
  list.replaceChildren();
  loadedNodes.forEach((node, index) => {
    const label = document.createElement('label');
    label.dataset.protocol = node.type || '';
    const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.value = index; checkbox.checked = !excluded.includes(index);
    checkbox.addEventListener('change', updateNodeCount);
    const display = document.createElement('span'); display.className = 'node-label';
    const name = document.createElement('span'); name.className = 'node-name'; name.textContent = node.name; name.title = node.name;
    const type = document.createElement('span'); type.className = 'node-type'; type.textContent = node.type || '未知';
    display.append(name, type);
    const rename = document.createElement('input'); rename.type = 'text'; rename.className = 'node-rename'; rename.value = renames.find(item => item.index === index)?.name || ''; rename.placeholder = '保留原名称'; rename.setAttribute('aria-label', '重命名 ' + node.name); rename.maxLength = 256;
    label.append(checkbox, display, rename);
    list.append(label);
  });
  document.querySelector('#node-selection').hidden = !loadedNodes.length;
  const protocol = document.querySelector('#node-protocol'), previous = protocol.value;
  protocol.replaceChildren(new Option('全部协议', ''), ...[...new Set(loadedNodes.map(node => node.type || '').filter(Boolean))].sort().map(type => new Option(type, type)));
  if ([...protocol.options].some(option => option.value === previous)) protocol.value = previous;
  filterNodes(); updateNodeCount();
}
function filterNodes() {
  const query = document.querySelector('#node-search').value.trim().toLocaleLowerCase();
  const protocol = document.querySelector('#node-protocol').value;
  document.querySelectorAll('#node-selection-list label').forEach(label => { label.hidden = !label.textContent.toLocaleLowerCase().includes(query) || Boolean(protocol && label.dataset.protocol !== protocol); });
}
function updateNodeCount() {
  const boxes = [...document.querySelectorAll('#node-selection-list input[type=checkbox]')];
  document.querySelector('#node-selection-count').textContent = `已选择 ${boxes.filter(box => box.checked).length} / ${boxes.length} 个节点`;
}
function excludedNodeIndices() { return [...document.querySelectorAll('#node-selection-list input[type=checkbox]:not(:checked)')].map(box => Number(box.value)); }
function nodeRenames() { return [...document.querySelectorAll('#node-selection-list label')].map((label, index) => ({index, name:label.querySelector('.node-rename').value.trim()})).filter(item => item.name); }
document.querySelector('#node-search').addEventListener('input', filterNodes);
document.querySelector('#node-protocol').addEventListener('change', filterNodes);
document.querySelector('#dedupe-nodes').addEventListener('click', () => {
  const seen = new Set();
  document.querySelectorAll('#node-selection-list input[type=checkbox]').forEach(box => {
    if (!box.checked) return;
    const id = loadedNodes[Number(box.value)].id;
    if (seen.has(id)) box.checked = false; else seen.add(id);
  });
  updateNodeCount();
});
[['select-nodes', true], ['clear-nodes', false]].forEach(([id, checked]) => document.getElementById(id).addEventListener('click', () => {
  document.querySelectorAll('#node-selection-list label:not([hidden]) input[type=checkbox]').forEach(box => { box.checked = checked; }); updateNodeCount();
}));
const presetControl = document.querySelector('#advanced-preset');
document.querySelector('#base-settings').append(document.querySelector('#dns-preset').closest('label'));
function update() {
  const nodes = selected('mode') === 'nodes';
  const importing = selected('mode') === 'import';
  document.body.classList.toggle('import-mode', importing);
  document.querySelector('#import-editor-section').hidden = !importing;
  document.querySelector('#node-input').hidden = !nodes;
  document.querySelector('#additional-sources-section').hidden = !nodes;
  document.querySelector('#node-groups-section').hidden = !nodes;
  document.querySelector('#endpoint-section').hidden = !nodes;
  document.querySelector('#chain-section').hidden = !nodes;
  document.querySelector('#auto-link-section').hidden = !nodes;
  document.querySelector('#service-mapping-section').hidden = !nodes || !presetControl.value;
  document.querySelector('#summary-mode').textContent = nodes ? '包含节点' : '不包含';
  document.querySelector('#summary-preset').textContent = presetControl.value ? presetControl.selectedOptions[0].textContent : (selected('preset') === 'standard' ? '日常分流' : '全部走所选策略');
}
[...modes, ...presets].forEach(item => item.addEventListener('change', update));
presetControl.addEventListener('change', () => {
  document.querySelector('#policy-options').hidden = !presetControl.value;
  document.querySelector('#custom-policy').hidden = presetControl.value !== 'custom';
  update(); updateTargets();
});
const specialRules = {'广告拦截':'include-ads', '地理分流':'include-geo', 'cTrader':'include-ctrader', 'Pepperstone MT5':'include-mt5'};
function makeChoices(id, values) {
  const host = document.querySelector('#' + id);
  (id === 'services' ? ['广告拦截', ...values, 'cTrader', 'Pepperstone MT5', '地理分流'] : values).forEach(name => {
    const label = document.createElement('label');
    const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.value = name; checkbox.checked = true;
    if (id === 'services' && specialRules[name]) checkbox.id = specialRules[name];
    checkbox.addEventListener('change', updateTargets);
    label.append(checkbox, document.createTextNode(' ' + name));
    if (id === 'services') {
      const row = document.createElement('div'); row.className = 'service-choice';
      const controls = document.createElement('span'); controls.className = 'service-order-controls';
      for (const [direction, symbol, description] of [[-1, '↑', '上移'], [1, '↓', '下移']]) {
        const button = document.createElement('button'); button.type = 'button'; button.textContent = symbol; button.title = description + ' ' + name; button.setAttribute('aria-label', description + ' ' + name);
        button.addEventListener('click', () => {
          const neighbor = direction < 0 ? row.previousElementSibling : row.nextElementSibling;
          if (!neighbor) return;
          if (direction < 0) host.insertBefore(row, neighbor); else host.insertBefore(neighbor, row);
          button.focus();
        });
        controls.append(button);
      }
      row.append(label, controls); host.append(row);
    } else host.append(label);
  });
}
function chosen(id) { return [...document.querySelectorAll('#' + id + ' input:checked')].map(item => item.value); }
function chosenServices() { return chosen('services').filter(name => !Object.hasOwn(specialRules, name)); }
function targets() {
  const preset = presetControl.value;
  if (!catalog || !preset) return ['节点选择', 'DIRECT', 'REJECT'];
  const policy = preset === 'custom' ? {services: chosenServices(), regions: chosen('regions')} : catalog.presets[preset];
  const extras = selected('mode') === 'nodes' ? [...document.querySelectorAll('.group-name, .chain-name')].map(input => input.value.trim()).filter(Boolean) : [];
  const ctrader = preset === 'custom' ? document.querySelector('#include-ctrader').checked : policy.include_c_trader;
  const mt5 = preset === 'custom' ? document.querySelector('#include-mt5').checked : policy.include_mt5;
  return ['节点选择', '自动选择', 'Final', ...policy.regions, ...policy.services, ...(ctrader ? ['cTrader插件算法'] : []), ...(mt5 ? ['Pepperstone-MT5'] : []), ...extras, 'DIRECT', 'REJECT'];
}
function updateTargets() {
  document.querySelectorAll('.rule-target, .provider-target, .icon-target').forEach(select => {
    const old = select.value;
    const choices = select.classList.contains('icon-target') ? targets().filter(name => !['DIRECT','REJECT'].includes(name) && ![...document.querySelectorAll('.chain-name')].some(input => input.value.trim() === name)) : targets();
    select.replaceChildren(...[...new Set(choices)].map(name => new Option(name, name)));
    if (old && ![...select.options].some(item => item.value === old)) select.add(new Option(old + '（不可用）', old));
    if (old) select.value = old;
  });
  updateServiceMappings();
}
function activeServices() { return !catalog || !presetControl.value ? [] : presetControl.value === 'custom' ? chosenServices() : catalog.presets[presetControl.value].services; }
function activeGroups() { return selected('mode') === 'nodes' && presetControl.value ? [...document.querySelectorAll('.group-name')].map(input => input.value.trim()).filter(Boolean) : []; }
function updateServiceMappings() {
  document.querySelectorAll('.service-mapping').forEach(row => {
    for (const [selector, values] of [['.mapping-service', activeServices()], ['.mapping-group', activeGroups()]]) {
      const select = row.querySelector(selector); const old = select.value;
      select.replaceChildren(new Option('请选择', ''), ...[...new Set(values)].map(value => new Option(value, value)));
      if (old && !values.includes(old)) select.add(new Option(old + '（不可用）', old));
      if (old) select.value = old;
    }
  });
}
function addServiceMapping(saved = {}) {
  const row = document.createElement('div'); row.className = 'service-mapping';
  const service = document.createElement('select'); service.className = 'mapping-service'; service.setAttribute('aria-label', '服务策略组');
  const group = document.createElement('select'); group.className = 'mapping-group'; group.setAttribute('aria-label', '关联节点组');
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除关联'; remove.setAttribute('aria-label', '删除服务关联'); remove.addEventListener('click', () => row.remove());
  row.append(service, group, remove); document.querySelector('#service-mappings').append(row); updateServiceMappings();
  for (const [select, value] of [[service, saved.service], [group, saved.group]]) { if (value && ![...select.options].some(option => option.value === value)) select.add(new Option(value + '（不可用）', value)); if (value) select.value = value; }
}
function getServiceMappings() { return [...document.querySelectorAll('.service-mapping')].map(row => ({service:row.querySelector('.mapping-service').value, group:row.querySelector('.mapping-group').value})); }
document.querySelector('#add-service-mapping').addEventListener('click', () => { if (document.querySelectorAll('.service-mapping').length >= 128) { status.textContent = '最多添加 128 条服务关联。'; return; } addServiceMapping(); });
fetch('/api/options').then(response => { if (!response.ok) throw new Error(); return response.json(); }).then(data => {
  catalog = data; makeChoices('services', data.services); makeChoices('regions', data.regions); updateTargets(); document.querySelector('#load-draft').disabled = false; document.querySelector('#load-profile').disabled = false;
}).catch(() => { status.textContent = '规则选项加载失败，请刷新页面重试。'; presetControl.disabled = true; });
document.querySelectorAll('[data-check]').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('#' + button.dataset.check + ' input').forEach(item => { item.checked = button.dataset.value === 'true'; }); updateTargets();
}));
document.querySelectorAll('input[name="mode"]').forEach(input => input.addEventListener('change', updateTargets));
const inputNodesStatus = document.querySelector('#input-nodes-status');
const nodesStatus = document.querySelector('#nodes-status');
new MutationObserver(() => { inputNodesStatus.textContent = nodesStatus.textContent; }).observe(nodesStatus, {childList:true, characterData:true, subtree:true});
document.querySelector('#load-nodes-from-input').addEventListener('click', () => document.querySelector('#load-nodes').click());
document.querySelector('#load-nodes').addEventListener('click', async event => {
  const button = event.currentTarget;
  const note = document.querySelector('#nodes-status');
  if (sourceContents().some(value => !value.trim())) { note.textContent = '请先粘贴节点内容、选择文件，或读取订阅地址后再加载节点。'; return; }
  const requestedContent = sourceSnapshot();
  button.disabled = true; note.textContent = '正在加载...';
  try {
    const response = await fetch('/api/nodes', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({sources:JSON.parse(requestedContent)})});
    if (!response.ok) throw new Error(response.status === 429 || response.status === 503 ? '请求过于频繁或服务繁忙，请稍后重试。' : response.status === 413 ? '节点内容过大，请减少内容后重试。' : '节点解析失败，请检查内容格式；订阅地址需要先点击读取。');
    const data = await response.json();
    if (sourceSnapshot() !== requestedContent) { note.textContent = '节点内容已变化，请重新加载。'; return; }
    loadedNodes = data.nodes; loadedContent = requestedContent;
    renderNodeSelection();
    document.querySelector('#custom-groups').replaceChildren();
    document.querySelector('#endpoint-list').replaceChildren();
    document.querySelector('#chain-list').replaceChildren();
    updateTargets();
    document.querySelector('#add-endpoint').disabled = !loadedNodes.some(node => node.network === 'ws');
    document.querySelector('#add-chain').disabled = loadedNodes.length < 2;
    document.querySelector('#add-group').disabled = !loadedNodes.length;
    note.textContent = `已加载 ${loadedNodes.length} 个节点`;
  } catch (error) { note.textContent = error instanceof TypeError ? '无法连接服务器，请检查网络后重试。' : (error.message || '节点加载失败，请检查输入内容。'); }
  finally { button.disabled = false; }
});
function addGroup(saved = null) {
  if (sourceSnapshot() !== loadedContent) { document.querySelector('#nodes-status').textContent = '节点内容已变化，请重新加载。'; return; }
  if (!presetControl.value) { presetControl.value = 'full'; presetControl.dispatchEvent(new Event('change')); }
  const group = document.createElement('div'); group.className = 'group-editor';
  const name = document.createElement('input'); name.className = 'group-name'; name.placeholder = '节点组名称'; name.setAttribute('aria-label', '节点组名称');
  name.addEventListener('input', updateTargets);
  const mode = document.createElement('select'); mode.className = 'group-mode'; mode.setAttribute('aria-label', '节点组策略');
  [['select','手动选择'],['url-test','自动测速'],['fallback','故障转移'],['load-balance','负载均衡']].forEach(([value,label]) => mode.add(new Option(label,value)));
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除节点组'; remove.setAttribute('aria-label', '删除节点组'); remove.addEventListener('click', () => { group.remove(); updateTargets(); });
  const header = document.createElement('div'); header.className = 'group-header'; header.append(name, mode, remove);
  const list = document.createElement('div'); list.className = 'node-list';
  loadedNodes.forEach(node => { const label = document.createElement('label'); const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.value = node.id; const text = document.createElement('span'); text.className = 'node-name'; text.textContent = node.name + ' · ' + node.type; text.title = node.name; label.append(checkbox, text); list.append(label); });
  group.append(header, list); document.querySelector('#custom-groups').append(group);
  if (saved) { name.value = saved.name; mode.value = saved.mode; list.querySelectorAll('input').forEach(box => { box.checked = saved.node_ids.includes(box.value); }); }
  updateTargets();
}
document.querySelector('#add-group').addEventListener('click', () => addGroup());
function addEndpoint(saved = {}) {
  if (sourceSnapshot() !== loadedContent) { document.querySelector('#nodes-status').textContent = '节点内容已变化，请重新加载。'; return; }
  const row = document.createElement('div'); row.className = 'endpoint-editor';
  const header = document.createElement('div'); header.className = 'provider-heading';
  const title = document.createElement('strong'); title.textContent = '优选地址规则';
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除优选规则'; remove.setAttribute('aria-label', '删除优选规则'); remove.addEventListener('click', () => row.remove()); header.append(title, remove);
  const fields = document.createElement('div'); fields.className = 'provider-fields';
  const modeLabel = document.createElement('label'); modeLabel.textContent = '处理方式';
  const mode = document.createElement('select'); mode.className = 'endpoint-mode'; mode.add(new Option('替换为第一个地址', 'replace')); mode.add(new Option('为每个地址生成节点', 'expand')); mode.value = saved.mode || 'replace'; modeLabel.append(mode);
  const suffixLabel = document.createElement('label'); suffixLabel.textContent = '节点名称后缀';
  const suffix = document.createElement('input'); suffix.className = 'endpoint-suffix'; suffix.value = saved.name_suffix || ''; suffix.placeholder = '例如 电信'; suffix.maxLength = 64; suffixLabel.append(suffix);
  fields.append(modeLabel, suffixLabel);
  const addressLabel = document.createElement('label'); addressLabel.className = 'field'; addressLabel.textContent = '优选 IP 或域名（每行一个）';
  const addresses = document.createElement('textarea'); addresses.className = 'endpoint-addresses'; addresses.value = (saved.addresses || []).join('\n'); addresses.setAttribute('aria-label', '优选 IP 或域名');
  const nodeTitle = document.createElement('div'); nodeTitle.className = 'field'; nodeTitle.textContent = '适用节点';
  const list = document.createElement('div'); list.className = 'node-list';
  loadedNodes.filter(node => node.network === 'ws').forEach(node => { const label = document.createElement('label'); const box = document.createElement('input'); box.type = 'checkbox'; box.value = node.id; box.checked = (saved.node_ids || []).includes(node.id); const text = document.createElement('span'); text.className = 'node-name'; text.textContent = node.name; text.title = node.name; label.append(box, text); list.append(label); });
  row.append(header, fields, addressLabel, addresses, nodeTitle, list); document.querySelector('#endpoint-list').append(row);
}
document.querySelector('#add-endpoint').addEventListener('click', () => { if (document.querySelectorAll('.endpoint-editor').length >= 8) { status.textContent = '最多添加 8 条优选规则。'; return; } addEndpoint(); });
function getEndpoints() { return [...document.querySelectorAll('.endpoint-editor')].map(row => ({mode:row.querySelector('.endpoint-mode').value, name_suffix:row.querySelector('.endpoint-suffix').value.trim(), addresses:row.querySelector('.endpoint-addresses').value.split(/\r?\n/).map(item => item.trim()).filter(Boolean), node_ids:[...row.querySelectorAll('.node-list input:checked')].map(box => box.value)})); }
let chainNodeChoices = [], chainChoicesSnapshot = '';
function chainSnapshot() { return JSON.stringify({sources:sourceContents(), excluded_node_indices:excludedNodeIndices(), node_renames:nodeRenames(), endpoint_overrides:getEndpoints()}); }
document.querySelector('#refresh-chain-nodes').addEventListener('click', async event => {
  const note = document.querySelector('#chain-nodes-status');
  const button = event.currentTarget;
  if (!loadedNodes.length || sourceSnapshot() !== loadedContent) { note.textContent = '请先加载当前节点。'; return; }
  const snapshot = chainSnapshot(); button.disabled = true; note.textContent = '正在刷新...';
  try {
    const response = await fetch('/api/chain-nodes', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({mode:'nodes', preset:'full', sources:sourceContents(), options:{excluded_node_indices:excludedNodeIndices(), node_renames:nodeRenames(), endpoint_overrides:getEndpoints()}})});
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (snapshot !== chainSnapshot()) throw new Error();
    chainNodeChoices = data.nodes; chainChoicesSnapshot = snapshot;
    document.querySelector('#add-chain').disabled = data.nodes.length < 2;
    document.querySelectorAll('.chain-hop-node').forEach(select => select.dispatchEvent(new Event('focus')));
    note.textContent = `已刷新 ${data.nodes.length} 个链路节点。`;
  } catch { chainChoicesSnapshot = ''; note.textContent = '刷新失败，请检查节点筛选、名称和优选地址。'; }
  finally { button.disabled = false; }
});
function addChain(saved = {}) {
  if (sourceSnapshot() !== loadedContent) { document.querySelector('#nodes-status').textContent = '节点内容已变化，请重新加载。'; return; }
  if (!presetControl.value) { presetControl.value = 'full'; presetControl.dispatchEvent(new Event('change')); }
  const row = document.createElement('div'); row.className = 'chain-editor';
  const header = document.createElement('div'); header.className = 'group-header';
  const name = document.createElement('input'); name.className = 'chain-name'; name.placeholder = '链路名称'; name.setAttribute('aria-label', '链路名称'); name.value = saved.name || ''; name.maxLength = 80;
  name.addEventListener('input', updateTargets);
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.setAttribute('aria-label', '删除链路'); remove.title = '删除链路'; remove.addEventListener('click', () => { row.remove(); updateTargets(); }); header.append(name, remove);
  const hops = document.createElement('div'); hops.className = 'chain-hops';
  function addHop(id = '') {
    if (hops.children.length >= 8) return;
    const item = document.createElement('div'); item.className = 'chain-hop';
    const select = document.createElement('select'); select.className = 'chain-hop-node'; select.setAttribute('aria-label', '链路节点'); select.add(new Option('选择节点', ''));
    function populate() {
      const current = select.value || id;
      select.replaceChildren(new Option('选择节点或入口组', ''));
      if (item === hops.firstElementChild) document.querySelectorAll('.group-editor .group-name').forEach(input => { if (input.value.trim()) select.add(new Option(input.value.trim() + ' · 节点组', 'group:' + input.value.trim())); });
      loadedNodes.forEach(node => select.add(new Option(node.name + ' · ' + node.type, node.id)));
      if (chainChoicesSnapshot === chainSnapshot()) chainNodeChoices.forEach(node => select.add(new Option(node.name + ' · 优选/输出节点', `variant:${node.id}:${node.variant_id}`)));
      if (current && ![...select.options].some(option => option.value === current)) select.add(new Option('节点或分组不可用', current));
      select.value = current;
    }
    select.addEventListener('focus', populate);
    const del = document.createElement('button'); del.type = 'button'; del.className = 'remove-rule'; del.textContent = '×'; del.setAttribute('aria-label', '删除跳'); del.title = '删除跳'; del.addEventListener('click', () => { if (hops.children.length > 2) item.remove(); });
    item.append(select, del); hops.append(item); populate();
  }
  const add = document.createElement('button'); add.type = 'button'; add.className = 'file-button'; add.textContent = '＋ 添加一跳'; add.addEventListener('click', () => addHop());
  (saved.node_ids?.length >= 2 ? saved.node_ids : ['', '']).forEach(id => addHop(id));
  const settings = document.createElement('div'); settings.className = 'provider-fields chain-settings';
  function setting(labelText, control) { const label = document.createElement('label'); label.textContent = labelText; label.append(control); settings.append(label); }
  const health = document.createElement('select'); health.className = 'chain-health'; [['off','沿用入口策略'],['url-test','整链自动测速'],['fallback','整链故障转移'],['load-balance','整链负载均衡']].forEach(([value,label]) => health.add(new Option(label,value))); health.value = saved.health?.mode || 'off'; setting('链路策略', health);
  const url = document.createElement('input'); url.className = 'chain-url'; url.type = 'url'; url.value = saved.health?.url || 'https://www.gstatic.com/generate_204'; setting('检测地址', url);
  const interval = document.createElement('input'); interval.className = 'chain-interval'; interval.type = 'number'; interval.min = '30'; interval.max = '86400'; interval.value = saved.health?.interval ?? 300; setting('检测间隔（秒）', interval);
  const tolerance = document.createElement('input'); tolerance.className = 'chain-tolerance'; tolerance.type = 'number'; tolerance.min = '0'; tolerance.max = '10000'; tolerance.value = saved.health?.tolerance ?? 50; setting('测速容差（毫秒）', tolerance);
  const refreshHealth = () => { [url,interval,tolerance].forEach(control => { control.disabled = health.value === 'off'; }); }; health.addEventListener('change', refreshHealth); refreshHealth();
  row.append(header, hops, add, settings); document.querySelector('#chain-list').append(row);
  updateTargets();
}
function getChains() { return [...document.querySelectorAll('.chain-editor')].map(row => ({name:row.querySelector('.chain-name').value.trim(), node_ids:[...row.querySelectorAll('.chain-hop-node')].map(item => item.value), health:{mode:row.querySelector('.chain-health').value, url:row.querySelector('.chain-url').value.trim(), interval:Number(row.querySelector('.chain-interval').value), tolerance:Number(row.querySelector('.chain-tolerance').value)}})); }
document.querySelector('#add-chain').addEventListener('click', () => { if (document.querySelectorAll('.chain-editor').length >= 16) { status.textContent = '最多添加 16 条链路。'; return; } addChain(); });
function orderControls(row, label) {
  const controls = document.createElement('div'); controls.className = 'order-controls';
  for (const [direction, symbol, action] of [[-1, '↑', '上移'], [1, '↓', '下移']]) {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = symbol; button.className = 'remove-rule'; button.title = action + label; button.setAttribute('aria-label', action + label);
    button.addEventListener('click', () => {
      const neighbor = direction < 0 ? row.previousElementSibling : row.nextElementSibling;
      if (!neighbor) return;
      if (direction < 0) row.parentNode.insertBefore(row, neighbor); else row.parentNode.insertBefore(neighbor, row);
      button.focus();
    }); controls.append(button);
  }
  return controls;
}
function addRule(saved = null) {
  const row = document.createElement('div'); row.className = 'rule-row';
  const type = document.createElement('select'); type.className = 'rule-type'; type.setAttribute('aria-label', '规则类型');
  [['DOMAIN-SUFFIX','域名及子域名'],['DOMAIN','完整域名'],['DOMAIN-KEYWORD','域名关键词'],['IP-CIDR','IPv4 网段'],['IP-CIDR6','IPv6 网段'],['GEOSITE','GeoSite 分类'],['GEOIP','GeoIP 国家代码']].forEach(([value, label]) => type.add(new Option(label, value)));
  const value = document.createElement('input'); value.className = 'rule-value'; value.placeholder = '例如 example.com'; value.setAttribute('aria-label', '匹配内容');
  const target = document.createElement('select'); target.className = 'rule-target'; target.setAttribute('aria-label', '规则去向');
  const resolveLabel = document.createElement('label'); resolveLabel.className = 'rule-resolve-label';
  const noResolve = document.createElement('input'); noResolve.type = 'checkbox'; noResolve.className = 'rule-no-resolve'; noResolve.checked = Boolean(saved?.no_resolve);
  resolveLabel.append(noResolve, document.createTextNode(' 不主动解析域名（no-resolve）'));
  const updateResolve = () => { resolveLabel.hidden = !['IP-CIDR','IP-CIDR6','GEOIP'].includes(type.value); if (resolveLabel.hidden) noResolve.checked = false; };
  type.addEventListener('change', updateResolve);
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除规则'; remove.setAttribute('aria-label', '删除规则'); remove.addEventListener('click', () => row.remove());
  const controls = orderControls(row, '规则'); controls.append(remove);
  row.append(type, value, target, controls, resolveLabel); document.querySelector('#rule-list').append(row); updateTargets();
  if (saved) { type.value = saved.type; value.value = saved.value; if (![...target.options].some(option => option.value === saved.target)) target.add(new Option(saved.target + '（不可用）', saved.target)); target.value = saved.target; }
  updateResolve();
}
document.querySelector('#add-rule').addEventListener('click', () => addRule());
function addProvider(saved = {}) {
  const row = document.createElement('div'); row.className = 'provider-editor';
  const heading = document.createElement('div'); heading.className = 'provider-heading';
  const title = document.createElement('strong'); title.textContent = '规则集';
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除规则集'; remove.setAttribute('aria-label', '删除规则集'); remove.addEventListener('click', () => row.remove());
  const controls = orderControls(row, '规则集'); controls.append(remove);
  heading.append(title, controls); row.append(heading);
  const fields = document.createElement('div'); fields.className = 'provider-fields';
  function field(labelText, control) { const label = document.createElement('label'); label.textContent = labelText; label.append(control); fields.append(label); return control; }
  function inputField(label, cls, placeholder, value, type = 'text') { const el = document.createElement('input'); el.className = cls; el.type = type; el.placeholder = placeholder; el.value = value; return field(label, el); }
  function selectField(label, cls, entries, value) { const el = document.createElement('select'); el.className = cls; entries.forEach(([v, text]) => el.add(new Option(text, v))); if (value) el.value = value; return field(label, el); }
  inputField('名称（英文、数字、下划线）', 'provider-name', '例如 streaming', saved.name || '');
  inputField('规则集 HTTPS 地址', 'provider-url', 'https://example.com/rules.yaml', saved.url || '', 'url');
  selectField('规则类型', 'provider-behavior', [['domain','域名'],['ipcidr','IP 网段'],['classical','混合规则']], saved.behavior);
  selectField('文件格式', 'provider-format', [['yaml','YAML'],['text','文本'],['mrs','MRS']], saved.format);
  inputField('更新间隔（秒）', 'provider-interval', '', saved.interval ?? 86400, 'number');
  const target = selectField('规则去向', 'provider-target', [], '');
  row.append(fields); document.querySelector('#provider-list').append(row); updateTargets();
  if (saved.outbound) { if (![...target.options].some(option => option.value === saved.outbound)) target.add(new Option(saved.outbound + '（不可用）', saved.outbound)); target.value = saved.outbound; }
}
document.querySelector('#add-provider').addEventListener('click', () => {
  if (document.querySelectorAll('.provider-editor').length >= 8) { status.textContent = '最多添加 8 个规则集。'; return; }
  addProvider();
});
function getProviders() {
  return [...document.querySelectorAll('.provider-editor')].map(row => ({name:row.querySelector('.provider-name').value.trim(), url:row.querySelector('.provider-url').value.trim(), behavior:row.querySelector('.provider-behavior').value, format:row.querySelector('.provider-format').value, interval:Number(row.querySelector('.provider-interval').value), outbound:row.querySelector('.provider-target').value}));
}
function addCustomIcon(saved = {}) {
  const row = document.createElement('div'); row.className = 'custom-icon-row';
  const target = document.createElement('select'); target.className = 'icon-target'; target.setAttribute('aria-label', '图标策略组');
  const url = document.createElement('input'); url.type = 'url'; url.className = 'icon-url'; url.placeholder = 'https://example.com/icon.png'; url.setAttribute('aria-label', '图标链接'); url.value = saved.url || '';
  const presets = document.createElement('select'); presets.className = 'icon-preset'; presets.setAttribute('aria-label', '图标预设');
  const refreshPresets = () => { presets.replaceChildren(new Option('选择图标预设', ''), ...(catalog?.icon_choices || []).filter(item => item.name.startsWith(target.value + ' · ')).map(item => new Option(item.name, item.url))); };
  target.addEventListener('change', refreshPresets);
  presets.addEventListener('change', () => { if (presets.value) { url.value = presets.value; url.dispatchEvent(new Event('input', {bubbles:true})); } });
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-rule'; remove.textContent = '×'; remove.title = '删除图标'; remove.setAttribute('aria-label', '删除图标'); remove.addEventListener('click', () => row.remove());
  row.append(target, url, remove, presets); document.querySelector('#custom-icon-list').append(row); updateTargets();
  if (saved.group) { if (![...target.options].some(option => option.value === saved.group)) target.add(new Option(saved.group + '（不可用）', saved.group)); target.value = saved.group; }
  refreshPresets();
}
function getCustomIcons() { return [...document.querySelectorAll('.custom-icon-row')].map(row => ({group:row.querySelector('.icon-target').value, url:row.querySelector('.icon-url').value.trim()})); }
document.querySelector('#add-custom-icon').addEventListener('click', () => { if (document.querySelectorAll('.custom-icon-row').length >= 128) { status.textContent = '最多添加 128 个图标。'; return; } addCustomIcon(); });
const draftKey = 'clash-config-studio-draft-v1';
const draftFields = ['advanced-preset','port','dns','group-mode','service-mode','icon-set','dns-preset','ipv6','allow-lan','include-ads','include-geo','include-ctrader','include-mt5','subscription-url','node-sort'];
function collectDraft() {
    if (!catalog) throw new Error('规则选项尚未加载，请稍后再保存。');
    if (document.querySelectorAll('.group-editor').length && loadedContent !== sourceSnapshot()) throw new Error('节点内容已变化，请重新加载节点后保存。');
    const fields = Object.fromEntries(draftFields.map(id => { const el = document.getElementById(id); return [id, el.type === 'checkbox' ? el.checked : el.value]; }));
    const groups = [...document.querySelectorAll('.group-editor')].map(group => ({name:group.querySelector('.group-name').value, mode:group.querySelector('.group-mode').value, node_ids:[...group.querySelectorAll('.node-list input:checked')].map(box => box.value)}));
    const rules = [...document.querySelectorAll('.rule-row')].map(row => ({type:row.querySelector('.rule-type').value, value:row.querySelector('.rule-value').value, target:row.querySelector('.rule-target').value, no_resolve:row.querySelector('.rule-no-resolve').checked}));
    if (loadedNodes.length && loadedContent !== sourceSnapshot()) throw new Error('节点内容已变化，请重新加载节点后保存。');
    return {version:1, mode:selected('mode'), preset:selected('preset'), content:input.value, additional_sources:sourceContents().slice(1), additional_source_urls:[...document.querySelectorAll('.extra-source-url')].map(field => field.value), fields, services:chosenServices(), service_list_order:[...document.querySelectorAll('#services input')].map(input => input.value), regions:chosen('regions'), nodes:loadedNodes, excluded_nodes:excludedNodeIndices(), node_renames:nodeRenames(), groups, rules, providers:getProviders(), endpoints:getEndpoints(), chains:getChains(), service_mappings:getServiceMappings(), custom_icons:getCustomIcons()};
}
document.querySelector('#save-draft').addEventListener('click', () => {
  const note = document.querySelector('#draft-status');
  try {
    localStorage.setItem(draftKey, JSON.stringify(collectDraft()));
    note.textContent = '草稿已保存在当前浏览器。';
  } catch (error) { note.textContent = error.name === 'QuotaExceededError' ? '浏览器存储空间不足，原有配置未更改。' : (error.message || '保存失败，请检查浏览器存储空间。'); }
});
function restoreDraft(draft) {
    if (!draft || draft.version !== 1 || !draft.fields || !Array.isArray(draft.services) || !Array.isArray(draft.regions) || !Array.isArray(draft.nodes) || !Array.isArray(draft.groups) || !Array.isArray(draft.rules)) throw new Error('没有可用的本机草稿。');
    const mode = document.querySelector(`input[name="mode"][value="${draft.mode}"]`);
    const preset = document.querySelector(`input[name="preset"][value="${draft.preset}"]`);
    if (!mode || !preset || typeof draft.content !== 'string') throw new Error('草稿格式无效。');
    mode.checked = true; preset.checked = true; input.value = draft.content;
    loadedSubscriptionContent = null; loadedSubscriptionUrl = null;
    document.querySelector('#additional-sources').replaceChildren(); (draft.additional_sources || []).forEach((source, index) => addSource(source, (draft.additional_source_urls || [])[index] || ''));
    draftFields.forEach(id => { const el = document.getElementById(id); if (el.type === 'checkbox') el.checked = draft.fields[id] === true; else el.value = draft.fields[id] ?? (id === 'node-sort' ? 'source' : ''); });
    ['services','regions'].forEach(id => document.querySelectorAll('#' + id + ' input').forEach(box => { if (!Object.hasOwn(specialRules, box.value)) box.checked = draft[id].includes(box.value); }));
    if (Array.isArray(draft.service_list_order)) {
      const host = document.querySelector('#services');
      const rows = new Map([...host.children].map(row => [row.querySelector('input').value, row]));
      draft.service_list_order.forEach(name => { if (rows.has(name)) { host.append(rows.get(name)); rows.delete(name); } });
      rows.forEach(row => host.append(row));
    }
    presetControl.dispatchEvent(new Event('change'));
    loadedNodes = draft.nodes; loadedContent = sourceSnapshot(); document.querySelector('#add-group').disabled = !loadedNodes.length;
    renderNodeSelection(Array.isArray(draft.excluded_nodes) ? draft.excluded_nodes : [], Array.isArray(draft.node_renames) ? draft.node_renames : []);
    document.querySelector('#custom-groups').replaceChildren(); draft.groups.forEach(group => addGroup(group));
    document.querySelector('#add-endpoint').disabled = !loadedNodes.some(node => node.network === 'ws');
    document.querySelector('#endpoint-list').replaceChildren(); (draft.endpoints || []).forEach(endpoint => addEndpoint(endpoint));
    document.querySelector('#add-chain').disabled = loadedNodes.length < 2;
    document.querySelector('#chain-list').replaceChildren(); (draft.chains || []).forEach(chain => addChain(chain));
    document.querySelector('#service-mappings').replaceChildren(); (draft.service_mappings || []).forEach(mapping => addServiceMapping(mapping));
    document.querySelector('#rule-list').replaceChildren(); draft.rules.forEach(rule => addRule(rule));
    document.querySelector('#provider-list').replaceChildren(); (draft.providers || []).forEach(provider => addProvider(provider));
    document.querySelector('#custom-icon-list').replaceChildren(); (draft.custom_icons || []).forEach(icon => addCustomIcon(icon));
    document.querySelector('#nodes-status').textContent = loadedNodes.length ? `已恢复 ${loadedNodes.length} 个节点` : '';
    update();
}
document.querySelector('#load-draft').addEventListener('click', () => {
  const note = document.querySelector('#draft-status');
  try {
    restoreDraft(JSON.parse(localStorage.getItem(draftKey))); note.textContent = '草稿已恢复。';
  } catch (error) { note.textContent = error.message || '草稿无法恢复。'; }
});
document.querySelector('#delete-draft').addEventListener('click', () => {
  try { localStorage.removeItem(draftKey); document.querySelector('#draft-status').textContent = '本机草稿已删除。'; }
  catch { document.querySelector('#draft-status').textContent = '删除失败，请检查浏览器设置。'; }
});
const profilesKey = 'clash-config-studio-profiles-v1';
function readProfiles() {
  const value = JSON.parse(localStorage.getItem(profilesKey) || '[]');
  if (!Array.isArray(value) || value.some(item => !item || typeof item.name !== 'string' || !item.draft)) throw new Error('本机配置数据格式无效。');
  return value;
}
function refreshProfiles(selectedName = '') {
  const select = document.querySelector('#profile-select');
  select.replaceChildren(new Option('选择配置', ''), ...readProfiles().map(item => new Option(item.name, item.name)));
  select.value = selectedName;
}
try { refreshProfiles(); } catch { document.querySelector('#profile-status').textContent = '本机配置无法读取。'; }
document.querySelector('#profile-select').addEventListener('change', event => { document.querySelector('#profile-name').value = event.currentTarget.value; });
document.querySelector('#save-profile').addEventListener('click', () => {
  const note = document.querySelector('#profile-status');
  try {
    const name = document.querySelector('#profile-name').value.trim();
    if (!name || name.length > 64 || /[\x00-\x1f\x7f]/.test(name)) throw new Error('请填写有效的配置名称（最多 64 个字符）。');
    const draft = collectDraft(), profiles = readProfiles();
    const index = profiles.findIndex(item => item.name === name);
    if (index >= 0 && !window.confirm('将覆盖同名本机配置，继续吗？')) return;
    if (index < 0 && profiles.length >= 50) throw new Error('最多保存 50 个本机配置。');
    if (index >= 0) profiles[index] = {name, draft}; else profiles.push({name, draft});
    localStorage.setItem(profilesKey, JSON.stringify(profiles)); refreshProfiles(name); note.textContent = '配置已保存在当前浏览器。';
  } catch (error) { note.textContent = error.name === 'QuotaExceededError' ? '浏览器存储空间不足，原有配置未更改。' : (error.message || '保存失败，请检查浏览器存储空间。'); }
});
document.querySelector('#load-profile').addEventListener('click', () => {
  const note = document.querySelector('#profile-status');
  try {
    const name = document.querySelector('#profile-select').value;
    const profile = readProfiles().find(item => item.name === name);
    if (!name || !profile) throw new Error('请选择一个本机配置。');
    restoreDraft(profile.draft); document.querySelector('#profile-name').value = name; note.textContent = '配置已打开。';
  } catch (error) { note.textContent = error.message || '配置无法打开。'; }
});
document.querySelector('#delete-profile').addEventListener('click', () => {
  const note = document.querySelector('#profile-status');
  try {
    const name = document.querySelector('#profile-select').value;
    const profiles = readProfiles();
    if (!name || !profiles.some(item => item.name === name)) throw new Error('请选择一个本机配置。');
    if (!window.confirm('删除所选本机配置？此操作无法撤销。')) return;
    localStorage.setItem(profilesKey, JSON.stringify(profiles.filter(item => item.name !== name)));
    refreshProfiles(); document.querySelector('#profile-name').value = ''; note.textContent = '本机配置已删除。';
  } catch (error) { note.textContent = error.message || '删除失败，请检查浏览器设置。'; }
});
async function fetchSubscription(event, viaServer) {
  const note = document.querySelector('#subscription-status');
  const requestedUrl = document.querySelector('#subscription-url').value.trim();
  let url;
  try {
    url = new URL(requestedUrl);
    if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw new Error();
    if (viaServer && url.port && url.port !== '443') throw new Error();
  } catch { note.textContent = '请输入不含登录信息和片段的 HTTPS 订阅地址。'; return; }
  const oldContent = input.value, controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  document.querySelector('#fetch-subscription').disabled = true; document.querySelector('#fetch-subscription-server').disabled = true; note.textContent = '正在读取订阅...';
  try {
    const response = viaServer
      ? await fetch('/api/fetch-subscription', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({url:requestedUrl}), cache:'no-store', signal:controller.signal})
      : await fetch(url.href, {method:'GET', mode:'cors', credentials:'omit', cache:'no-store', redirect:'error', referrerPolicy:'no-referrer', signal:controller.signal});
    if (!response.ok || !response.body) throw new Error('订阅源返回失败。');
    const reader = response.body.getReader(), chunks = []; let size = 0;
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > 1500000) { controller.abort(); throw new Error('订阅内容过大，请使用较小的文件。'); }
      chunks.push(value);
    }
    const bytes = new Uint8Array(size); let offset = 0;
    chunks.forEach(chunk => { bytes.set(chunk, offset); offset += chunk.byteLength; });
    const content = new TextDecoder('utf-8', {fatal:true}).decode(bytes);
    if (!content.trim()) throw new Error('订阅内容为空。');
    if (input.value !== oldContent || document.querySelector('#subscription-url').value.trim() !== requestedUrl) throw new Error('节点内容或订阅地址已更改，读取结果未覆盖当前内容。');
    input.value = content; loadedSubscriptionContent = content; loadedSubscriptionUrl = requestedUrl; note.textContent = '订阅已读取，请重新加载节点后生成。';
  } catch (error) {
    note.textContent = error.name === 'AbortError' ? '读取超时，请下载订阅文件后导入。' : (viaServer ? '服务器读取失败，请检查订阅地址和来源，或下载文件后导入。' : error instanceof TypeError ? '读取失败，订阅源可能不允许跨域访问或使用了重定向；请下载文件后导入。' : error.message || '读取失败，请下载文件后导入。');
  } finally { clearTimeout(timer); document.querySelector('#fetch-subscription').disabled = false; document.querySelector('#fetch-subscription-server').disabled = false; }
}
document.querySelector('#fetch-subscription').addEventListener('click', event => fetchSubscription(event, false));
document.querySelector('#fetch-subscription-server').addEventListener('click', event => fetchSubscription(event, true));
document.querySelector('#file').addEventListener('change', async event => {
  const fileInput = event.currentTarget, file = fileInput.files[0];
  if (!file) return;
  if (file.size > 1900000) { status.textContent = '文件过大，请选择较小的文件。'; fileInput.value = ''; return; }
  const before = input.value;
  try {
    const text = await file.text();
    if (fileInput.files[0] !== file || input.value !== before) { status.textContent = '节点内容已变化，文件内容未覆盖当前输入。'; return; }
    input.value = text; input.dispatchEvent(new Event('input', {bubbles:true}));
    document.querySelector('#file-name').textContent = file.name;
    status.textContent = '';
  } catch { status.textContent = '文件读取失败，请重试。'; }
  finally { if (fileInput.files[0] === file) fileInput.value = ''; }
});
let previewRevision = 0;
let clientGroups = null;
const clientSelections = new Map();
function setCenter(preview) {
  const center = preview === 'subscriptions' ? 'subscriptions' : preview ? 'preview' : 'editor';
  document.body.classList.toggle('preview-mode', center === 'preview');
  document.body.classList.toggle('subscription-mode', center === 'subscriptions');
  document.querySelector('#client-preview').hidden = center !== 'preview';
  document.querySelector('#subscription-center').hidden = center !== 'subscriptions';
  for (const [id, name] of [['editor-center-tab','editor'], ['preview-center-tab','preview'], ['subscription-center-tab','subscriptions']]) {
    const tab = document.getElementById(id);
    if (name === center) tab.setAttribute('aria-current', 'page'); else tab.removeAttribute('aria-current');
  }
  window.scrollTo(0, 0);
}
document.querySelector('#editor-center-tab').addEventListener('click', () => setCenter(false));
document.querySelector('#preview-center-tab').addEventListener('click', () => setCenter(true));
document.querySelector('#client-search').addEventListener('input', renderClientPreview);
function renderClientPreview() {
  const grid = document.querySelector('#client-group-grid');
  const empty = document.querySelector('#client-preview-empty');
  const query = document.querySelector('#client-search').value.trim().toLocaleLowerCase();
  const groups = (clientGroups || []).filter(group => !group.hidden && group.name.toLocaleLowerCase().includes(query));
  empty.hidden = Boolean(groups.length);
  empty.textContent = clientGroups ? (query ? '没有匹配的策略组。' : '当前配置没有可显示的策略组。') : '尚未生成预览，请在编辑中心配置后点击“预览配置”。';
  grid.replaceChildren(...groups.map(group => {
    const item = document.createElement('details'); item.className = 'client-group';
    const header = document.createElement('summary'); header.className = 'client-group-header';
    const icon = document.createElement('span'); icon.className = 'client-group-icon'; icon.textContent = group.name.slice(0, 1);
    if (group.icon) {
      const img = document.createElement('img'); img.alt = ''; img.referrerPolicy = 'no-referrer'; img.loading = 'lazy';
      img.addEventListener('error', () => img.remove()); img.src = group.icon; icon.append(img);
    }
    const text = document.createElement('span'); text.className = 'client-group-text';
    const title = document.createElement('strong'); title.textContent = group.name;
    const choice = document.createElement('small');
    choice.textContent = group.type === 'select' ? (clientSelections.get(group.name) || group.members[0] || (group.dynamic ? '动态成员由客户端加载' : '无可用选项')) : '运行时自动选择';
    text.append(title, choice);
    const type = document.createElement('span'); type.className = 'client-group-type';
    type.textContent = ({select:'Selector', 'url-test':'URLTest', fallback:'Fallback', 'load-balance':'Load Balance'})[group.type] || group.type;
    const arrow = document.createElement('span'); arrow.className = 'client-group-arrow'; arrow.setAttribute('aria-hidden', 'true'); arrow.textContent = '›';
    header.append(icon, text, type, arrow); item.append(header);
    const list = document.createElement('div'); list.className = 'client-members';
    if (group.dynamic) { const note = document.createElement('p'); note.textContent = '动态成员由客户端加载，未包含在此预览中。'; list.append(note); }
    if (!group.members.length && !group.dynamic) { const none = document.createElement('p'); none.textContent = '无可显示的成员'; list.append(none); }
    group.members.forEach(member => {
      const row = document.createElement(group.type === 'select' ? 'button' : 'div'); row.className = 'client-member';
      if (row instanceof HTMLButtonElement) {
        row.type = 'button'; row.setAttribute('aria-pressed', String((clientSelections.get(group.name) || group.members[0]) === member));
        row.addEventListener('click', () => { clientSelections.set(group.name, member); choice.textContent = member; list.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button === row))); });
      }
      row.textContent = member; list.append(row);
    });
    item.append(list); return item;
  }));
}
function invalidatePreview() {
  previewRevision++; document.querySelector('#preview-result').hidden = true;
  clientGroups = null; clientSelections.clear(); renderClientPreview();
  pendingShortLink = null;
  if (document.querySelector('#auto-link').value) {
    document.querySelector('#auto-link').value = ''; document.querySelector('#copy-link').disabled = true; document.querySelector('#save-subscription').disabled = true;
    document.querySelector('#link-status').textContent = '配置已更改，请重新创建链接。';
  }
}
const ignoresInvalidation = event => event.target instanceof Element && Boolean(event.target.closest('[data-no-invalidate]'));
document.querySelector('main').addEventListener('input', event => { if (!ignoresInvalidation(event)) invalidatePreview(); });
document.querySelector('main').addEventListener('change', event => { if (!ignoresInvalidation(event)) invalidatePreview(); });
document.querySelector('main').addEventListener('click', event => {
  if (ignoresInvalidation(event)) return;
  const button = event.target.closest('button');
  if (button && !['preview', 'import-preview', 'generate', 'create-link', 'create-short-link', 'copy-link'].includes(button.id)) invalidatePreview();
});
function showPreview(data) {
  clientGroups = data.groups; clientSelections.clear(); renderClientPreview();
  renderDiagnostics(data.diagnostics || [], data.target || document.querySelector('#diagnostic-target')?.value || 'mihomo', '#preview-diagnostics');
  const section = document.querySelector('#preview-result');
  const protocolSummary = Object.entries(data.protocols).map(([name, count]) => `${name} ${count}`).join('，');
  document.querySelector('#preview-stats').textContent = `输出节点 ${data.node_count} 个，策略组 ${data.groups.length} 个，规则 ${data.rules.length} 条，远程规则集 ${data.provider_count} 个${protocolSummary ? '；协议：' + protocolSummary : ''}`;
  document.querySelector('#preview-group-count').textContent = `(${data.groups.length})`;
  document.querySelector('#preview-rule-count').textContent = `(${data.rules.length})`;
  const groups = document.querySelector('#preview-groups'), rules = document.querySelector('#preview-rules');
  groups.replaceChildren(...data.groups.map(group => { const li = document.createElement('li'); li.textContent = `${group.name} · ${group.type} · ${group.count} 项${group.hidden ? ' · 隐藏' : ''}`; return li; }));
  rules.replaceChildren(...data.rules.map(rule => { const li = document.createElement('li'); li.textContent = rule; return li; }));
  section.hidden = false;
}
function renderDiagnostics(diagnostics, target, selector = '#preview-diagnostics') {
  const host = document.querySelector(selector);
  if (!host) return;
  host.replaceChildren();
  host.hidden = !diagnostics.length;
  if (!diagnostics.length) return;
  const title = document.createElement('strong'); title.textContent = `兼容性诊断 · ${target === 'clash-meta-legacy' ? '旧版 Clash Meta' : target === 'generic' ? '通用结构' : 'Mihomo / FlClash'}`; host.append(title);
  for (const item of diagnostics) { const row=document.createElement('div'); row.className=`diagnostic-item diagnostic-${item.level}`; const label=document.createElement('strong'); label.textContent=item.level==='error'?'阻止': '提示'; const message=document.createElement('span'); message.textContent=`${item.message} 建议：${item.remedy}`; row.append(label,message); host.append(row); }
}
async function submitConfig(event, action) {
  const previewOnly = action === 'preview', shortOnly = action === 'short', linkOnly = action === 'link' || shortOnly;
  if (selected('mode') === 'nodes' && sourceContents().some(value => !value.trim())) { status.textContent = '请填写所有节点来源的内容。'; return; }
  const revision = previewRevision;
  document.querySelector('#preview-result').hidden = true;
  document.querySelector('#preview').disabled = true; document.querySelector('#generate').disabled = true; document.querySelector('#create-link').disabled = true; document.querySelector('#create-short-link').disabled = true;
  status.textContent = previewOnly ? '正在生成预览...' : linkOnly ? '正在检查配置...' : '正在生成配置...';
  try {
    const rules = [...document.querySelectorAll('.rule-row')].map(row => {
      const value = row.querySelector('.rule-value').value.trim();
      if (!value || /[,\r\n]/.test(value)) throw new Error('请填写每条规则的匹配内容，且不要使用逗号或换行。');
      const target = row.querySelector('.rule-target').value;
      if (!targets().includes(target)) throw new Error('自定义规则的去向已不可用，请重新选择。');
      const parts = [row.querySelector('.rule-type').value, value, target];
      if (row.querySelector('.rule-no-resolve').checked) parts.push('no-resolve');
      return parts.join(',');
    });
    const options = {port: Number(document.querySelector('#port').value), dns: document.querySelector('#dns').value, group_mode: document.querySelector('#group-mode').value, service_mode: document.querySelector('#service-mode').value, icon_set: document.querySelector('#icon-set').value, dns_preset: document.querySelector('#dns-preset').value, ipv6: document.querySelector('#ipv6').checked, 'allow-lan': document.querySelector('#allow-lan').checked, services: chosenServices(), regions: chosen('regions'), include_ads: document.querySelector('#include-ads').checked, include_geo: document.querySelector('#include-geo').checked, include_c_trader: document.querySelector('#include-ctrader').checked, include_mt5: document.querySelector('#include-mt5').checked, custom_rules: rules.join('\n'), custom_icons:getCustomIcons()};
    if (presetControl.value === 'custom') { options.service_order = chosenServices(); options.rule_order = chosen('services'); }
    for (const icon of options.custom_icons) {
      let parsed; try { parsed = new URL(icon.url); } catch { throw new Error('请填写有效的 HTTPS 图标链接。'); }
      if (!icon.group || parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.hash || !targets().includes(icon.group)) throw new Error('图标策略组或链接无效，请检查后重试。');
    }
    options.rule_providers = getProviders();
    for (const provider of options.rule_providers) {
      if (!targets().includes(provider.outbound)) throw new Error('远程规则集的去向已不可用，请重新选择。');
      if (!/^[A-Za-z0-9_-]{1,32}$/.test(provider.name)) throw new Error('规则集名称只能使用 1 至 32 位英文字母、数字、下划线或连字符。');
      let url; try { url = new URL(provider.url); } catch { throw new Error('请填写有效的规则集 HTTPS 地址。'); }
      if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw new Error('规则集地址须使用 HTTPS，且不能包含登录信息或片段。');
      if (!Number.isInteger(provider.interval) || provider.interval < 300 || provider.interval > 604800) throw new Error('规则集更新间隔须为 300 至 604800 秒。');
      if (provider.format === 'mrs' && provider.behavior === 'classical') throw new Error('MRS 格式不支持混合规则。');
    }
    if (new Set(options.rule_providers.map(item => item.name.toLowerCase())).size !== options.rule_providers.length) throw new Error('规则集名称不能重复。');
    if (selected('mode') === 'nodes') {
      const groups = [...document.querySelectorAll('.group-editor')];
      if (loadedNodes.length && sourceSnapshot() !== loadedContent) throw new Error('节点内容已变化，请重新加载节点并重新选择。');
      options.excluded_node_indices = excludedNodeIndices();
      options.node_sort = document.querySelector('#node-sort').value;
      options.node_renames = nodeRenames();
      const outputNames = loadedNodes.filter((node, index) => !options.excluded_node_indices.includes(index)).map((node) => {
        const index = loadedNodes.indexOf(node); return options.node_renames.find(item => item.index === index)?.name || node.name;
      });
      if (new Set(outputNames.map(name => name.toLocaleLowerCase())).size !== outputNames.length) throw new Error('节点名称不能重复，请调整重命名。');
      if (loadedNodes.length && options.excluded_node_indices.length === loadedNodes.length) throw new Error('请至少选择一个输出节点。');
      options.custom_node_groups = groups.map(group => ({name:group.querySelector('.group-name').value.trim(), mode:group.querySelector('.group-mode').value, node_ids:[...group.querySelectorAll('.node-list input:checked')].map(item => item.value)}));
      if (options.custom_node_groups.some(group => !group.name || !group.node_ids.length)) throw new Error('请为每个节点组填写名称并选择成员。');
      const excluded = new Set(options.excluded_node_indices);
      const available = new Set(loadedNodes.filter((node, index) => !excluded.has(index)).map(node => node.id));
      if (options.custom_node_groups.some(group => group.node_ids.some(id => !available.has(id)))) throw new Error('节点组包含已排除的节点，请调整节点选择或分组。');
      options.endpoint_overrides = getEndpoints();
      if (options.endpoint_overrides.some(item => !item.addresses.length || !item.node_ids.length || item.node_ids.some(id => !available.has(id)))) throw new Error('请为每条优选规则填写地址并选择未排除的节点。');
      const chains = getChains();
      for (const chain of chains) {
        const groupNames = new Set(options.custom_node_groups.map(group => group.name));
        const nodeId = id => id.startsWith('variant:') ? id.split(':')[1] : id;
        if (!chain.name || chain.node_ids.some((id, index) => !id || (id.startsWith('group:') ? index !== 0 || !groupNames.has(id.slice(6)) : !available.has(nodeId(id)))) || new Set(chain.node_ids).size !== chain.node_ids.length) throw new Error('请填写链路名称，并为每一跳选择不同的可用节点或入口组。');
        if (chain.node_ids.some(id => id.startsWith('variant:') && (chainChoicesSnapshot !== chainSnapshot() || !chainNodeChoices.some(node => `variant:${node.id}:${node.variant_id}` === id)))) throw new Error('链路节点或优选设置已变化，请刷新链路节点并重新选择。');
        if (chain.node_ids.some(id => !id.startsWith('group:') && loadedNodes.filter(node => node.id === nodeId(id)).length !== 1)) throw new Error('链路包含无法唯一识别的重复节点。');
        if (options.endpoint_overrides.some(item => item.mode === 'expand' && item.addresses.length > 1 && item.node_ids.some(id => chain.node_ids.includes(id)))) throw new Error('链路节点已展开为多个优选地址，请刷新链路节点并选择具体节点。');
      }
      if (chains.length && !presetControl.value) throw new Error('链式代理需要选择配置港规则预设。');
      options.proxy_chains = chains.map(chain => ({name:chain.name, hops:chain.node_ids.map(id => id.startsWith('group:') ? id.slice(6) : id.startsWith('variant:') ? chainNodeChoices.find(node => `variant:${node.id}:${node.variant_id}` === id).name : loadedNodes.find(node => node.id === id).name), hop_refs:chain.node_ids.map(id => { if (id.startsWith('group:')) return {group:id.slice(6)}; if (id.startsWith('variant:')) { const [, node_id, variant_id] = id.split(':'); return {node_id, variant_id}; } return {node_id:id}; }), health_check:chain.health}));
      if (groups.length && !presetControl.value) throw new Error('自定义节点组需要选择配置港规则预设。');
      const mappings = getServiceMappings();
      if (mappings.length && !presetControl.value) throw new Error('服务关联需要选择配置港规则预设。');
      if (mappings.some(item => !activeServices().includes(item.service) || !activeGroups().includes(item.group))) throw new Error('服务或节点组已不可用，请调整服务关联。');
      options.service_node_groups = Object.create(null);
      for (const item of mappings) { options.service_node_groups[item.service] ||= []; if (!options.service_node_groups[item.service].includes(item.group)) options.service_node_groups[item.service].push(item.group); }
    }
    let subscriptionUrl, subscriptionUrls, linkOptions;
    if (linkOnly) {
      if (selected('mode') !== 'nodes' || !document.querySelector('#link-consent').checked) throw new Error('请先确认了解自动更新链接的风险。');
      if (input.value !== loadedSubscriptionContent || document.querySelector('#subscription-url').value.trim() !== loadedSubscriptionUrl) throw new Error('请先使用当前订阅地址重新读取来源，再创建更新链接。');
      try { subscriptionUrl = new URL(document.querySelector('#subscription-url').value.trim()); } catch { throw new Error('请填写 HTTPS 订阅地址。'); }
      if (subscriptionUrl.protocol !== 'https:' || subscriptionUrl.username || subscriptionUrl.password || subscriptionUrl.hash || (subscriptionUrl.port && subscriptionUrl.port !== '443')) throw new Error('自动更新需要不含登录信息和片段的 HTTPS 443 订阅地址。');
      const extraUrls = [...document.querySelectorAll('.extra-source')].map(row => row.currentSubscriptionUrl());
      if (extraUrls.some(url => !url)) throw new Error('请使用服务器读取每个其他订阅地址，再加载节点；手动粘贴或文件来源无法自动刷新。');
      subscriptionUrls = [subscriptionUrl.href, ...extraUrls.map(url => new URL(url).href)];
      if (new Set(subscriptionUrls).size !== subscriptionUrls.length) throw new Error('自动更新的订阅地址不能重复。');
      linkOptions = {...options, excluded_node_ids: options.excluded_node_indices.map(index => loadedNodes[index].id), node_renames_by_id: options.node_renames.map(item => ({node_id:loadedNodes[item.index].id, name:item.name}))};
      delete linkOptions.excluded_node_indices; delete linkOptions.node_renames;
    }
    const requestPayload = {mode: selected('mode'), preset: document.querySelector('#advanced-preset').value || selected('preset'), sources: selected('mode') === 'nodes' ? sourceContents() : [], options:linkOnly ? linkOptions : options};
    const target = document.querySelector('#diagnostic-target')?.value || 'mihomo';
    let response;
    if (!previewOnly && !linkOnly) {
      const diagnosticResponse = await fetch('/api/preview', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...requestPayload, target})});
      if (!diagnosticResponse.ok) throw new Error('兼容性诊断失败，请检查配置后重试。');
      const diagnosticData = await diagnosticResponse.json();
      if (revision !== previewRevision || target !== document.querySelector('#diagnostic-target').value) throw new Error('配置或目标客户端已更改，请重新操作。');
      renderDiagnostics(diagnosticData.diagnostics || [], target);
      if ((diagnosticData.diagnostics || []).some(item => item.level === 'error')) throw new Error('兼容性诊断发现阻止项，请先处理诊断中的问题。');
      response = await fetch('/api/generate', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(requestPayload) });
    } else {
      response = await fetch('/api/preview', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...requestPayload, target}) });
    }
    if (!response.ok) {
      let errorCode; try { errorCode = (await response.json()).error; } catch { /* Keep the generic error. */ }
      if (errorCode === 'invalid_custom_rule') throw new Error('自定义规则无效：请检查域名、IP 网段类型及规则去向。');
      throw new Error('生成失败。请检查输入格式或节点数量后重试。');
    }
    if (previewOnly || linkOnly) {
      const data = await response.json();
      if (revision !== previewRevision) throw new Error('配置已更改，请重新操作。');
      if (previewOnly) { showPreview(data); setCenter(true); status.textContent = '预览已生成。'; return; }
      const payload = {version:subscriptionUrls.length > 1 ? 3 : 2, ...(subscriptionUrls.length > 1 ? {urls:subscriptionUrls} : {url:subscriptionUrl.href}), preset:document.querySelector('#advanced-preset').value || selected('preset'), options:linkOptions};
      const bytes = new TextEncoder().encode(JSON.stringify(payload));
      if (bytes.length > 4500) throw new Error('配置过长，无法创建更新链接。');
      const token = btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
      let path = '/sub/' + token;
      let revokeKey = null;
      if (shortOnly) {
        const shortResponse = await fetch('/api/short-link', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({token, managed:true})});
        if (!shortResponse.ok) throw new Error('短链接创建失败，请稍后重试或使用普通更新链接。');
        const shortResult = await shortResponse.json();
        if (revision !== previewRevision) throw new Error('配置已更改，请重新创建链接。');
        if (!/^[A-Za-z0-9_-]{22}$/.test(shortResult.id) || !/^[A-Za-z0-9_-]{43}$/.test(shortResult.revoke_key)) throw new Error('短链接创建失败。');
        path = '/s/' + shortResult.id;
        revokeKey = shortResult.revoke_key;
      }
      document.querySelector('#auto-link').value = new URL(path, location.origin).href;
      pendingShortLink = revokeKey ? {url:document.querySelector('#auto-link').value, revokeKey} : null;
      document.querySelector('#copy-link').disabled = false;
      document.querySelector('#save-subscription').disabled = false;
      document.querySelector('#link-status').textContent = shortOnly ? '短链接已创建。请保存到订阅中心以保留撤销凭据，再在客户端验证。' : '链接已创建；请在客户端更新以验证来源和网络。';
      status.textContent = '更新链接已创建。'; return;
    }
    if (revision !== previewRevision) throw new Error('配置已更改，请重新操作。');
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a'); link.href = url; link.download = 'clash-config.yaml'; link.click(); URL.revokeObjectURL(url);
    status.textContent = '配置已生成并下载。';
  } catch (error) { status.textContent = error.message || '生成失败，请稍后重试。'; if (linkOnly) document.querySelector('#link-status').textContent = status.textContent; }
  finally { document.querySelector('#preview').disabled = false; document.querySelector('#generate').disabled = false; document.querySelector('#create-link').disabled = false; document.querySelector('#create-short-link').disabled = false; }
}
document.querySelector('#preview').addEventListener('click', event => submitConfig(event, 'preview'));
document.querySelector('#generate').addEventListener('click', event => submitConfig(event, 'download'));
document.querySelector('#diagnostic-target')?.addEventListener('change', () => { if (clientGroups) invalidatePreview(); });
document.querySelector('#create-link').addEventListener('click', event => submitConfig(event, 'link'));
document.querySelector('#create-short-link').addEventListener('click', event => submitConfig(event, 'short'));
document.querySelector('#copy-link').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(document.querySelector('#auto-link').value); document.querySelector('#link-status').textContent = '链接已复制，请妥善保管。'; }
  catch { document.querySelector('#link-status').textContent = '复制失败，请手动选择链接。'; }
});
