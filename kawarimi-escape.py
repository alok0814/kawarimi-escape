#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kawarimi-escape — 会議から消えるやつ（変わり身の術エスケープ）

Zoom / Teams / Google Meet のビデオ会議中、手のジェスチャーをすると
煙と一緒に自分が消えて、跡に「失礼します」と書いた藁のかかし
（または丸太）が残る、仮想カメラ用のお遊びアプリ。

仕組み:
  1. Webカメラ映像を OpenCV で受け取る
  2. MediaPipe Hands でジェスチャーを検出（3種類、後述）
  3. 発動したら煙パーティクル → 事前に撮影した「誰もいない背景」＋かかし
  4. pyvirtualcam で OBS の仮想カメラへ送り、会議アプリのカメラ選択で
     「OBS Virtual Camera」を選ぶ

【大事な前提 — macOS では OBS の仮想カメラを借りる】
  pyvirtualcam は仮想カメラそのものを作らない。既存の仮想カメラに
  映像を送るだけ。macOS では OBS Studio の仮想カメラを使う:
    - OBS Studio 30 以降をインストール
    - OBS を一度起動 →「仮想カメラ開始」→「停止」
      （この一度の操作で仮想カメラがシステムに登録される）
    - その後は OBS を起動したままでなくても、このアプリだけで動く
      （ただし効果音と自分の声を Zoom に届けたい場合は OBS が必要。
       詳しくは docs/SETUP.md）

使い方:
  $ python3 -m venv .venv && source .venv/bin/activate
  $ pip install -r requirements.txt
  $ python kawarimi-escape.py

ジェスチャー（どれでも発動、0.35秒キープ）:
  - 両手を頭の高さまでパッと上げる
  - 顔／胸の前で両手を合わせて印を結ぶ
  - 片手／両手を顔の前にかざす（指先は上向き）

キー操作:
  b       … 席を外した状態で押すと「背景だけ」を撮影 (clean plate)
  Space   … 手動で発動 / 復帰
  r       … 復帰
  q       … 終了

注意:
  - 出力映像は左右反転しない（相手に文字が正しく読めるため）。
    プレビューだけ鏡像表示なので、かかしの文字は逆向きに見えるが正常。
  - 効果音はノイズから合成した「ポフッ」という音で、既存作品の
    音声・画像は一切使っていない。かかしの絵は作者のオリジナル。
  - 身内ネタ・デモ用。相手を本気で騙す用途には使わないこと。

ライセンス: MIT (コード) / assets/scarecrow.png は NOTICE.md を参照
"""
import argparse
import math
import random
import sys
import time
import wave

import cv2
import numpy as np

try:
    import mediapipe as mp
except ImportError:
    mp = None

try:
    import pyvirtualcam
except ImportError:
    pyvirtualcam = None

try:
    import sounddevice as sd
except ImportError:
    sd = None


# ---------------------------------------------------------------------------
# ジェスチャー判定（MediaPipe の 21 ランドマークから純粋に判定する）
# points: 1つの手 = [(x, y), ...] × 21（正規化座標 0..1）
#   0: 手首 / 5: 人差し指の付け根 / 8: 人差し指の先 / 12: 中指の先 / 17: 小指の付け根
# ---------------------------------------------------------------------------

def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def detect_gesture(hands):
    """検出できたら 'both_up' | 'seal' | 'face_cover'、なければ None を返す。"""
    if not hands:
        return None

    # 両手を上げる: 2つの手首が両方とも画面の上半分にある
    if len(hands) >= 2 and all(h[0][1] < 0.48 for h in hands):
        return "both_up"

    # 印を結ぶ: 両手が顔〜胸の前で近接している（手首同士・指先同士が近い）
    if len(hands) >= 2:
        a, b = hands[0], hands[1]
        if (0.20 < a[0][1] < 0.80 and 0.20 < b[0][1] < 0.80
                and _dist(a[0], b[0]) < 0.20 and _dist(a[8], b[8]) < 0.24):
            return "seal"

    # 顔の前に手をかざす: 手のひらが顔の位置（中央・上寄り）に大きく写る
    for h in hands:
        palm_x = (h[0][0] + h[5][0] + h[17][0]) / 3
        palm_y = (h[0][1] + h[5][1] + h[17][1]) / 3
        hand_size = _dist(h[0], h[12])  # 手首→中指の先。カメラに近いほど大きい
        if 0.30 < palm_x < 0.70 and palm_y < 0.48 and hand_size > 0.26:
            return "face_cover"

    return None


# ---------------------------------------------------------------------------
# 煙パーティクル
# ---------------------------------------------------------------------------

class Smoke:
    def __init__(self):
        self.particles = []

    def spawn(self, cx, cy, spread_x, spread_y, n=40):
        for _ in range(n):
            self.particles.append({
                "x": cx + (random.random() - 0.5) * spread_x,
                "y": cy + (random.random() - 0.5) * spread_y,
                "r": 20 + random.random() * 45,
                "vx": (random.random() - 0.5) * 70,
                "vy": -35 - random.random() * 70,
                "vr": 90 + random.random() * 130,
                "life": 1.0,
            })

    def draw(self, frame, dt):
        alive = []
        for p in self.particles:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["r"] += p["vr"] * dt
            p["life"] -= dt * 0.9
            if p["life"] <= 0:
                continue
            alive.append(p)
            alpha = max(0.0, min(1.0, 0.75 * p["life"]))
            overlay = frame.copy()
            cv2.circle(overlay, (int(p["x"]), int(p["y"])), int(p["r"]),
                       (235, 235, 235), -1, cv2.LINE_AA)
            cv2.addWeighted(overlay, alpha * 0.55, frame, 1 - alpha * 0.55, 0, frame)
        self.particles = alive


# ---------------------------------------------------------------------------
# 描画: 丸太（フォールバック）と、かかしスプライト
# ---------------------------------------------------------------------------

def draw_log(frame, cx, cy, w=300, bounce=0):
    """丸太を描く（切り口の年輪つき）。スプライトが無いときの標準表示。"""
    h = int(w * 0.34)
    y = int(cy + bounce)
    x0, x1 = cx - w // 2, cx + w // 2
    cv2.rectangle(frame, (x0, y - h // 2), (x1, y + h // 2),
                  (32, 69, 138), -1, cv2.LINE_AA)
    cv2.rectangle(frame, (x0, y - h // 2), (x1, y - h // 2 + 8),
                  (53, 106, 160), -1, cv2.LINE_AA)
    for i in (-1, 0, 1):
        yy = y + int(i * h * 0.22)
        cv2.line(frame, (x0 + 14, yy), (x1 - 14, yy), (12, 35, 60), 3, cv2.LINE_AA)
    cv2.ellipse(frame, (x0 + 4, y), (h // 2, h // 2), 0, 0, 360,
                (159, 207, 232), -1, cv2.LINE_AA)
    for rr in (0.32, 0.55, 0.78):
        cv2.ellipse(frame, (x0 + 4, y),
                    (int(h // 2 * rr), int(h // 2 * rr)), 0, 0, 360,
                    (79, 141, 185), 2, cv2.LINE_AA)


def load_sprite(path, target_h):
    """透過 PNG を読み、指定の高さにリサイズして返す。失敗したら None。"""
    if not path:
        return None
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        print(f"スプライトを読めなかった: {path}（丸太で代替するよ）", file=sys.stderr)
        return None
    if img.ndim < 3 or img.shape[2] < 4:
        print("スプライトに透明チャンネルがないので丸太で代替するよ", file=sys.stderr)
        return None
    scale = target_h / img.shape[0]
    return cv2.resize(img, (max(1, int(img.shape[1] * scale)), target_h),
                      interpolation=cv2.INTER_AREA)


def draw_sprite(frame, sprite, cx, bottom_y, bounce=0):
    """透過スプライトを (cx, bottom_y) を足元中心として合成する。"""
    sh, sw = sprite.shape[:2]
    y1 = int(bottom_y + bounce)
    y0 = y1 - sh
    x0 = int(cx - sw // 2)
    x1 = x0 + sw
    H, W = frame.shape[:2]
    fx0, fy0 = max(0, x0), max(0, y0)
    fx1, fy1 = min(W, x1), min(H, y1)
    if fx0 >= fx1 or fy0 >= fy1:
        return
    sx0, sy0 = fx0 - x0, fy0 - y0
    roi = frame[fy0:fy1, fx0:fx1].astype(np.float32)
    spr = sprite[sy0:sy0 + (fy1 - fy0), sx0:sx0 + (fx1 - fx0)].astype(np.float32)
    alpha = (spr[:, :, 3:4] / 255.0)
    frame[fy0:fy1, fx0:fx1] = (spr[:, :, :3] * alpha + roi * (1 - alpha)).astype(np.uint8)


# ---------------------------------------------------------------------------
# 効果音: ノイズから合成する「ポフッ」。任意で自分の WAV に差し替え可。
# ---------------------------------------------------------------------------

def synth_poof(sr=48000, dur=0.55):
    n = int(sr * dur)
    rng = np.random.default_rng()
    noise = rng.standard_normal(n).astype(np.float32)
    k = 24
    kernel = np.ones(k, dtype=np.float32) / k
    sig = np.convolve(np.convolve(noise, kernel, mode="same"), kernel, mode="same")
    env = np.exp(-np.linspace(0, 4.5, n)).astype(np.float32)
    sig = sig * env
    peak = np.max(np.abs(sig)) or 1.0
    return (sig / peak * 0.8).reshape(-1, 1)


def load_wav(path, target_sr=48000):
    with wave.open(path, "rb") as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError("16-bit WAV のみ対応")
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    data = data.reshape(-1, ch).mean(axis=1, keepdims=True)
    if sr != target_sr:
        idx = np.linspace(0, len(data) - 1, int(len(data) * target_sr / sr))
        data = data[idx.astype(int)]
    return data, target_sr


class PoofPlayer:
    """sounddevice があれば効果音を鳴らす。無ければ無音で続行。"""

    def __init__(self, device=None, sound_file=None):
        self.ok = False
        self.samples = None
        self.sr = 48000
        self.device = None
        if sd is None:
            print("sounddevice がないので効果音なしで続けるよ"
                  "（pip install sounddevice）", file=sys.stderr)
            return
        try:
            if sound_file:
                self.samples, self.sr = load_wav(sound_file)
                print(f"効果音: {sound_file}")
            else:
                self.samples = synth_poof(self.sr)
                print("効果音: 合成ポフ音")
            self.device = self._resolve_device(device)
            self.ok = True
            name = device if device is not None else "既定の出力"
            print(f"効果音の再生先: {name}")
        except Exception as e:
            print(f"効果音を初期化できなかった ({e})。無音で続けるよ。", file=sys.stderr)

    @staticmethod
    def _resolve_device(device):
        if device is None:
            return None
        try:
            return int(device)
        except (TypeError, ValueError):
            pass
        for i, d in enumerate(sd.query_devices()):
            if device.lower() in d["name"].lower() and d["max_output_channels"] > 0:
                return i
        print(f"音声デバイス '{device}' が見つからない。既定の出力を使うよ。",
              file=sys.stderr)
        return None

    def play(self):
        if self.ok:
            try:
                sd.play(self.samples, self.sr, device=self.device)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(description="会議から消えるやつ（変わり身エスケープ）")
    p.add_argument("--camera", type=int, default=0, help="カメラ番号 (既定: 0)")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--detect-every", type=int, default=3,
                   help="手の検出を何フレームに1回やるか。大きくすると軽くなる (既定: 3)")
    p.add_argument("--detect-width", type=int, default=480,
                   help="検出用に縮小する幅 (既定: 480)")
    p.add_argument("--hold", type=float, default=0.35,
                   help="ジェスチャーをキープする秒数 (既定: 0.35)")
    p.add_argument("--sprite", default=None,
                   help="消えた後に表示する透過PNG (既定: assets/scarecrow.png)")
    p.add_argument("--no-sprite", action="store_true", help="かかしではなく丸太を表示")
    p.add_argument("--no-vcam", action="store_true", help="仮想カメラへ送らずプレビューだけ")
    p.add_argument("--audio-device", default=None,
                   help='効果音の出力先。番号か名前の一部（例: "BlackHole 2ch"）')
    p.add_argument("--sound-file", default=None,
                   help="効果音を自分の WAV で差し替える（16-bit WAV）")
    p.add_argument("--no-sound", action="store_true", help="効果音を鳴らさない")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    W, H, FPS = args.width, args.height, args.fps

    cap = cv2.VideoCapture(args.camera)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, H)
    if not cap.isOpened():
        print("カメラを開けなかった。OS のカメラ許可を確認してね。", file=sys.stderr)
        return 1

    hands = None
    if mp is not None and hasattr(mp, "solutions"):
        hands = mp.solutions.hands.Hands(
            max_num_hands=2, model_complexity=0,
            min_detection_confidence=0.6, min_tracking_confidence=0.5)
    else:
        print("MediaPipe の手検出が使えない。Space / b / r キーで操作してね。",
              file=sys.stderr)

    sprite = None
    if not args.no_sprite:
        sprite_path = args.sprite
        if sprite_path is None:
            import os
            cand = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "assets", "scarecrow.png")
            sprite_path = cand if os.path.exists(cand) else None
        sprite = load_sprite(sprite_path, int(H * 0.66))
        if sprite is not None:
            print("消えた後の姿: かかし (assets/scarecrow.png)")

    player = None if args.no_sound else PoofPlayer(args.audio_device, args.sound_file)

    vcam = None
    if not args.no_vcam and pyvirtualcam is not None:
        try:
            vcam = pyvirtualcam.Camera(width=W, height=H, fps=FPS)
            print(f"仮想カメラへ送信中: {vcam.device}")
            print("会議アプリのカメラで OBS Virtual Camera を選んでね。")
        except Exception as e:
            print(f"仮想カメラを開けなかった ({e})。", file=sys.stderr)
            print("macOS では OBS 30+ を一度起動して「仮想カメラ開始→停止」してから"
                  "再実行してね。プレビュー表示だけで続けるよ。", file=sys.stderr)
    elif not args.no_vcam:
        print("pyvirtualcam がないのでプレビュー表示だけするよ。", file=sys.stderr)

    bg_plate = None
    mode = "live"  # live | smoke_out | gone | smoke_in
    mode_start = time.time()
    gone_start = time.time()
    smoke = Smoke()
    hold_since = 0.0
    last_trigger = 0.0
    last_gesture = None
    frame_no = 0
    fps_count, fps_time, fps_disp = 0, time.time(), 0.0

    print("b: 背景を撮影 / Space: 発動・復帰 / ジェスチャー: 発動 / r: 復帰 / q: 終了")

    def trigger(now):
        nonlocal mode, mode_start, gone_start
        if mode == "live":
            mode, mode_start = "smoke_out", now
            smoke.spawn(W // 2, int(H * 0.55), W * 0.55, H * 0.6)
            if player:
                player.play()
        elif mode == "gone":
            mode, mode_start = "smoke_in", now
            smoke.spawn(W // 2, int(H * 0.55), W * 0.55, H * 0.6)
            if player:
                player.play()

    prev = time.time()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frame = cv2.resize(frame, (W, H))  # 出力は反転しない（相手側の向きが正）
        now = time.time()
        dt = min(0.05, now - prev)
        prev = now
        frame_no += 1

        # --- ジェスチャー検出（間引き＋縮小で軽くする） ---
        if hands is not None and mode in ("live", "gone"):
            if frame_no % max(1, args.detect_every) == 0:
                scale = args.detect_width / W
                small = cv2.resize(frame, (args.detect_width, int(H * scale)))
                res = hands.process(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
                pts = []
                if res.multi_hand_landmarks:
                    for lm in res.multi_hand_landmarks:
                        pts.append([(p.x, p.y) for p in lm.landmark])
                last_gesture = detect_gesture(pts)
            if last_gesture:
                if not hold_since:
                    hold_since = now
                elif now - hold_since > args.hold and now - last_trigger > 2.5:
                    last_trigger = now
                    hold_since = 0.0
                    trigger(now)
            else:
                hold_since = 0.0

        # --- 描画 ---
        if mode == "live":
            out = frame.copy()
            smoke.draw(out, dt)
        elif mode == "smoke_out":
            out = frame.copy()
            if now - mode_start < 0.25:
                smoke.spawn(W // 2, int(H * 0.55), W * 0.55, H * 0.6, 14)
            smoke.draw(out, dt)
            if now - mode_start > 0.62:
                mode = "gone"
                gone_start = now
        else:
            out = bg_plate.copy() if bg_plate is not None else np.full(
                (H, W, 3), (33, 26, 23), dtype=np.uint8)
            t = now - gone_start
            bounce = (abs(math.sin(t * 14)) * 26 * (1 - t / 0.45)
                      if mode == "gone" and t < 0.45 else 0)
            if sprite is not None:
                draw_sprite(out, sprite, W // 2, int(H * 0.99), bounce)
            else:
                draw_log(out, W // 2, int(H * 0.78), 300, bounce)
            if mode == "smoke_in":
                if now - mode_start < 0.25:
                    smoke.spawn(W // 2, int(H * 0.55), W * 0.55, H * 0.6, 14)
                smoke.draw(out, dt)
                if now - mode_start > 0.62:
                    mode = "live"
            else:
                smoke.draw(out, dt)

        # --- FPS 表示 ---
        fps_count += 1
        if now - fps_time >= 0.5:
            fps_disp = fps_count / (now - fps_time)
            fps_count, fps_time = 0, now

        label = {"live": "LIVE  b: capture bg / Space, gesture: vanish",
                 "smoke_out": "POOF!",
                 "gone": "GONE  Space, gesture / r: return",
                 "smoke_in": "returning..."}.get(mode, "")
        cv2.putText(out, f"{label}   [{fps_disp:.0f} fps]", (16, H - 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)

        if vcam is not None:
            vcam.send(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))
            vcam.sleep_until_next_frame()

        # プレビューだけ鏡像（自分の見え方確認用。出力は反転していない）
        cv2.imshow("kawarimi-escape (preview / mirrored)", cv2.flip(out, 1))

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("b"):
            bg_plate = frame.copy()
            print("背景を撮影した。席に戻ってOK。")
        elif key == ord(" "):
            trigger(now)
        elif key == ord("r") and mode == "gone":
            trigger(now)

    cap.release()
    if vcam is not None:
        vcam.close()
    cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
