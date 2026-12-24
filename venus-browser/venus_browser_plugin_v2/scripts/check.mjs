import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync } from 'node:fs';
import { resolve, join } from 'node:path';
const root = resolve(import.meta.dirname, '..');
function walk(path) {
  for (const entry of readdirSync(path, { withFileTypes: true })) {
    if (['node_modules', '.runtime', '.git', '__pycache__', '.venv', 'dist', '.agents', '.aws', '.codex'].includes(entry.name)) continue;
    const file = join(path, entry.name);
    if (entry.isDirectory()) walk(file);
    else if (/\.(m?js)$/.test(file)) execFileSync(process.execPath, ['--check', file]);
  }
}
walk(root);
const manifest = JSON.parse(readFileSync(join(root, 'manifest.json')));
if (manifest.manifest_version !== 3 || !manifest.permissions.includes('debugger')) throw new Error('Invalid manifest');
console.log('Extension syntax and manifest checks passed.');
