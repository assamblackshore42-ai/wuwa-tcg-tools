import { createHash } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

const version = '0.27.7';
const base = `https://cdn.jsdelivr.net/pyodide/v${version}/full/`;
const directory = fileURLToPath(
    new URL(`../apps/assistant-web/public/runtime/${version}/`, import.meta.url),
);
await mkdir(directory, { recursive: true });

async function obtain(name, expectedHash) {
    const path = resolve(directory, name);
    const valid = (bytes) =>
        !expectedHash || createHash('sha256').update(bytes).digest('hex') === expectedHash;
    try {
        const cached = await readFile(path);
        if (valid(cached)) return cached;
    } catch {
        /* Download missing files below. */
    }
    console.log(`Downloading ${name}`);
    const response = await fetch(new URL(name, base), { signal: AbortSignal.timeout(120_000) });
    if (!response.ok) throw new Error(`${name}: HTTP ${response.status}`);
    const bytes = Buffer.from(await response.arrayBuffer());
    if (!valid(bytes)) throw new Error(`SHA-256 mismatch: ${name}`);
    await writeFile(path, bytes);
    return bytes;
}

const lock = JSON.parse(await obtain('pyodide-lock.json'));
if (lock.info.version !== version) throw new Error('Unexpected Pyodide version');
for (const name of ['pyodide.js', 'pyodide.asm.js', 'pyodide.asm.wasm', 'python_stdlib.zip']) {
    await obtain(name);
}
const loaded = new Set();
async function packageFiles(name) {
    if (loaded.has(name)) return;
    loaded.add(name);
    const entry = lock.packages[name];
    if (!entry) throw new Error(`Package missing: ${name}`);
    for (const dependency of entry.depends) await packageFiles(dependency);
    await obtain(entry.file_name, entry.sha256);
}
await packageFiles('numpy');
await packageFiles('opencv-python');
await writeFile(resolve(directory, 'version.json'), JSON.stringify({ pyodide: version }));
console.log(`Pyodide ${version} ready. Runtime requests remain on localhost.`);
