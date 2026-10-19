import { defineConfig } from 'vite';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const cardsDirectory = resolve(root, 'assets/cards');
const pythonDirectory = resolve(root, 'src/wuwatcg_assistant');

export default defineConfig(({ command }) => {
  if (command === 'build') {
    throw new Error('ローカル検証専用です。カード画像を含む公開ビルドは作成しません。');
  }
  return {
    plugins: [
      {
        name: 'local-assistant-inputs',
        configureServer(server) {
          server.middlewares.use(async (request, response, next) => {
            const url = new URL(request.url, 'http://localhost');
            if (!url.pathname.startsWith('/local-')) return next();
            try {
              let content;
              let contentType = 'text/plain; charset=utf-8';
              if (url.pathname === '/local-cards/metadata.json') {
                const metadata = JSON.parse(
                  await readFile(resolve(cardsDirectory, 'metadata.json'), 'utf8'),
                );
                content = JSON.stringify({
                  cards: metadata.cards.map(({ id, code, name, card_type, file_name }) => ({
                    id,
                    code,
                    name,
                    card_type,
                    file_name,
                  })),
                });
                contentType = 'application/json';
              } else if (url.pathname.startsWith('/local-cards/')) {
                const name = decodeURIComponent(url.pathname.slice('/local-cards/'.length));
                const metadata = JSON.parse(
                  await readFile(resolve(cardsDirectory, 'metadata.json'), 'utf8'),
                );
                if (
                  name.includes('/') ||
                  name.includes('\\') ||
                  !metadata.cards.some((card) => card.file_name === name)
                ) {
                  response.writeHead(404).end();
                  return;
                }
                content = await readFile(resolve(cardsDirectory, name));
                contentType = 'image/webp';
              } else if (
                [
                  '/local-python/__init__.py',
                  '/local-python/catalog.py',
                  '/local-python/recognition.py',
                ].includes(url.pathname)
              ) {
                content = await readFile(resolve(pythonDirectory, url.pathname.split('/').at(-1)));
              } else {
                response.writeHead(404).end();
                return;
              }
              response.writeHead(200, {
                'Content-Type': contentType,
                'Cache-Control': 'no-store',
              });
              response.end(content);
            } catch (error) {
              response.writeHead(500, { 'Content-Type': 'text/plain; charset=utf-8' });
              response.end(`ローカルデータを読み込めません: ${error.message}`);
            }
          });
        },
      },
    ],
  };
});
