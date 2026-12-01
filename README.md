# kawarimi-escape 🥷💨

**ビデオ会議で手を挙げると、煙と一緒に消えるやつ。**

Zoom / Teams / Google Meet の会議中、手のジェスチャーをすると「ドロン！」と
煙に包まれて自分が消え、跡には **「失礼します」と書いた藁のかかし**
（または丸太）が残ります。戻るときも煙と一緒にパッと復帰。

元ネタは SNS でバズっていた「会議から変わり身の術で逃げる」動画。
実際に本物の Zoom 会議で使って検証した構成を、誰でも再現できる形に
まとめ直したものです。

![concept](docs/images/concept.png)

> アプリが実際に描画した「消えた後」のフレーム（背景はダミーのグラデーション）。
> 本番では背景に、会議前にあなたが撮影した「誰もいない部屋」の映像が入ります。

---

## できること

- **3種類のジェスチャー**で発動（MediaPipe で手の動きを検出）
  1. 両手を頭の高さまでパッと上げる
  2. 顔／胸の前で印を結ぶ（両手を合わせる）
  3. 片手／両手を顔の前にかざす
- 消えた後は、**事前に撮影した「誰もいない部屋」** の映像 ＋ かかしを表示
  （背景を撮っておくのが一番大事なコツ。後述）
- 効果音（ノイズ合成の「ポフッ」）を会議側にも届けられる（OBS 経由）
- 出力は **1280×720 / 30fps** の仮想カメラ映像。Zoom / Teams / Meet で
  カメラとして選ぶだけ

## 2つの動かし方

| | ブラウザ版（お試し） | Python 版（本番） |
|---|---|---|
| ファイル | `web/kawarimi-escape.html` | `kawarimi-escape.py` |
| インストール | 不要（ブラウザで開くだけ） | Python 3.11+ とライブラリ |
| ジェスチャー | 両手上げのみ | 3種類 |
| 消えた後の姿 | 丸太（描画） | かかし（画像）／丸太 |
| 会議への流し方 | OBS のブラウザソース | OBS の仮想カメラへ直接送信 |

まずブラウザ版で動きを触ってみて、本番で使うなら Python 版がおすすめ。

---

## クイックスタート（Python 版 / macOS）

前提: **macOS**、**Python 3.11 か 3.12**、**OBS Studio 30 以降**。
Windows でも動くはずですが、作者の検証環境は Mac です。

```bash
git clone https://github.com/alok0814/kawarimi-escape.git
cd kawarimi-escape

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python kawarimi-escape.py
```

起動したら:

1. **OBS を一度だけ** 起動して「仮想カメラ開始」→「停止」する
   （仮想カメラをシステムに登録するための儀式。これをしないと
   仮想カメラが開けない）
2. アプリのプレビューが出たら、席を外して **`b`** キーを押し、
   **誰もいない部屋の背景** を撮影する
3. 席に戻って、両手を上げる（または `Space`）→ ドロン！

軽くしたいときの推奨オプション（作者の本番設定）:

```bash
python kawarimi-escape.py --audio-device "BlackHole 2ch" --detect-every 3 --detect-width 480
```

## Zoom で使うには

映像と音は別々の配線が必要です。ここが一番ハマりどころなので、
図解つきの手順を分けました → **[docs/SETUP.md](docs/SETUP.md)**

ざっくり言うと:

- **映像**: アプリ →（仮想カメラ）→ Zoom のカメラで「OBS Virtual Camera」
- **音**: 自分の声 ＋ 効果音を OBS で混ぜて →（BlackHole 2ch という
  仮想マイク）→ Zoom のマイクで「BlackHole 2ch」
- Zoom の **ノイズ抑制は「低」**（高いと効果音がノイズとして消される）
- Zoom の **スピーカーに BlackHole を選んではいけない**
  （相手の声が聞こえなくなる）

会議当日の1枚チェックリスト → **[docs/CHECKLIST.md](docs/CHECKLIST.md)**
困ったとき → **[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)**

## 操作まとめ

| 操作 | 動作 |
|---|---|
| 両手上げ / 印 / 顔の前に手（0.35秒キープ） | 消える / 戻る |
| `Space` | 消える / 戻る |
| `r` | 戻る |
| `b` | 背景（誰もいない部屋）を撮影 |
| `q` | 終了 |

主なオプション:

| オプション | 説明 |
|---|---|
| `--sprite path.png` | かかしの代わりに表示する透過 PNG |
| `--no-sprite` | かかしではなく丸太を表示 |
| `--sound-file path.wav` | 効果音を自分の WAV（16-bit）に差し替え ※再配布は禁止 |
| `--audio-device "BlackHole 2ch"` | 効果音の出力先を指定 |
| `--no-vcam` | 仮想カメラに送らずプレビューだけ |
| `--detect-every 3 --detect-width 480` | 手検出を間引いて軽くする |
| `--width 960 --height 540` | それでも重いときの最終手段 |

## 実際にやってハマったところ（先に読んでおくと幸せ）

作者が本物の Zoom でテストして踏んだ地雷集。詳しくは TROUBLESHOOTING に。

1. **自分のプレビューは鏡像**。かかしの「失礼します」は自分の画面では
   逆向きに見えるが、**相手には正しく読めている**。2人でテストして確認済み。
   画像を反転させて直そうとすると相手側が逆になる。
2. **BlackHole は「音を運ぶだけ」**。マイクに BlackHole を選んでも、
   OBS が声を流し込んでいなければ無音になる。会議中 OBS は起動したまま。
3. **スピーカーを BlackHole にすると相手の声が消える**。絶対ダメ。
4. **印を結ぶとき両手をピッタリ合わせすぎると** MediaPipe が
   「1つの手」と誤認する。少し離して、指を立て気味にすると安定する。
5. **背景撮影が全ての土台**。消えた後の画面は、会議前に撮った
   「誰もいない部屋」そのもの。照明やカメラ位置が変わったら撮り直す。

## 注意

- 身内ネタ・デモ用のお遊びアプリです。会社の会議ポリシーや録画の
  有無とは相性を見て、まずは友人との通話で試してください。
- 素材と権利については [NOTICE.md](NOTICE.md) を参照。
  既存作品の音声・画像は含まれていません。

## ライセンス

コードは MIT ライセンス（[LICENSE](LICENSE)）。
`assets/scarecrow.png` の扱いは [NOTICE.md](NOTICE.md) を参照。

---

*English summary: A virtual-camera gag app for Zoom/Teams/Meet. Raise both
hands (or make a hand seal, or cover your face) and you vanish in a puff of
smoke, leaving a scarecrow that says "excuse me" (失礼します) behind.
Python + OpenCV + MediaPipe + pyvirtualcam (via OBS Virtual Camera on
macOS). See docs/SETUP.md for the full wiring, including the BlackHole
audio route for the poof sound.*
