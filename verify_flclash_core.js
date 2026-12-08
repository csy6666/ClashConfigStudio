/* Optional Windows validation against a separately started FlClash core. */
'use strict';

const net = require('node:net');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const {spawn} = require('node:child_process');

async function main() {
  const [corePath, ...configPaths] = process.argv.slice(2);
  if (process.platform !== 'win32' || !corePath || !configPaths.length) {
    throw new Error('Usage on Windows: node verify_flclash_core.js <FlClashCore.exe> <config.yaml> [config.yaml ...]');
  }
  const binary = fs.realpathSync(corePath);
  const configs = configPaths.map(file => fs.realpathSync(file));
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'clashstudio-flclash-'));
  const pipe = `\\\\.\\pipe\\clashstudio-check-${crypto.randomUUID()}`;
  const server = net.createServer();
  let child, socket;
  try {
    await new Promise((resolve, reject) => { server.once('error', reject); server.listen(pipe, resolve); });
    const connected = new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('FlClash core IPC connection timed out')), 15000);
      server.once('connection', connection => { clearTimeout(timer); resolve(connection); });
      server.once('error', error => { clearTimeout(timer); reject(error); });
    });
    child = spawn(binary, [pipe], {cwd:home, windowsHide:true, stdio:'ignore'});
    child.once('error', () => server.close());
    socket = await connected;
    socket.on('error', () => {});
    let buffer = Buffer.alloc(0), sequence = 0;
    const pending = new Map();
    socket.on('data', chunk => {
      buffer = Buffer.concat([buffer, chunk]);
      while (buffer.length >= 4) {
        const length = buffer.readUInt32LE(0);
        if (length > 8 * 1024 * 1024) { socket.destroy(new Error('IPC response too large')); return; }
        if (buffer.length < 4 + length) return;
        let response;
        try { response = JSON.parse(buffer.subarray(4, 4 + length).toString('utf8')); }
        catch { socket.destroy(new Error('Invalid IPC response')); return; }
        buffer = buffer.subarray(4 + length);
        const resolve = pending.get(response.id);
        if (resolve) { pending.delete(response.id); resolve(response); }
      }
    });
    const call = async (method, args) => {
      const id = String(++sequence);
      const data = Buffer.from(JSON.stringify({id, method, arguments:args}));
      const header = Buffer.alloc(4); header.writeUInt32LE(data.length);
      const response = await new Promise((resolve, reject) => {
        const timer = setTimeout(() => { pending.delete(id); reject(new Error(`${method} timed out`)); }, 15000);
        pending.set(id, value => { clearTimeout(timer); resolve(value); });
        socket.write(Buffer.concat([header, data]), error => { if (error) { clearTimeout(timer); pending.delete(id); reject(error); } });
      });
      if (response.error) throw new Error(`${method}: ${response.error.message}`);
      return response.result;
    };
    await call('core.init', {'home-dir':home, version:1});
    for (const config of configs) {
      const result = await call('config.validate', {path:config});
      if (result !== null) throw new Error(`${path.basename(config)}: ${result}`);
      process.stdout.write(`PASS ${path.basename(config)}\n`);
    }
  } finally {
    if (socket) socket.destroy();
    server.close();
    if (child && child.exitCode === null) {
      child.kill();
      await Promise.race([new Promise(resolve => child.once('exit', resolve)), new Promise(resolve => setTimeout(resolve, 3000))]);
    }
    fs.rmSync(home, {recursive:true, force:true});
  }
}

main().catch(error => { process.stderr.write(`${error.message}\n`); process.exitCode = 1; });
