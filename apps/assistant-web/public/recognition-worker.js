/* The Python engine and its image inputs are served from localhost only. */
let runtime;
let ready = false;

async function checkedFetch(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response;
}

function progress(message) {
  self.postMessage({ type: 'progress', message });
}

async function initialize() {
  const started = performance.now();
  progress('Python / OpenCVを起動しています…');
  importScripts('/runtime/0.27.7/pyodide.js');
  runtime = await loadPyodide({ indexURL: '/runtime/0.27.7/' });
  await runtime.loadPackage(['numpy', 'opencv-python']);
  const packageMs = performance.now() - started;
  runtime.FS.mkdirTree('/app/wuwatcg_assistant');
  runtime.FS.mkdirTree('/cards');
  for (const name of ['__init__.py', 'catalog.py', 'recognition.py']) {
    const source = await (await checkedFetch(`/local-python/${name}`)).text();
    runtime.FS.writeFile(`/app/wuwatcg_assistant/${name}`, source);
  }
  const metadata = await (await checkedFetch('/local-cards/metadata.json')).json();
  runtime.FS.writeFile('/cards/metadata.json', JSON.stringify(metadata));
  let bytes = 0;
  for (const [index, card] of metadata.cards.entries()) {
    progress(`参照画像を読み込み中 ${index + 1} / ${metadata.cards.length}`);
    const image = new Uint8Array(
      await (
        await checkedFetch(`/local-cards/${encodeURIComponent(card.file_name)}`)
      ).arrayBuffer(),
    );
    bytes += image.byteLength;
    runtime.FS.writeFile(`/cards/${card.file_name}`, image);
  }
  const inputsMs = performance.now() - started - packageMs;
  progress('SIFT参照索引を作成しています…');
  const bridge = await (await checkedFetch('/python/bridge.py')).text();
  runtime.runPython('import sys\nsys.path.insert(0, "/app")');
  runtime.runPython(bridge);
  const initializeEngine = runtime.globals.get('initialize');
  let info;
  try {
    info = JSON.parse(initializeEngine('/cards'));
  } finally {
    initializeEngine.destroy();
  }
  ready = true;
  return {
    ...info,
    package_ms: packageMs,
    inputs_ms: inputsMs,
    input_bytes: bytes,
    startup_ms: performance.now() - started,
    wasm_heap_bytes: runtime._module.HEAP8.buffer.byteLength,
  };
}

self.onmessage = async ({ data }) => {
  try {
    let result;
    if (data.type === 'initialize') {
      if (runtime) throw new Error('初期化済みです。再起動してください。');
      result = await initialize();
    } else if (data.type === 'recognize') {
      if (!ready) throw new Error('認識エンジンの準備が完了していません。');
      const started = performance.now();
      const pixels = runtime.toPy(new Uint8Array(data.pixels));
      const recognize = runtime.globals.get('recognize_rgba');
      try {
        result = JSON.parse(recognize(pixels, data.width, data.height));
      } finally {
        pixels.destroy();
        recognize.destroy();
      }
      result.worker_ms = performance.now() - started;
      result.wasm_heap_bytes = runtime._module.HEAP8.buffer.byteLength;
    } else {
      throw new Error(`Unknown operation: ${data.type}`);
    }
    self.postMessage({ id: data.id, result });
  } catch (error) {
    self.postMessage({ id: data.id, error: String(error.stack || error) });
  }
};
