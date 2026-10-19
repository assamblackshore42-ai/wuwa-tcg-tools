# Assistant Web 認識ラボ

デスクトップ版と同じPython製SIFTエンジンを、Pyodide / OpenCVを使ってWeb Worker内で動かすローカル試作です。認識方式を置き換える前に、同じコードと画像で性能を比較できます。

## 起動

リポジトリのルートで実行します。既存のNode.js 24、pnpm 11、uvを使用します。

```powershell
pnpm install --frozen-lockfile
uv sync --all-groups
pnpm assistant-web:prepare
pnpm assistant-web:fixtures
pnpm assistant-web:dev
```

<http://127.0.0.1:1423/> をEdge / Chromeで開き、「認識エンジンを準備」を押します。

`prepare`は固定バージョンのランタイムを公式CDNから取得します。初回のみ通信が必要で、取得後は同じコマンドをオフラインで実行できます。NumPy / OpenCVのwheelはロックファイルのSHA-256と照合します。生成物はGitに含めません。

参照画像は既存の`assets/cards/metadata.json`と、その参照先を使用します。別フォルダへ複製せず、Viteの開発用ミドルウェアでローカル配信します。カタログに載った画像と、明示した3つのPythonファイルだけを配信します。カード画像がなければ準備に失敗します。

## 使い方

1. 「画像を開く」で撮影済み画像を選ぶか、「カメラを開始」を押します。
2. 「1回認識する」で候補・参照画像・位置・処理時間を確認します。
3. 映像上をドラッグすると照合範囲を限定できます。「範囲を解除」で全体へ戻します。
4. カメラ選択を変える場合は、選択後に「カメラを開始」を押します。
5. 「連続認識」は1件の処理完了後に指定間隔を空けて再実行します。間隔はFPSや認識遅延を保証する値ではありません。
6. 入力の最大辺は960 / 1280 / 1920pxから選びます。設定値を超える場合のみ縮小します。

カメラの許可が必要です。localhostのHTTPで利用できます。通話アプリとのカメラ同時使用、実カメラの反射・遮蔽への精度、スマートフォンは未評価です。自動テストのカメラは仮想入力です。

## 比較する

```powershell
pnpm assistant-web:fixtures
pnpm assistant-web:baseline
```

ネイティブのレポートは`.cache/assistant-native.json`へ出力します。ブラウザで「比較テストを実行」→「測定JSONを保存」を操作すると、同じ入力のブラウザレポートを取得できます。どちらも各入力の最初の1回をウォームアップとして除外し、既定で3回ずつ測定します。

比較入力は960×720pxのPNGです。透視変形・180度回転・部分遮蔽と、カードを含まない無地・固定シードのノイズの5種類を生成します。198枚の参照画像すべてを照合対象にします。合成画像での回帰確認であり、実カメラでの認識率を示しません。

| レポートの値      | 意味                                                                                        |
| ----------------- | ------------------------------------------------------------------------------------------- |
| `recognition_ms`  | 既存Pythonエンジンの特徴抽出・全参照照合時間                                                |
| `worker_ms`       | Pythonへの入力変換・結果のJSON化を含むWorker内の時間                                        |
| `total_ms`        | ブラウザ側の描画・切り出し・転送・結果受信まで。撮影遅延と結果の画面描画完了時間は含まない  |
| `index_ms`        | 参照画像のデコード・特徴抽出・索引作成                                                      |
| `startup_ms`      | ランタイム・画像のロードから索引作成まで                                                    |
| `wasm_heap_bytes` | Wasmの確保領域。実使用量やブラウザ全体のメモリではない                                      |
| `correct`         | 最上位候補の番号と期待値の一致。候補なしは`null`として比較。確定状態は別の`confident`に記録 |

パラメーターは既存`RecognitionConfig`の既定値です。Pyodide 0.27.7はPython 3.12.7 / OpenCV 4.10.0 / NumPy 2.0.2を使用し、ネイティブ環境とは依存バージョンが異なります。レポート内のバージョンと設定も確認してください。同じPCで、他方の測定や重い処理を止めて順に比較します。

## 構成と範囲

- `src/main.js`: カメラ・画像・範囲指定・計測画面。
- `public/recognition-worker.js`: ローカルランタイムと既存PythonソースをロードするWorker。
- `python/bridge.py`: ブラウザとネイティブ計測で共有するJSON境界。
- `vite.config.js`: ローカル画像・Pythonソースの配信。
- `scripts/prepare-assistant-web.mjs`: ランタイムの取得。
- `scripts/generate-assistant-fixtures.py`: 再現可能な比較入力の生成。
- `scripts/benchmark-assistant.py`: ネイティブの基準測定。

既存の`recognition.py`と`catalog.py`を変更せず、起動時にWorkerへ読み込みます。Qt UI、サイズ登録、裏面判定、2回確認による自動追跡、対戦管理は移植していません。試作の「連続認識」は単発照合の繰り返しです。

実行中のランタイム・画像はlocalhostから取得し、映像や画像を外部へアップロードする処理はありません。E2Eでも外部リクエストがないことを確認します。サーバーは127.0.0.1で待ち受けます。公開ビルド・PWA・デプロイ設定は用意していません。

## 検証

```powershell
pnpm --filter @wuwatcg/assistant-web format:check
uv run ruff check apps/assistant-web/python scripts/generate-assistant-fixtures.py scripts/benchmark-assistant.py
pnpm assistant-web:e2e
```

Edgeで実際のWasmと198枚の画像をロードし、照合、JSON出力、範囲指定、仮想カメラ、初期化失敗、配信対象の制限を確認します。ランタイムと比較画像は事前に準備してください。レポート・スクリーンショットは`apps/assistant-web/test-results/`へ出力します。
