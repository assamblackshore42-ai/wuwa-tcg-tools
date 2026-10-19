import './style.css';

const element = (id) => document.getElementById(id);
const preview = element('preview');
const overlay = element('overlay');
const context = preview.getContext('2d', { willReadFrequently: true });
const drawing = overlay.getContext('2d');
const video = element('video');
let worker;
let requestId = 0;
const requests = new Map();
let ready = false;
let busy = false;
let loading = false;
let suite = false;
let stopping = false;
let stream;
let source;
let cameraFrame;
let automaticTimer;
let roi;
let drag;
let initialization;
let fixtures = [];
let measurements = [];

function errorMessage(error) {
  element('error').hidden = false;
  element('error').textContent = String(error.message || error);
}

function controls() {
  element('initialize').disabled = Boolean(worker);
  element('recognize').disabled = !ready || !source || busy || loading || suite;
  element('automatic').disabled = !ready || !source || loading || suite;
  element('benchmark').disabled = !ready || busy || loading || suite || !fixtures.length;
  element('stop-benchmark').disabled = !suite;
  element('download').disabled = !measurements.length;
  for (const id of [
    'image',
    'camera',
    'camera-device',
    'fixture',
    'max-edge',
    'repetitions',
    'clear-roi',
    'clear-measurements',
  ]) {
    element(id).disabled = busy || loading || suite;
  }
}

function rpc(type, payload = {}, transfer = []) {
  const id = ++requestId;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => {
        requests.delete(id);
        ready = false;
        element('automatic').checked = false;
        controls();
        reject(new Error('処理がタイムアウトしました。エンジンを再起動してください。'));
      },
      type === 'initialize' ? 300_000 : 120_000,
    );
    requests.set(id, { resolve, reject, timer });
    worker.postMessage({ id, type, ...payload }, transfer);
  });
}

async function initialize() {
  element('error').hidden = true;
  worker = new Worker('/recognition-worker.js');
  worker.onmessage = ({ data }) => {
    if (data.type === 'progress') {
      element('status').textContent = data.message;
      return;
    }
    const request = requests.get(data.id);
    if (!request) return;
    clearTimeout(request.timer);
    requests.delete(data.id);
    if (data.error) request.reject(new Error(data.error));
    else request.resolve(data.result);
  };
  worker.onerror = (event) => {
    ready = false;
    element('automatic').checked = false;
    for (const request of requests.values()) {
      clearTimeout(request.timer);
      request.reject(new Error(event.message || 'Workerの起動に失敗しました'));
    }
    requests.clear();
    controls();
  };
  controls();
  try {
    initialization = await rpc('initialize');
    ready = true;
    element('status').textContent = '認識エンジンの準備完了';
    element('initialization').textContent =
      `${initialization.cards}種類 / ${initialization.variants}画像 · 起動 ${(initialization.startup_ms / 1000).toFixed(1)}秒（ランタイム ${(initialization.package_ms / 1000).toFixed(1)}秒 / 画像 ${(initialization.inputs_ms / 1000).toFixed(1)}秒 / 索引 ${(initialization.index_ms / 1000).toFixed(1)}秒） · Python ${initialization.python} / OpenCV ${initialization.opencv}`;
    element('heap').textContent = `${(initialization.wasm_heap_bytes / 1024 ** 2).toFixed(1)} MiB`;
  } catch (error) {
    errorMessage(error);
    element('status').textContent =
      '準備に失敗しました。ランタイムの準備状況を確認して再起動してください。';
  }
  controls();
}

function paint() {
  if (!source) return;
  const width = source === video ? video.videoWidth : source.width;
  const height = source === video ? video.videoHeight : source.height;
  if (!width || !height) return;
  const scale = Math.min(1, Number(element('max-edge').value) / Math.max(width, height));
  const targetWidth = Math.round(width * scale);
  const targetHeight = Math.round(height * scale);
  if (preview.width !== targetWidth || preview.height !== targetHeight) {
    preview.width = overlay.width = targetWidth;
    preview.height = overlay.height = targetHeight;
    preview.parentElement.style.aspectRatio = `${targetWidth} / ${targetHeight}`;
    roi = undefined;
  }
  context.drawImage(source, 0, 0, preview.width, preview.height);
  element('placeholder').hidden = true;
}

function stopCamera() {
  cancelAnimationFrame(cameraFrame);
  stream?.getTracks().forEach((track) => track.stop());
  stream = undefined;
  video.srcObject = null;
  if (source === video) source = undefined;
  element('stop-camera').disabled = true;
  element('automatic').checked = false;
  clearTimeout(automaticTimer);
  controls();
}

async function openImage(url) {
  loading = true;
  controls();
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    stopCamera();
    source = image;
    roi = undefined;
    drawing.clearRect(0, 0, overlay.width, overlay.height);
    paint();
  } finally {
    loading = false;
    controls();
  }
}

function showPolygon(result, crop) {
  drawing.clearRect(0, 0, overlay.width, overlay.height);
  if (roi) {
    drawing.strokeStyle = '#f5c578';
    drawing.lineWidth = 3;
    drawing.strokeRect(roi.x, roi.y, roi.width, roi.height);
  }
  for (const candidate of result.candidates) {
    drawing.beginPath();
    candidate.polygon.forEach(([x, y], index) => {
      if (index === 0) drawing.moveTo(x + crop.x, y + crop.y);
      else drawing.lineTo(x + crop.x, y + crop.y);
    });
    drawing.closePath();
    drawing.strokeStyle = result.confident ? '#65ded9' : '#f5c578';
    drawing.lineWidth = 3;
    drawing.stroke();
  }
}

function appendSample(result) {
  measurements.push(result);
  if (measurements.length > 500) {
    measurements.shift();
    element('samples').firstElementChild?.remove();
  }
  const times = measurements.map((sample) => sample.recognition_ms).sort((a, b) => a - b);
  const quantile = (fraction) => times[Math.max(0, Math.ceil(times.length * fraction) - 1)];
  element('percentiles').textContent =
    `${quantile(0.5).toFixed(0)} / ${quantile(0.95).toFixed(0)} ms (${times.length}回)`;
  const found = result.candidates[0]?.code ?? null;
  const row = document.createElement('tr');
  for (const text of [
    result.case,
    result.expected === undefined ? '—' : (result.expected ?? 'なし'),
    found ?? 'なし',
    result.correct === undefined ? '—' : result.correct ? '一致' : '不一致',
    `${result.recognition_ms.toFixed(1)} ms`,
    `${result.total_ms.toFixed(1)} ms`,
  ]) {
    const cell = document.createElement('td');
    cell.textContent = text;
    row.append(cell);
  }
  element('samples').append(row);
  controls();
}

async function recognize({ record = true, testCase, repeat } = {}) {
  if (!ready || !source || busy || loading)
    throw new Error('入力と認識エンジンを準備してください。');
  busy = true;
  controls();
  const started = performance.now();
  try {
    paint();
    const crop = roi || { x: 0, y: 0, width: preview.width, height: preview.height };
    const pixels = context.getImageData(crop.x, crop.y, crop.width, crop.height);
    const result = await rpc(
      'recognize',
      { pixels: pixels.data.buffer, width: pixels.width, height: pixels.height },
      [pixels.data.buffer],
    );
    result.total_ms = performance.now() - started;
    result.case = testCase?.name || (stream ? 'camera' : 'image');
    result.roi = roi ? { ...roi } : null;
    result.repeat = repeat;
    if (testCase) {
      result.expected = testCase.expected;
      result.correct = (result.candidates[0]?.code ?? null) === testCase.expected;
    }
    const primary = result.candidates[0];
    element('verdict').textContent = primary
      ? `${primary.code} ${primary.name}${result.confident ? '' : '（未確定候補）'}`
      : '認識できるカードなし';
    element('card-image').hidden = !primary;
    if (primary)
      element('card-image').src = `/local-cards/${encodeURIComponent(primary.file_name)}`;
    element('recognition-ms').textContent = `${result.recognition_ms.toFixed(1)} ms`;
    element('total-ms').textContent = `${result.total_ms.toFixed(1)} ms`;
    element('heap').textContent = `${(result.wasm_heap_bytes / 1024 ** 2).toFixed(1)} MiB`;
    element('result').textContent = JSON.stringify(result, null, 2);
    showPolygon(result, crop);
    if (record) appendSample(result);
    return result;
  } finally {
    busy = false;
    controls();
  }
}

async function automatic() {
  clearTimeout(automaticTimer);
  if (!element('automatic').checked || !ready || !source || suite) return;
  if (!busy && !loading) {
    try {
      await recognize();
    } catch (error) {
      errorMessage(error);
      element('automatic').checked = false;
      return;
    }
  }
  automaticTimer = setTimeout(automatic, Number(element('interval').value));
}

function clearMeasurements() {
  measurements = [];
  element('samples').replaceChildren();
  element('percentiles').textContent = '—';
  controls();
}

element('initialize').onclick = initialize;
element('reset').onclick = () => location.reload();
element('recognize').onclick = () => recognize().catch(errorMessage);
element('automatic').onchange = automatic;
element('stop-camera').onclick = stopCamera;
element('clear-measurements').onclick = clearMeasurements;
element('clear-roi').onclick = () => {
  roi = undefined;
  drawing.clearRect(0, 0, overlay.width, overlay.height);
};
element('image').onchange = async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const url = URL.createObjectURL(file);
  try {
    await openImage(url);
  } catch (error) {
    errorMessage(error);
  } finally {
    URL.revokeObjectURL(url);
    event.target.value = '';
  }
};
element('camera').onclick = async () => {
  stopCamera();
  try {
    const deviceId = element('camera-device').value;
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        width: { ideal: 1920 },
        height: { ideal: 1080 },
        ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      },
    });
    video.srcObject = stream;
    await video.play();
    source = video;
    element('stop-camera').disabled = false;
    const devices = await navigator.mediaDevices.enumerateDevices();
    element('camera-device').replaceChildren();
    for (const device of devices.filter((device) => device.kind === 'videoinput')) {
      element('camera-device').add(new Option(device.label || 'カメラ', device.deviceId));
    }
    element('camera-device').value = stream.getVideoTracks()[0].getSettings().deviceId || '';
    const tick = () => {
      paint();
      cameraFrame = requestAnimationFrame(tick);
    };
    tick();
    controls();
  } catch (error) {
    stopCamera();
    errorMessage(error);
  }
};
element('fixture').onchange = async () => {
  if (!element('fixture').value) return;
  try {
    await openImage(`/fixtures/${element('fixture').value}`);
  } catch (error) {
    errorMessage(error);
  }
};
element('max-edge').onchange = () => {
  paint();
  drawing.clearRect(0, 0, overlay.width, overlay.height);
};
element('benchmark').onclick = async () => {
  element('automatic').checked = false;
  stopCamera();
  clearMeasurements();
  suite = true;
  stopping = false;
  controls();
  const repetitions = Number(element('repetitions').value);
  try {
    for (const testCase of fixtures) {
      if (stopping) break;
      element('benchmark-status').textContent = `${testCase.name}: ウォームアップ中`;
      await openImage(`/fixtures/${testCase.name}`);
      await recognize({ record: false });
      for (let repeat = 0; repeat < repetitions && !stopping; repeat++) {
        element('benchmark-status').textContent =
          `${testCase.name}: ${repeat + 1} / ${repetitions}`;
        await recognize({ testCase, repeat });
      }
    }
    const correct = measurements.filter((sample) => sample.correct).length;
    element('benchmark-status').textContent =
      `${stopping ? '停止' : '完了'}: ${correct} / ${measurements.length} 一致（合成画像）`;
  } catch (error) {
    errorMessage(error);
    element('benchmark-status').textContent = '比較テストに失敗しました';
  } finally {
    suite = false;
    controls();
  }
};
element('stop-benchmark').onclick = () => {
  stopping = true;
  element('benchmark-status').textContent = '処理中の認識が終了したら停止します';
};
element('download').onclick = () => {
  const report = {
    runtime: 'browser-pyodide',
    recorded_at: new Date().toISOString(),
    user_agent: navigator.userAgent,
    hardware_concurrency: navigator.hardwareConcurrency,
    initialization,
    samples: measurements,
  };
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = 'assistant-browser-benchmark.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

function position(event) {
  const bounds = overlay.getBoundingClientRect();
  return {
    x: Math.round(
      Math.max(
        0,
        Math.min(preview.width, ((event.clientX - bounds.left) * preview.width) / bounds.width),
      ),
    ),
    y: Math.round(
      Math.max(
        0,
        Math.min(preview.height, ((event.clientY - bounds.top) * preview.height) / bounds.height),
      ),
    ),
  };
}
overlay.onpointerdown = (event) => {
  if (!source || busy || suite) return;
  drag = position(event);
  overlay.setPointerCapture(event.pointerId);
};
overlay.onpointermove = (event) => {
  if (!drag) return;
  const end = position(event);
  roi = {
    x: Math.min(drag.x, end.x),
    y: Math.min(drag.y, end.y),
    width: Math.abs(end.x - drag.x),
    height: Math.abs(end.y - drag.y),
  };
  showPolygon({ candidates: [] }, roi);
};
overlay.onpointerup = () => {
  drag = undefined;
  if (roi && (roi.width < 20 || roi.height < 20)) roi = undefined;
  showPolygon({ candidates: [] }, roi);
};
overlay.onpointercancel = () => {
  drag = undefined;
};
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    element('automatic').checked = false;
    clearTimeout(automaticTimer);
  }
});
window.addEventListener('pagehide', () => {
  stopCamera();
  worker?.terminate();
});

fetch('/fixtures/manifest.json')
  .then(async (response) => {
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return;
    fixtures = await response.json();
    for (const fixture of fixtures)
      element('fixture').add(
        new Option(`${fixture.kind}: ${fixture.expected ?? 'カードなし'}`, fixture.name),
      );
    element('benchmark-status').textContent = `${fixtures.length}入力で比較できます。`;
    controls();
  })
  .catch(errorMessage);
controls();
