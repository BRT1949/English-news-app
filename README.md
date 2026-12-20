# News Vocab Briefing（完全無料・ハンズフリー英語ニュース語彙アプリ）

毎朝 **ABC World News Tonight with David Muir** と **Up First from NPR** から重要表現を自動抽出し、

- **聞く前2分の予習 MP3**（英語表現 → 短い例文 → 日本語 → 英語）
- **耳だけ復習 MP3**（過去表現＋今日の表現をランダムにミックス）
- **Apple Podcasts 登録用の非公開RSS (`feed.xml`)**
- **スマホ用の軽量Webアプリ（表現集積・検索・絞り込み・CSV保存）**

を **完全無料（¥0）** で自動生成・運用するための最小構成です。

---

## 仕組み（なぜ無料でトークンをほぼ使わないか）

1. **テキスト取得（0トークン）**
   - `ABC World News Tonight with David Muir`: RSS で音声URL・概要を取得し、YouTube公式チャンネルのフル放送字幕を優先取得（取れない日はRSS概要へ自動フォールバック）
   - `Up First from NPR`: RSS から公式サイトのトランスクリプト／記事本文を取得
2. **重要表現の抽出（0トークン）**
   - ローカルの単語リスト（基礎語除外＋重要語彙＋ニュース句動詞）で **上位8表現＋元の1文** を0トークンで絞り込み
3. **意味・例文の整形（極小トークン・最軽量モデル）**
   - 全文ではなく、**絞り込んだ8表現＋8文だけ** を最軽量モデル（デフォルト: `gemini-2.5-flash-lite`）に渡して自然な日本語訳・短い例文を作成
   - APIキー未設定／上限到達時は、**0トークン抽出結果そのまま**で安全にフォールバック
4. **音声生成（0円・APIキー不要）**
   - 無料の `edge-tts`（`en-US-GuyNeural` + `ja-JP-NanamiNeural`）で1本の MP3 を作成
   - MP3再生なので iPhone の**画面オフ・ポケット収納・イヤホン操作**が安定して効く

---

## 完全無料で動かすセットアップ手順（10分）

### 1. GitHub リポジトリに配置
この `news-vocab-app` フォルダの中身を新しい GitHub リポジトリにプッシュします。
（※ **GitHub Pages** を無料で使うには Public リポジトリが基本です。自分専用の非公開にしたい場合は、URLを共有しないかローカル運用でも動きます。）

### 2. GitHub Pages を有効化
- リポジトリの **Settings → Pages**
- Source: `Deploy from a branch`
- Branch: `main` / Folder: `/docs` → Save

### 3. （任意・おすすめ）Gemini API 無料枠キーを設定
- Google AI Studio で無料の API キーを取得
- リポジトリの **Settings → Secrets and variables → Actions**
- New repository secret: `GEMINI_API_KEY` にキーを登録
- モデルを変えたい場合だけ Variable `GEMINI_MODEL` を設定（未設定なら `gemini-2.5-flash-lite`）

### 4. 初回実行
- **Actions → Daily News Vocab Briefing → Run workflow**
- 完了すると `docs/data/vocab.json`、`docs/audio/latest_preview.mp3`、`docs/audio/latest_review.mp3`、`docs/feed.xml` が自動コミットされます。
- 以後は毎日 **朝6:00（JST）** に自動更新されます。

### 5. iPhone から使う
- Webアプリ: `https://<username>.github.io/<repo>/` を Safari で開き「ホーム画面に追加」
- Apple Podcasts に追加: Webアプリ右上の **「RSSコピー」** → Apple Podcasts の「URLで番組をフォロー」に貼り付け

---

## ローカルで試す / 手動トランスクリプトから作る

```bash
pip install -r requirements.txt

# 0トークン・音声なしで抽出テスト（APIキー不要）
python -m scripts.main --shows abc npr --limit 8 --no-gemini --skip-audio

# Apple Podcasts 等からコピーしたテキストファイルから直接作成
python -m scripts.main --transcript-file sample.txt --transcript-show abc --limit 8
```

---

## ファイル構成

```text
news-vocab-app/
├── .github/workflows/daily.yml  # 毎日自動実行（GitHub Actions 無料枠）
├── scripts/
│   ├── fetch_sources.py         # RSS・YouTube字幕・NPR本文取得
│   ├── wordlists.py             # 0トークン基礎語除外＆TOEFL/ニュース辞書
│   ├── extract_vocab.py         # 0トークン抽出 + 極小トークンGemini整形
│   ├── generate_audio.py        # edge-tts MP3生成
│   ├── build_feed.py            # Apple Podcasts用RSS生成
│   └── main.py                  # パイプライン本体
├── data/vocab.json              # 表現集積マスターデータ
└── docs/                        # GitHub Pages 配信（スマホ用Webアプリ＋MP3＋RSS）
```
