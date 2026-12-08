/* Password backups are handled entirely in the browser. */
const backupEncoder = new TextEncoder();
const backupAAD = backupEncoder.encode('clash-config-studio/profile/v1/pbkdf2-sha256-600000/aes-256-gcm');
const backupIterations = 600000;
const backupLimit = 8 * 1024 * 1024;

function backupBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(binary);
}
function backupBytes(value, expectedSize = null) {
  if (typeof value !== 'string' || value.length > backupLimit || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)) throw new Error('备份格式无效。');
  const binary = atob(value);
  if (expectedSize !== null && binary.length !== expectedSize) throw new Error('备份格式无效。');
  return Uint8Array.from(binary, char => char.charCodeAt(0));
}
async function backupKey(password, salt, usage) {
  if (!globalThis.crypto?.subtle) throw new Error('浏览器不支持安全备份，请使用 HTTPS 或本机地址。');
  if (password.length < 12 || password.length > 256) throw new Error('备份密码须为 12 至 256 个字符。');
  const material = await crypto.subtle.importKey('raw', backupEncoder.encode(password), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({name:'PBKDF2', hash:'SHA-256', salt, iterations:backupIterations}, material, {name:'AES-GCM', length:256}, false, [usage]);
}
function validateBackupProfile(profile) {
  const draft = profile?.draft;
  if (!profile || typeof profile.name !== 'string' || !profile.name.trim() || profile.name !== profile.name.trim() || profile.name.length > 64 || /[\x00-\x1f\x7f]/.test(profile.name) || !draft || draft.version !== 1 || !['template','nodes'].includes(draft.mode) || !['standard','global'].includes(draft.preset) || typeof draft.content !== 'string' || !draft.fields || typeof draft.fields !== 'object' || !['services','regions','nodes','groups','rules'].every(key => Array.isArray(draft[key]))) throw new Error('备份中的配置格式无效。');
  for (const key of ['providers','endpoints','chains','service_mappings','service_list_order','excluded_nodes','node_renames','additional_sources','additional_source_urls','custom_icons']) if (draft[key] !== undefined && !Array.isArray(draft[key])) throw new Error('备份中的配置格式无效。');
  if (draft.additional_sources && (draft.additional_sources.length > 7 || draft.additional_sources.some(item => typeof item !== 'string'))) throw new Error('备份中的配置格式无效。');
  if (draft.additional_source_urls && (draft.additional_source_urls.length > 7 || draft.additional_source_urls.some(item => typeof item !== 'string'))) throw new Error('备份中的配置格式无效。');
  if (draft.nodes.length > 1000 || draft.groups.length > 32 || draft.rules.length > 100) throw new Error('备份中的配置超出限制。');
  return profile;
}
document.querySelector('#export-profile').addEventListener('click', async event => {
  const button = event.currentTarget, note = document.querySelector('#backup-status'), passwordField = document.querySelector('#backup-password');
  button.disabled = true;
  try {
    const name = document.querySelector('#profile-select').value;
    const profile = readProfiles().find(item => item.name === name);
    if (!name || !profile) throw new Error('请先选择已保存的本机配置。');
    validateBackupProfile(profile);
    const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
    const key = await backupKey(passwordField.value, salt, 'encrypt');
    const plaintext = backupEncoder.encode(JSON.stringify(profile));
    if (plaintext.length > 5 * 1024 * 1024) throw new Error('配置过大，无法导出。');
    const encrypted = await crypto.subtle.encrypt({name:'AES-GCM', iv, additionalData:backupAAD, tagLength:128}, key, plaintext);
    const envelope = {format:'clash-config-studio-encrypted-profile', version:1, kdf:'PBKDF2-SHA256', iterations:backupIterations, cipher:'AES-256-GCM', salt:backupBase64(salt), iv:backupBase64(iv), ciphertext:backupBase64(new Uint8Array(encrypted))};
    const url = URL.createObjectURL(new Blob([JSON.stringify(envelope)], {type:'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = 'clash-config-encrypted.json'; link.click(); URL.revokeObjectURL(url);
    note.textContent = '加密备份已下载。';
  } catch (error) { note.textContent = error.message || '导出失败。'; }
  finally { passwordField.value = ''; button.disabled = false; }
});
document.querySelector('#import-profile').addEventListener('change', async event => {
  const fileInput = event.currentTarget, note = document.querySelector('#backup-status'), passwordField = document.querySelector('#backup-password');
  const file = fileInput.files[0];
  if (!file) return;
  fileInput.disabled = true;
  try {
    if (file.size > backupLimit) throw new Error('备份文件过大。');
    const envelope = JSON.parse(await file.text());
    if (!envelope || envelope.format !== 'clash-config-studio-encrypted-profile' || envelope.version !== 1 || envelope.kdf !== 'PBKDF2-SHA256' || envelope.iterations !== backupIterations || envelope.cipher !== 'AES-256-GCM') throw new Error('不支持此备份格式。');
    const salt = backupBytes(envelope.salt, 16), iv = backupBytes(envelope.iv, 12), encrypted = backupBytes(envelope.ciphertext);
    if (encrypted.length < 16 || encrypted.length > 5 * 1024 * 1024 + 16) throw new Error('备份格式无效。');
    const key = await backupKey(passwordField.value, salt, 'decrypt');
    let decrypted;
    try { decrypted = await crypto.subtle.decrypt({name:'AES-GCM', iv, additionalData:backupAAD, tagLength:128}, key, encrypted); }
    catch { throw new Error('密码错误或备份已损坏。'); }
    const profile = validateBackupProfile(JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(decrypted)));
    const profiles = readProfiles();
    if (profiles.some(item => item.name === profile.name)) throw new Error('已存在同名配置，请先重命名或删除本机配置。');
    if (profiles.length >= 50) throw new Error('最多保存 50 个本机配置。');
    profiles.push(profile);
    localStorage.setItem(profilesKey, JSON.stringify(profiles));
    refreshProfiles(profile.name); document.querySelector('#profile-name').value = profile.name;
    note.textContent = '备份已导入本机配置。';
  } catch (error) { note.textContent = error.name === 'QuotaExceededError' ? '浏览器存储空间不足，原有配置未更改。' : (error.message || '导入失败。'); }
  finally { passwordField.value = ''; fileInput.value = ''; fileInput.disabled = false; }
});
