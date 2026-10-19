import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';

test('runs the unchanged SIFT engine locally, benchmarks fixtures, and captures a camera', async ({
  page,
}) => {
  const externalRequests = [];
  page.on('request', (request) => {
    if (!new URL(request.url()).hostname.match(/^(127\.0\.0\.1|localhost)$/)) {
      externalRequests.push(request.url());
    }
  });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'ブラウザ認識ラボ' })).toBeVisible();
  await page.getByRole('button', { name: '認識エンジンを準備' }).click();
  await expect(page.locator('#status')).toHaveText('認識エンジンの準備完了', { timeout: 300_000 });
  await expect(page.locator('#initialization')).toContainText('198画像');
  await page.locator('#repetitions').selectOption('1');
  await page.getByRole('button', { name: '比較テストを実行' }).click();
  await expect(page.locator('#benchmark-status')).toHaveText('完了: 5 / 5 一致（合成画像）', {
    timeout: 300_000,
  });
  await expect(page.locator('#samples tr')).toHaveCount(5);
  const downloadEvent = page.waitForEvent('download');
  await page.getByRole('button', { name: '測定JSONを保存' }).click();
  const download = await downloadEvent;
  const report = JSON.parse(await readFile(await download.path(), 'utf8'));
  expect(report.initialization.variants).toBe(198);
  expect(report.samples.every((sample) => sample.correct)).toBe(true);
  expect(report.samples.every((sample) => sample.total_ms >= sample.recognition_ms)).toBe(true);
  await download.saveAs('test-results/assistant-browser-benchmark.json');
  await page.screenshot({ path: 'test-results/recognition-lab.png', fullPage: true });
  await page.locator('#fixture').selectOption('card-1.png');
  await expect(page.getByRole('button', { name: '1回認識する' })).toBeEnabled();
  await page.locator('#overlay').scrollIntoViewIfNeeded();
  const box = await page.locator('#overlay').boundingBox();
  await page.mouse.move(box.x + box.width * 0.18, box.y + box.height * 0.05);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.8, box.y + box.height * 0.96);
  await page.mouse.up();
  await page.getByRole('button', { name: '1回認識する' }).click();
  await expect(page.locator('#verdict')).toContainText('BP01-050', { timeout: 120_000 });
  expect(JSON.parse(await page.locator('#result').textContent()).roi).not.toBeNull();
  await page.getByRole('button', { name: 'カメラを開始' }).click();
  await expect(page.getByRole('button', { name: 'カメラを停止' })).toBeEnabled();
  await page.getByRole('button', { name: '1回認識する' }).click();
  await expect(page.getByRole('button', { name: '1回認識する' })).toBeEnabled({ timeout: 120_000 });
  await page.getByRole('button', { name: 'カメラを停止' }).click();
  await expect(page.getByRole('button', { name: '1回認識する' })).toBeDisabled();
  await expect(page.locator('#error')).toBeHidden();
  expect(externalRequests).toEqual([]);
});

test('reports initialization failure and keeps local files confined', async ({ page, request }) => {
  await page.route('**/runtime/**', (route) => route.abort());
  await page.goto('/');
  await page.getByRole('button', { name: '認識エンジンを準備' }).click();
  await expect(page.locator('#error')).toBeVisible();
  await expect(page.getByRole('button', { name: '1回認識する' })).toBeDisabled();
  const response = await request.get('/local-python/ui.py');
  expect(response.status()).toBe(404);
  const metadata = await (await request.get('/local-cards/metadata.json')).json();
  expect(metadata.cards[0]).not.toHaveProperty('image_url');
  expect((await request.get('/local-cards/not-a-card.webp')).status()).toBe(404);
});
