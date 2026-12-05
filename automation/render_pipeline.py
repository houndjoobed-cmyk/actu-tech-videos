"""Parametric neo-brutalist video renderer, Edge/Piper TTS synthesizer, and audio mixer."""

from __future__ import annotations

import asyncio
import json
import math
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import time
from typing import Any

import cv2
import numpy as np
import scipy.io.wavfile as wf
import scipy.signal as ss
from PIL import ImageDraw

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import engine as E  # noqa: E402
from automation.schema import SceneSpec, VideoStoryboard  # noqa: E402

SR = 44100
PAD_IN = 0.35
PAD_OUT = 0.35

COLOR_MAP: dict[str, tuple[int, int, int]] = {
    "ink": E.INK,
    "red": E.RED,
    "white": E.WHITE,
}

FILL_MAP: dict[str, tuple[int, int, int]] = {
    "yellow": E.YELLOW,
    "green": E.GREEN,
    "peach": (255, 190, 170),
    "blue": (190, 215, 255),
    "white": E.WHITE,
    "orange": E.ORANGE,
    "red": E.RED,
    "gray": E.GRAY,
}

VALID_ICONS = {"code", "api", "ai", "chart", "shield", "flask", "star", "rocket", "phone"}
VALID_EXPRS = {"wink", "happy", "smug", "worry"}
CONFETTI_PAL = [E.RED, E.ORANGE, E.YELLOW, E.BLUE, E.GREEN, E.WHITE]


def _resolve_tts_dir(explicit_dir: pathlib.Path | None = None) -> pathlib.Path:
    candidates = [
        explicit_dir,
        REPO_ROOT / "tts" / "vits-piper-fr_FR-siwis-medium",
        pathlib.Path(r"G:\video-tiktok\tts\vits-piper-fr_FR-siwis-medium"),
        pathlib.Path(r"C:\Users\HOUNDJO\Downloads\video-tiktok\tts\vits-piper-fr_FR-siwis-medium"),
        pathlib.Path("/tmp/tts/vits-piper-fr_FR-siwis-medium"),
    ]
    for cand in candidates:
        if cand and (cand / "fr_FR-siwis-medium.onnx").exists():
            return cand
    raise FileNotFoundError(
        "Modèle Piper introuvable (fr_FR-siwis-medium.onnx). "
        "Télécharge-le dans tts/vits-piper-fr_FR-siwis-medium/."
    )


def _compute_speech_bounds(x: np.ndarray) -> tuple[np.ndarray, float, float]:
    peak = float(np.abs(x).max())
    if peak > 1e-6:
        x = x / peak * 0.9
    env = np.convolve(np.abs(x), np.ones(441) / 441, mode="same")
    idx = np.where(env > 0.03 * float(env.max() + 1e-9))[0]
    if len(idx) > 0:
        s0, s1 = float(idx[0] / SR), float(idx[-1] / SR)
    else:
        s0, s1 = 0.05, max(0.2, len(x) / SR - 0.05)
    return x, s0, s1


def _synthesize_edge_scene(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    wav_out: pathlib.Path,
    ffmpeg_bin: str,
) -> tuple[float, float, float]:
    """Synthesize one scene with Microsoft Edge TTS (natural French + English tech terms)."""
    import edge_tts

    mp3_tmp = wav_out.with_suffix(".tmp.mp3")

    async def _run() -> None:
        comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
        await comm.save(str(mp3_tmp))

    last_err: Exception | None = None
    for attempt in range(2):
        try:
            asyncio.run(_run())
            if mp3_tmp.exists() and mp3_tmp.stat().st_size > 256:
                break
            raise RuntimeError("Fichier MP3 Edge TTS vide.")
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(1.5)
    else:
        raise RuntimeError(f"Edge TTS échoué : {last_err}")

    try:
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(mp3_tmp),
                "-ar",
                str(SR),
                "-ac",
                "1",
                "-sample_fmt",
                "s16",
                str(wav_out),
            ],
            check=True,
        )
    finally:
        if mp3_tmp.exists():
            mp3_tmp.unlink()

    sr_read, samples = wf.read(str(wav_out))
    if sr_read != SR or len(samples) == 0:
        raise RuntimeError(f"WAV Edge TTS invalide (sr={sr_read}, len={len(samples)})")
    x = samples.astype(np.float32) / 32767.0
    if float(np.abs(x).max()) <= 1e-5:
        raise RuntimeError("Audio Edge TTS silencieux.")
    x, s0, s1 = _compute_speech_bounds(x)
    wf.write(str(wav_out), SR, (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16))
    return float(len(x) / SR), s0, s1


_PIPER_PHONETICS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bGitHub\b", re.IGNORECASE), "Guitte-Heub"),
    (re.compile(r"\bClaude\b", re.IGNORECASE), "Clôde"),
    (re.compile(r"\bAnthropic\b", re.IGNORECASE), "Antropike"),
    (re.compile(r"\bOpenAI\b", re.IGNORECASE), "Opène É aïe"),
    (re.compile(r"\bChatGPT\b", re.IGNORECASE), "Tchatte Jé Pé Té"),
    (re.compile(r"\bGoogle\b", re.IGNORECASE), "Gougle"),
    (re.compile(r"\bVercel\b", re.IGNORECASE), "Vèrcèle"),
    (re.compile(r"\bDocker\b", re.IGNORECASE), "Dokère"),
    (re.compile(r"\bCloud\b", re.IGNORECASE), "Claoude"),
    (re.compile(r"\bPull Requests?\b", re.IGNORECASE), "Poule Récouèste"),
    (re.compile(r"\btokens\b", re.IGNORECASE), "tokènes"),
    (re.compile(r"\btoken\b", re.IGNORECASE), "tokène"),
    (re.compile(r"\bbenchmarks\b", re.IGNORECASE), "bèntchemarks"),
    (re.compile(r"\bbenchmark\b", re.IGNORECASE), "bèntchemark"),
    (re.compile(r"\bZero Trust\b", re.IGNORECASE), "Zéro Treuste"),
    (re.compile(r"\bphishing\b", re.IGNORECASE), "fichingue"),
    (re.compile(r"\bransomware\b", re.IGNORECASE), "ranne-somme-ouère"),
    (re.compile(r"\bframework\b", re.IGNORECASE), "fréme-oueurke"),
    (re.compile(r"\bprompts\b", re.IGNORECASE), "pronptes"),
    (re.compile(r"\bprompt\b", re.IGNORECASE), "pronpte"),
]


def _phonetize_for_piper(text: str) -> str:
    out = text
    for pattern, repl in _PIPER_PHONETICS:
        out = pattern.sub(repl, out)
    return out


def _synthesize_piper_scene(
    text: str,
    voice: Any,
    syn: Any,
    wav_out: pathlib.Path,
) -> tuple[float, float, float]:
    """Synthesize one scene with local Piper TTS (offline fallback)."""
    parts: list[np.ndarray] = []
    sr = 22050
    for chunk in voice.synthesize(text, syn_config=syn):
        arr = chunk.audio_float_array.astype(np.float32)
        sr = chunk.sample_rate
        if len(arr) > 0:
            parts.append(arr)
            parts.append(np.zeros(int(0.14 * sr), dtype=np.float32))

    if not parts:
        x = np.zeros(int(1.5 * SR), dtype=np.float32)
        s0, s1 = 0.05, 1.45
    else:
        raw = np.concatenate(parts[:-1]) if len(parts) > 1 else parts[0]
        x = ss.resample_poly(raw, SR, sr).astype(np.float32)
        x, s0, s1 = _compute_speech_bounds(x)

    wf.write(str(wav_out), SR, (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16))
    return float(len(x) / SR), s0, s1


def synthesize_tts(
    storyboard: VideoStoryboard,
    work_dir: pathlib.Path,
    brand: dict[str, Any] | None = None,
    tts_dir: pathlib.Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Generate per-scene French TTS wav files (Edge TTS primary + automatic Piper fallback)."""
    tts_cfg = (brand or {}).get("tts", {})
    provider = (os.environ.get("TTS_PROVIDER") or tts_cfg.get("provider") or "edge").strip().lower()
    edge_voice = (os.environ.get("EDGE_TTS_VOICE") or tts_cfg.get("edge_voice") or "fr-FR-RemyMultilingualNeural").strip()
    edge_rate = (os.environ.get("EDGE_TTS_RATE") or tts_cfg.get("edge_rate") or "+6%").strip()
    edge_pitch = (os.environ.get("EDGE_TTS_PITCH") or tts_cfg.get("edge_pitch") or "+0Hz").strip()

    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = _find_ffmpeg()

    piper_voice = None
    piper_syn = None

    def _ensure_piper() -> tuple[Any, Any]:
        nonlocal piper_voice, piper_syn
        if piper_voice is None:
            from piper import PiperVoice, SynthesisConfig

            model_dir = _resolve_tts_dir(tts_dir)
            piper_voice = PiperVoice.load(
                str(model_dir / "fr_FR-siwis-medium.onnx"),
                config_path=str(model_dir / "fr_FR-siwis-medium.onnx.json"),
            )
            piper_syn = SynthesisConfig(length_scale=0.90, noise_scale=0.60, noise_w_scale=0.70)
        return piper_voice, piper_syn

    info: dict[str, dict[str, Any]] = {}
    edge_disabled = provider != "edge"

    for scene in storyboard.scenes:
        wav_out = audio_dir / f"{scene.id}.wav"
        engine_used = "piper"
        if not edge_disabled:
            try:
                dur, s0, s1 = _synthesize_edge_scene(
                    text=scene.display,
                    voice=edge_voice,
                    rate=edge_rate,
                    pitch=edge_pitch,
                    wav_out=wav_out,
                    ffmpeg_bin=ffmpeg_bin,
                )
                engine_used = "edge"
            except Exception as exc:
                print(f"[tts] edge-tts failed on {scene.id} ({exc}), falling back to Piper", flush=True)
                edge_disabled = True
                pv, psyn = _ensure_piper()
                dur, s0, s1 = _synthesize_piper_scene(
                    _phonetize_for_piper(scene.display), pv, psyn, wav_out
                )
        else:
            pv, psyn = _ensure_piper()
            dur, s0, s1 = _synthesize_piper_scene(
                _phonetize_for_piper(scene.display), pv, psyn, wav_out
            )

        info[scene.id] = {
            "dur": dur,
            "speech_start": s0,
            "speech_end": s1,
            "engine": engine_used,
        }

    (audio_dir / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


# ---------- Word & subtitle synchronization ----------

def _spoken_weight(word: str) -> int:
    clean = word.strip(".,:;!?…\"'()[]{}")
    weight = len(clean)
    if any(ch.isdigit() for ch in clean):
        weight = max(weight, 6 + len(clean) * 3)
    if "%" in word:
        weight += 10
    if "$" in word or "€" in word:
        weight += 8
    if clean.isupper() and 2 <= len(clean) <= 5:
        weight = max(weight, len(clean) * 3)
    if word.endswith(","):
        weight += 3
    if word.endswith((".", ":", "!", "?", "…")):
        weight += 6
    return max(weight, 1)


def compute_word_timings(scene_entry: dict[str, Any], info: dict[str, dict[str, float]]) -> list[tuple[str, float, float]]:
    disp = re.sub(r"(\d) (%|\$|€|000)", lambda m: m.group(1) + "\u00a0" + m.group(2), scene_entry["disp"])
    disp = disp.replace(" :", "\u00a0:")
    ws = [w for w in disp.split(" ") if w]
    if not ws:
        return [("", scene_entry["vt"], scene_entry["D"] - PAD_OUT)]
    weights = [_spoken_weight(w) for w in ws]
    tot = max(sum(weights), 1)
    sid = scene_entry["id"]
    i0 = info[sid]["speech_start"]
    i1 = max(i0 + 0.1, info[sid]["speech_end"])
    out: list[tuple[str, float, float]] = []
    acc = 0
    for w, wt in zip(ws, weights):
        a = scene_entry["vt"] + i0 + (acc / tot) * (i1 - i0)
        b = scene_entry["vt"] + i0 + ((acc + wt) / tot) * (i1 - i0)
        out.append((w, a, b))
        acc += wt
    return out


def compute_caption_chunks(word_list: list[tuple[str, float, float]]) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    cur: list[tuple[str, float, float]] = []
    for item in word_list:
        cur.append(item)
        txt = " ".join(x[0] for x in cur)
        if len(cur) >= 3 or len(txt) >= 22 or item[0].endswith((",", ".", ":", "!", "?", "…")):
            out.append((txt, cur[0][1]))
            cur = []
    if cur:
        out.append((" ".join(x[0] for x in cur), cur[0][1]))
    return out


# ---------- Drawing helpers ----------

def fit_text_size(txt: str, start_size: int, max_w: float, weight: int = 800, min_size: int = 14) -> int:
    sz = start_size
    while sz > min_size:
        f = E.font(sz, weight)
        if f.getlength(txt) / E.S <= max_w:
            return sz
        sz -= 1
    return min_size


def fit_line(parts: list[tuple[str, tuple[int, int, int]]], size: int, maxw: float = 640) -> int:
    while size > 28:
        f = E.font(size, 900)
        w = sum(f.getlength(t) for t, _ in parts) / E.S
        if w <= maxw:
            return size
        size -= 2
    return 28


class Ctx:
    def __init__(self, fr: np.ndarray, t: float, dur: float, sid: str, cache: dict[str, E.Sprite]):
        self.fr = fr
        self.t = t
        self.D = dur
        self.sid = sid
        self.cache = cache
        self.ex = E.clamp((dur - t) / 0.25)

    def sp(self, key: str, builder) -> E.Sprite:
        if key not in self.cache:
            self.cache[key] = builder()
        return self.cache[key]

    def show(
        self,
        sp: E.Sprite,
        cx: float,
        cy: float,
        t0: float,
        dur: float = 0.42,
        scale: float = 1.0,
        rot: float = 0.0,
        mode: str = "pop",
        alpha: float = 1.0,
        bob: float = 0.0,
    ) -> None:
        u = (self.t - t0) / max(dur, 1e-4)
        if u <= 0:
            return
        if mode == "pop":
            sc = E.ease_out_back(u) * scale
        elif mode == "elastic":
            sc = E.ease_out_elastic(u) * scale
        else:
            sc = scale
            cy = cy + (1.0 - E.ease_out_cubic(u)) * 70.0
        sc *= 0.94 + 0.06 * self.ex
        if bob:
            cy += math.sin((self.t - t0) * 3.2) * bob
        E.place(self.fr, sp, cx, cy, sc, rot, E.clamp(u * 4.0) * self.ex * alpha)

    def local(self, t0: float, dur: float) -> float:
        return E.clamp((self.t - t0) / max(dur, 1e-4))


def _draw_kicker(c: Ctx, text: str, t0: float = 0.10) -> None:
    if not text:
        return
    sz = fit_text_size(text, 30, 640, 800, 18)
    sp = c.sp(f"k_{text}_{sz}", lambda: E.text_sprite(text, sz, 800, E.INK))
    c.show(sp, 360, 148, t0, 0.35, mode="slide")


def _draw_title(c: Ctx, title_lines: list[list[tuple[str, str]]], t0: float = 0.25, y0: float = 232, size: int = 80, gap: float = 88) -> None:
    for i, raw_parts in enumerate(title_lines[:2]):
        parts = [(txt, COLOR_MAP.get(col, E.INK)) for txt, col in raw_parts]
        if not parts:
            continue
        sz = fit_line(parts, size, 640)
        key = f"t_{i}_{sz}_" + "|".join(f"{t}:{c_}" for t, c_ in raw_parts)
        sp = c.sp(key, lambda p=parts, z=sz: E.multi_text(p, z, 900))
        c.show(sp, 360, y0 + i * gap, t0 + 0.18 * i, 0.45)


def _draw_caption(c: Ctx, chunks: list[tuple[str, float]], is_outro: bool) -> None:
    if is_outro or not chunks:
        return
    idx = -1
    for i, (_, t0) in enumerate(chunks):
        if c.t >= t0 - 0.04:
            idx = i
    if idx < 0:
        return
    txt, t0 = chunks[idx]

    def build() -> E.Sprite:
        sz = fit_text_size(txt, 40, 620, 800, 24)
        f = E.font(sz, 800)
        w = min(680.0, f.getlength(txt) / E.S + 56.0)

        def fn(d: ImageDraw.ImageDraw, img: Any, x: float, y: float, ww: float, hh: float) -> None:
            E.dtext(d, x + ww / 2, y + hh / 2 + 1, txt, sz, 800, E.INK)

        return E.card(w, 84, fill=E.WHITE, r=22, sh=7, ow=4, fn=fn)

    sp = c.sp(f"cap_{txt}", build)
    u = (c.t - t0) / 0.14
    sc = 0.88 + 0.12 * E.ease_out_back(u, 1.2)
    E.place(c.fr, sp, 360, 962, sc * (0.96 + 0.04 * c.ex), 0, c.ex * E.clamp(u * 5 + 0.3))


def _confetti(c: Ctx, t0: float, cx: float, cy: float, n: int = 55, seed: int = 1, spread=(-160, -20), speed=(350, 900)) -> None:
    if c.t < t0:
        return
    dt = c.t - t0
    if dt > 2.4:
        return
    rnd = random.Random(seed)
    for _ in range(n):
        ang = math.radians(rnd.uniform(*spread))
        v = rnd.uniform(*speed)
        x = cx + math.cos(ang) * v * dt
        y = cy + math.sin(ang) * v * dt + 0.5 * 1500 * dt * dt
        w, h = rnd.uniform(9, 17), rnd.uniform(5, 9)
        rot = rnd.uniform(0, 6.28) + rnd.uniform(-9, 9) * dt
        col = CONFETTI_PAL[rnd.randrange(len(CONFETTI_PAL))]
        if y > E.H + 30:
            continue
        ca, sa = math.cos(rot), math.sin(rot)
        pts = np.array([[(x + px * ca - py * sa) * E.S, (y + px * sa + py * ca) * E.S] for px, py in [(-w, -h), (w, -h), (w, h), (-w, h)]], np.int32)
        cv2.fillConvexPoly(c.fr, pts, col, cv2.LINE_AA)
        cv2.polylines(c.fr, [pts], True, E.INK, max(1, E.S), cv2.LINE_AA)


def _sparkle(c: Ctx, t0: float, x: float, y: float, r: float = 26, dur: float = 0.7) -> None:
    u = (c.t - t0) / dur
    if u <= 0 or u >= 1:
        return
    k = math.sin(math.pi * u) * r * c.ex
    pts = np.array([[(x + k * math.cos(t) ** 3) * E.S, (y + k * math.sin(t) ** 3) * E.S] for t in np.linspace(0, 2 * math.pi, 40, endpoint=False)], np.int32)
    cv2.fillConvexPoly(c.fr, pts, (255, 255, 255), cv2.LINE_AA)
    cv2.polylines(c.fr, [pts], True, E.INK, 2 * E.S, cv2.LINE_AA)


def _bar_sprite(c: Ctx, wpx: float, h: float, color: tuple[int, int, int], r: int = 12, key_prefix: str = "bar") -> E.Sprite:
    w = max(int(round(wpx)), 2 * r + 2)
    return c.sp(f"{key_prefix}_{w}_{h}_{color}", lambda: E.card(w, h, fill=color, r=r, sh=6, ow=4, pad=10))


def _row_card(label: str, sub: str, glyph: str, col: tuple[int, int, int], w: int = 590, h: int = 98) -> E.Sprite:
    g = glyph if glyph in VALID_ICONS else "star"

    def fn(d: ImageDraw.ImageDraw, img: Any, x: float, y: float, ww: float, hh: float) -> None:
        E.icon_box(d, x + 18, y + (hh - 56) / 2, 56, col, g)
        max_text_w = ww - 112
        sz_l = fit_text_size(label, 27 if sub else 28, max_text_w, 900, 17)
        if sub:
            sz_s = fit_text_size(sub, 19, max_text_w, 600, 14)
            E.dtext(d, x + 92, y + hh / 2 - 14, label, sz_l, 900, E.INK, "lm")
            E.dtext(d, x + 92, y + hh / 2 + 18, sub, sz_s, 600, (90, 84, 72), "lm")
        else:
            E.dtext(d, x + 92, y + hh / 2, label, sz_l, 900, E.INK, "lm")

    return E.card(w, h, fn=fn)


def _mas(expr: str, height: int = 340, label: str = "IA") -> E.Sprite:
    e = expr if expr in VALID_EXPRS else "wink"
    lab = (label or "IA")[:3]
    return E.mascot(e, height, True, lab)


# ---------- Parametric Scene Renderers + Sound Events ----------

def _render_and_events_for_scene(scene: SceneSpec, dur: float, speech_start: float, speech_end: float) -> tuple[Any, list[tuple[float, str, float]]]:
    data = scene.data or {}
    stype = scene.type
    span = max(1.2, speech_end - speech_start)
    t_mid = PAD_IN + speech_start + span * 0.45

    if stype == "hook":
        expr = str(data.get("mascot_expr", "wink"))
        label = str(data.get("mascot_label", "IA"))[:3]
        badge = str(data.get("badge_text", "NOUVEAU !"))[:18]
        icon = str(data.get("icon", "star"))
        if icon not in VALID_ICONS:
            icon = "star"
        T = {"k": 0.1, "t1": 0.25, "mas": 0.45, "card": 0.90, "stamp": min(dur - 0.9, 1.35), "spark": min(dur - 0.8, 1.55)}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=238, size=88, gap=94)
            c.show(c.sp(f"{scene.id}_m", lambda: _mas(expr, 385, label)), 435, 705, T["mas"], 0.6, mode="elastic", bob=5)

            def icon_fn(d, img, x, y, w, h):
                if icon == "star":
                    E.star4(d, x + w / 2, y + h / 2, 50, E.BLUE, E.INK, 4)
                else:
                    E.icon_box(d, x + 27, y + 27, 96, E.YELLOW, icon)

            c.show(c.sp(f"{scene.id}_ic", lambda: E.card(150, 150, fill=E.WHITE, r=24, fn=icon_fn)), 170, 765, T["card"], 0.5, rot=-8)

            def st_fn(d, img, x, y, w, h):
                sz = fit_text_size(badge, 28, w - 28, 900, 16)
                E.dtext(d, x + w / 2, y + h / 2 + 2, badge, sz, 900, E.WHITE)

            c.show(c.sp(f"{scene.id}_st", lambda: E.card(265, 72, fill=E.RED, r=16, fn=st_fn)), 170, 540, T["stamp"], 0.4, rot=-10)
            for i, (dx, dy) in enumerate([(-185, -200), (185, -145), (-115, 140), (210, 155)]):
                _sparkle(c, T["spark"] + 0.12 * i, 435 + dx, 705 + dy, 28)

        ev = [
            (T["k"], "whoosh", 0.6),
            (T["t1"], "impact", 0.9),
            (T["mas"], "pop_lo", 0.8),
            (T["card"], "pop", 0.6),
            (T["stamp"], "stamp", 0.9),
            (T["stamp"] + 0.05, "ding", 0.5),
            (T["spark"], "sparkle", 0.6),
        ]
        return draw, ev

    if stype == "cards4":
        items = list(data.get("items") or [])[:4]
        if not items:
            items = [{"title": "POINT CLÉ", "subtitle": "Explication essentielle", "icon": "ai", "color": "yellow"}]
        step = min(0.55, span / max(len(items) + 1, 2))
        base = PAD_IN + speech_start
        times = [base + i * step for i in range(len(items))]
        T = {"k": 0.1, "t1": 0.25, "cards": times}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=82, gap=86)
            n = len(items)
            h_card = 98 if n <= 4 else 88
            gap_y = 114 if n == 4 else 128
            y_start = 468 if n == 4 else 500
            for i, it in enumerate(items):
                lab = str(it.get("title", "INFO"))
                sub = str(it.get("subtitle", ""))
                gl = str(it.get("icon", "ai"))
                col = FILL_MAP.get(str(it.get("color", "yellow")).lower(), E.YELLOW)
                sp = c.sp(f"{scene.id}_c{i}", lambda l=lab, sb=sub, g=gl, co=col, hc=h_card: _row_card(l, sb, g, co, h=hc))
                c.show(sp, 360, y_start + i * gap_y, T["cards"][i], 0.45, mode="slide")

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7)] + [(t, "tick", 0.9) for t in T["cards"]]
        return draw, ev

    if stype == "levels":
        items = list(data.get("items") or [])[:4]
        if not items:
            items = [{"label": "NIVEAU 1", "sub": "Base", "fraction": 0.4, "color": "green"}, {"label": "NIVEAU 2", "sub": "Avancé", "fraction": 0.9, "color": "red"}]
        stamp_text = str(data.get("stamp_text", "")).strip()
        step = min(0.48, span / max(len(items) + 1, 2))
        base = PAD_IN + speech_start
        times = [base + i * step for i in range(len(items))]
        t_stamp = min(dur - 0.85, times[-1] + 0.55)
        T = {"k": 0.1, "t1": 0.25, "b": times, "stamp": t_stamp}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=80, gap=86)
            X0, SW = 76, 568
            for i, it in enumerate(items):
                lab = str(it.get("label", f"NIVEAU {i+1}"))
                sub = str(it.get("sub", ""))
                frac = float(E.clamp(float(it.get("fraction", 0.5)), 0.24, 1.0))
                col = FILL_MAP.get(str(it.get("color", "yellow")).lower(), E.YELLOW)
                tc = E.WHITE if col == E.RED else E.INK
                y = 468 + i * 88
                u = E.ease_out_cubic(c.local(T["b"][i], 0.5))
                if u > 0:
                    wd = max(175.0, SW * frac * u)

                    def mk(l=lab, s=sub, w_=int(wd), c_=col, tc_=tc, fr_=frac):
                        def fn(d, img, x, y_, ww, hh):
                            sz_l = fit_text_size(l, 23, ww * 0.52, 900, 15)
                            E.dtext(d, x + 18, y_ + hh / 2, l, sz_l, 900, tc_, "lm")
                            if fr_ >= 0.70 and ww > 320 and s:
                                sz_s = fit_text_size(s, 18, ww * 0.42, 700, 13)
                                E.dtext(d, x + ww - 16, y_ + hh / 2, s, sz_s, 700, tc_, "rm")
                        return E.card(w_, 64, fill=c_, r=14, sh=6, fn=fn)

                    sp = c.sp(f"{scene.id}_lv{i}_{int(wd // 8)}", mk)
                    E.place(c.fr, sp, X0 + wd / 2, y, 1, 0, c.ex)
                    if frac < 0.70 and u > 0.85 and sub:
                        sz_s = fit_text_size(sub, 20, max(120.0, 650.0 - (X0 + wd)), 700, 14)
                        st = c.sp(f"{scene.id}_lvs{i}_{sz_s}", lambda s=sub, z=sz_s: E.text_sprite(s, z, 700, (90, 84, 72)))
                        E.place(c.fr, st, X0 + wd + 16 + st.ax / E.S - 8, y, 1, 0, c.ex * E.clamp((u - 0.85) / 0.15))
            if stamp_text:
                _confetti(c, T["stamp"], 490, 825, 35, seed=len(scene.id) + 3)

                def stp(d, img, x, y, w, h):
                    sz = fit_text_size(stamp_text, 26, w - 24, 900, 15)
                    E.dtext(d, x + w / 2, y + h / 2 + 1, stamp_text, sz, 900, E.INK)

                c.show(c.sp(f"{scene.id}_stp", lambda: E.card(290, 66, fill=E.YELLOW, r=16, sh=7, fn=stp)), 490, 825, T["stamp"], 0.5, rot=-3, mode="elastic")

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7)] + [(t, "tick", 0.85) for t in T["b"]]
        if stamp_text:
            ev += [(T["stamp"], "impact", 0.8), (T["stamp"], "chime", 0.7)]
        return draw, ev

    if stype == "checklist":
        rows = [str(r) for r in (data.get("rows") or ["Point essentiel 1", "Point essentiel 2", "Point essentiel 3"])][:4]
        card_title = str(data.get("card_title", "")).strip()
        step = min(0.55, span / max(len(rows) + 1, 2))
        base = PAD_IN + speech_start + 0.2
        r_times = [min(dur - 0.7, base + i * step) for i in range(len(rows))]
        T = {"k": 0.1, "t1": 0.25, "card": 0.65, "r": r_times}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=82, gap=86)
            top_pad = 78 if card_title else 58
            row_h = 96
            total_h = top_pad + len(rows) * row_h + 18
            cy = 605

            def build():
                def fn(d, img, x, y, w, h):
                    if card_title:
                        sz_t = fit_text_size(card_title, 25, w - 40, 900, 16)
                        E.dtext(d, x + w / 2, y + 38, card_title, sz_t, 900, E.INK)
                    for i, r in enumerate(rows):
                        yy = y + top_pad + i * row_h
                        d.rounded_rectangle([(x + 22) * E.S, (yy - 34) * E.S, (x + w - 22) * E.S, (yy + 34) * E.S], 14 * E.S, fill=(247, 243, 232), outline=(220, 212, 192), width=2 * E.S)
                        sz_r = fit_text_size(r, 22, w - 125, 800, 14)
                        E.dtext(d, x + 96, yy, r, sz_r, 800, E.INK, "lm")
                return E.card(596, total_h, fn=fn)

            c.show(c.sp(f"{scene.id}_card", build), 360, cy, T["card"], 0.5, mode="slide")

            def mk_chk():
                im = E.canvas(70, 70)
                d = ImageDraw.Draw(im)
                E.check_circle(d, 35, 35, 24)
                return E.finish(im, 35, 35)

            chk_sp = c.sp("chk_shared", mk_chk)
            for i, t0 in enumerate(T["r"]):
                c.show(chk_sp, 360 - 298 + 22 + 38, cy - total_h / 2 + top_pad + i * row_h, t0, 0.4, mode="elastic")

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["card"], "swipe", 0.5)] + [(t, "ding", 0.8) for t in T["r"]]
        return draw, ev

    if stype == "big_stat":
        try:
            stat_val = float(data.get("stat_value", 95))
        except (TypeError, ValueError):
            stat_val = 95.0
        prefix = str(data.get("stat_prefix", ""))
        suffix = str(data.get("stat_suffix", " %"))
        card_label = str(data.get("card_label", "IMPACT MESURÉ"))
        gauge_frac = float(E.clamp(float(data.get("gauge_fraction", 0.85)), 0.08, 1.0))
        badge_text = str(data.get("badge_text", "CLÉ"))[:18]
        footer_text = str(data.get("footer_text", ""))
        T = {"k": 0.1, "t1": 0.25, "card": 0.65, "badge": 0.95, "num": min(dur - 1.3, PAD_IN + speech_start + 0.35)}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=86, gap=90)

            def base(d, img, x, y, w, h):
                sz = fit_text_size(card_label, 27, w - 40, 900, 16)
                E.dtext(d, x + w / 2, y + h - 118, card_label, sz, 900, E.INK)

            c.show(c.sp(f"{scene.id}_bs", lambda: E.card(580, 355, fn=base)), 360, 635, T["card"], 0.5)
            v = stat_val * E.ease_out_cubic(c.local(T["num"], 0.9)) if c.t >= T["num"] else 0.0
            if c.t >= T["card"] + 0.25:
                is_int = abs(stat_val - round(stat_val)) < 1e-3
                num_str = f"{int(round(v))}" if is_int else f"{v:.1f}".replace(".", ",")
                full_str = f"{prefix}{num_str}{suffix}"
                sz_num = fit_text_size(full_str, 128, 520, 900, 48)
                sp = c.sp(f"{scene.id}_n_{full_str}", lambda s=full_str, z=sz_num: E.text_sprite(s, z, 900, E.RED))
                E.place(c.fr, sp, 360, 558, 1, 0, c.ex)

            gx0, gw = 105, 510
            if c.t >= T["num"]:
                E.place(c.fr, _bar_sprite(c, gw, 30, E.WHITE, r=14, key_prefix="bgbar"), gx0 + gw / 2, 740, 1, 0, c.ex)
                wd = max(28.0, gw * gauge_frac * E.ease_out_cubic(c.local(T["num"], 0.9)))
                E.place(c.fr, c.sp(f"{scene.id}_gf_{int(wd // 4)}", lambda w_=wd: E.card(max(w_, 30), 30, fill=E.GREEN, r=14, sh=0, ow=4, pad=10)), gx0 + wd / 2, 740, 1, 0, c.ex)

            if badge_text:
                def bd(d, img, x, y, w, h):
                    sz = fit_text_size(badge_text, 23, w - 24, 900, 14)
                    E.dtext(d, x + w / 2, y + h / 2 + 1, badge_text, sz, 900, E.INK)
                c.show(c.sp(f"{scene.id}_bd", lambda: E.card(240, 56, fill=E.GREEN, r=14, sh=6, fn=bd)), 515, 430, T["badge"], 0.45, rot=6, mode="elastic")

            if footer_text:
                sz_f = fit_text_size(footer_text, 22, 620, 700, 15)
                c.show(c.sp(f"{scene.id}_ft", lambda: E.text_sprite(footer_text, sz_f, 700, (110, 102, 88))), 360, 850, T["num"] + 0.3, 0.3, mode="slide")

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["card"], "pop_lo", 0.7), (T["badge"], "stamp", 0.8)]
        ev += [(T["num"] + i * 0.15, "tick", 0.7) for i in range(6)] + [(T["num"] + 0.9, "chime", 0.7)]
        return draw, ev

    if stype == "ranking_bars":
        rows = list(data.get("rows") or [])[:3]
        if not rows:
            rows = [{"label": "OPTION A", "value": 85, "unit": " %", "highlight": True}, {"label": "OPTION B", "value": 60, "unit": " %", "highlight": False}]
        badge_text = str(data.get("badge_text", "N°1"))[:10]
        base = PAD_IN + speech_start + 0.2
        step = min(0.75, span / max(len(rows) + 1, 2))
        t_rows = [min(dur - 1.2, base + i * step) for i in range(len(rows))]
        max_val = max([float(r.get("value", 100)) for r in rows] + [100.0])
        T = {"k": 0.1, "t1": 0.25, "r": t_rows, "badge": min(dur - 0.7, t_rows[0] + 1.1)}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=82, gap=86)
            X0, SW = 80, 560
            for i, row in enumerate(rows):
                lab = str(row.get("label", f"ITEM {i+1}"))
                val = float(row.get("value", 50))
                unit = str(row.get("unit", " %"))
                hl = bool(row.get("highlight", i == 0))
                col = E.RED if hl else E.GRAY
                tc = E.WHITE if hl else E.INK
                t0 = T["r"][i]
                y = 470 + i * 136
                sz_l = fit_text_size(lab, 24, 520, 800, 16)
                sp_l = c.sp(f"{scene.id}_rl{i}", lambda l=lab, z=sz_l: E.text_sprite(l, z, 800, E.INK))
                c.show(sp_l, X0 + sp_l.ax / E.S - 8, y, max(0.2, t0 - 0.15), 0.3, mode="slide")
                u = E.ease_in_out(c.local(t0, 1.0))
                if u > 0:
                    frac = E.clamp(val / max_val, 0.08, 1.0)
                    wd = max(34.0, SW * frac * u)
                    E.place(c.fr, _bar_sprite(c, wd, 58, col, key_prefix=f"rb{i}"), X0 + wd / 2, y + 60, 1, 0, c.ex)
                    if wd > 135:
                        v_cur = val * u
                        v_str = f"{int(round(v_cur))}" if abs(val - round(val)) < 1e-3 else f"{v_cur:.1f}".replace(".", ",")
                        txt = f"{v_str}{unit}"
                        E.place(c.fr, c.sp(f"{scene.id}_rv{i}_{txt}", lambda t=txt, cl=tc: E.text_sprite(t, 28, 900, cl)), X0 + wd - 64, y + 60, 1, 0, c.ex)

            if badge_text:
                def crown(d, img, x, y, w, h):
                    sz = fit_text_size(badge_text, 30, w - 16, 900, 18)
                    E.dtext(d, x + w / 2, y + h / 2 + 1, badge_text, sz, 900, E.INK)
                c.show(c.sp(f"{scene.id}_cr", lambda: E.card(120, 62, fill=E.YELLOW, r=16, sh=6, fn=crown)), 585, 452, T["badge"], 0.5, rot=8, mode="elastic")
            _confetti(c, T["badge"] - 0.05, 500, 560, 55, seed=7)
            _sparkle(c, T["badge"] + 0.1, 635, 500, 26)

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["r"][0], "riser", 0.6), (T["badge"], "chime", 0.8), (T["badge"], "impact", 0.6)]
        ev += [(t, "swipe", 0.6) for t in T["r"][1:]]
        return draw, ev

    if stype == "versus":
        lt = str(data.get("left_title", "AVANT"))
        lv = str(data.get("left_value", "10"))
        lu = str(data.get("left_unit", ""))
        rt = str(data.get("right_title", "APRÈS"))
        rv = str(data.get("right_value", "90"))
        ru = str(data.get("right_unit", ""))
        ft = str(data.get("footer_text", ""))
        T = {
            "k": 0.1,
            "t1": 0.25,
            "l": PAD_IN + speech_start + 0.15,
            "r": min(dur - 1.2, PAD_IN + speech_start + 0.60),
            "vs": min(dur - 0.9, t_mid),
        }

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=82, gap=86)

            def left_fn(d, img, x, y, w, h):
                sz_t = fit_text_size(lt, 24, w - 28, 900, 15)
                E.dtext(d, x + w / 2, y + 52, lt, sz_t, 900, E.WHITE)
                val_txt = f"{lv}{lu}"
                sz_v = fit_text_size(val_txt, 62, w - 28, 900, 26)
                E.dtext(d, x + w / 2, y + 185, val_txt, sz_v, 900, E.WHITE)

            def right_fn(d, img, x, y, w, h):
                sz_t = fit_text_size(rt, 24, w - 28, 900, 15)
                E.dtext(d, x + w / 2, y + 52, rt, sz_t, 900, E.INK)
                val_txt = f"{rv}{ru}"
                sz_v = fit_text_size(val_txt, 62, w - 28, 900, 26)
                E.dtext(d, x + w / 2, y + 185, val_txt, sz_v, 900, E.INK)

            c.show(c.sp(f"{scene.id}_l", lambda: E.card(280, 320, fill=E.RED, fn=left_fn)), 205, 615, T["l"], 0.5, rot=-3)
            c.show(c.sp(f"{scene.id}_r", lambda: E.card(280, 320, fill=E.WHITE, fn=right_fn)), 515, 615, T["r"], 0.5, rot=3)

            def vs_fn(d, img, x, y, w, h):
                E.dtext(d, x + w / 2, y + h / 2 + 1, "VS", 30, 900, E.INK)

            c.show(c.sp(f"{scene.id}_vs", lambda: E.card(78, 78, fill=E.YELLOW, r=39, sh=6, fn=vs_fn)), 360, 615, T["vs"], 0.45, mode="elastic")
            if ft:
                sz_f = fit_text_size(ft, 22, 620, 700, 15)
                c.show(c.sp(f"{scene.id}_ft", lambda: E.text_sprite(ft, sz_f, 700, (110, 102, 88))), 360, 825, T["vs"] + 0.35, 0.3, mode="slide")

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["l"], "pop_lo", 0.8), (T["r"], "pop_lo", 0.8), (T["vs"], "ding", 0.7), (T["vs"] + 0.5, "chime", 0.6)]
        return draw, ev

    if stype == "limitation":
        ct = str(data.get("card_title", "POINT DE VIGILANCE"))
        gl = str(data.get("good_label", "En théorie"))
        gv = str(data.get("good_value", "Rapide"))
        bl = str(data.get("bad_label", "En pratique"))
        bv = str(data.get("bad_value", "Risque réel"))
        badge = str(data.get("badge_text", "ATTENTION"))[:14]
        mlab = str(data.get("mascot_label", "!"))[:3]
        T = {
            "k": 0.1,
            "t1": 0.25,
            "card": 0.70,
            "r1": PAD_IN + speech_start + 0.35,
            "r2": min(dur - 1.1, PAD_IN + speech_start + 0.95),
            "bad": min(dur - 0.9, PAD_IN + speech_start + 1.25),
            "mas": min(dur - 0.9, PAD_IN + speech_start + 0.85),
        }

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=78, gap=84)

            def fn(d, img, x, y, w, h):
                sz = fit_text_size(ct, 25, w - 40, 900, 16)
                E.dtext(d, x + w / 2, y + 44, ct, sz, 900, E.INK)

            c.show(c.sp(f"{scene.id}_c", lambda: E.card(590, 270, fn=fn)), 360, 540, T["card"], 0.5, mode="slide")

            def r1(d, img, x, y, w, h):
                sz1 = fit_text_size(gl, 24, 310, 800, 15)
                sz2 = fit_text_size(gv, 26, 175, 900, 16)
                E.dtext(d, x + 22, y + h / 2, gl, sz1, 800, E.INK, "lm")
                E.dtext(d, x + w - 22, y + h / 2, gv, sz2, 900, E.INK, "rm")

            def r2(d, img, x, y, w, h):
                sz1 = fit_text_size(bl, 24, 310, 800, 15)
                sz2 = fit_text_size(bv, 26, 175, 900, 16)
                E.dtext(d, x + 22, y + h / 2, bl, sz1, 800, E.WHITE, "lm")
                E.dtext(d, x + w - 22, y + h / 2, bv, sz2, 900, E.WHITE, "rm")

            c.show(c.sp(f"{scene.id}_r1", lambda: E.card(520, 66, fill=E.GREEN, r=14, sh=5, fn=r1)), 360, 538, T["r1"], 0.4, mode="slide")
            c.show(c.sp(f"{scene.id}_r2", lambda: E.card(520, 66, fill=E.RED, r=14, sh=5, fn=r2)), 360, 626, T["r2"], 0.4, mode="slide")

            def bd(d, img, x, y, w, h):
                sz = fit_text_size(badge, 26, w - 18, 900, 14)
                E.dtext(d, x + w / 2, y + h / 2 + 1, badge, sz, 900, E.WHITE)

            shake = math.sin((c.t - T["bad"]) * 40) * 5 * E.clamp(1 - (c.t - T["bad"]) / 0.6) if c.t > T["bad"] else 0.0
            c.show(c.sp(f"{scene.id}_bad", lambda: E.card(185, 58, fill=E.INK, r=14, sh=6, fn=bd)), 595 + shake, 405, T["bad"], 0.45, rot=8, mode="elastic")
            c.show(c.sp(f"{scene.id}_mas", lambda: _mas("worry", 230, mlab)), 560, 795, T["mas"], 0.5, mode="elastic", bob=3)

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["card"], "swipe", 0.5), (T["r1"], "tick", 0.9), (T["r2"], "tick", 0.9), (T["bad"], "fail", 0.9), (T["bad"], "stamp", 0.7)]
        return draw, ev

    if stype == "callout":
        l1 = str(data.get("line1", "Passe à l'action"))
        l2 = str(data.get("line2", "dès aujourd'hui !"))
        expr = str(data.get("mascot_expr", "wink"))
        mlab = str(data.get("mascot_label", "IA"))[:3]
        T = {"k": 0.1, "t1": 0.25, "b": 0.70, "m": min(dur - 0.9, PAD_IN + speech_start + 0.65)}

        def draw(c: Ctx) -> None:
            _draw_kicker(c, scene.kicker, T["k"])
            _draw_title(c, scene.title_lines, T["t1"], y0=232, size=80, gap=86)

            def fn(d, img, x, y, w, h):
                sz1 = fit_text_size(l1, 32, w - 48, 800, 18)
                sz2 = fit_text_size(l2, 32, w - 48, 800, 18)
                E.dtext(d, x + w / 2, y + h / 2 - 26, l1, sz1, 800, E.INK)
                E.dtext(d, x + w / 2, y + h / 2 + 26, l2, sz2, 800, E.INK)

            c.show(c.sp(f"{scene.id}_b", lambda: E.card(530, 172, fill=E.GREEN, r=26, fn=fn)), 380, 565, T["b"], 0.5, mode="elastic")

            def glass():
                im = E.canvas(140, 140)
                d = ImageDraw.Draw(im)
                d.line([(78 * E.S, 78 * E.S), (118 * E.S, 118 * E.S)], fill=E.INK, width=16 * E.S)
                d.ellipse([22 * E.S, 22 * E.S, 88 * E.S, 88 * E.S], fill=(255, 255, 255, 200), outline=E.INK, width=9 * E.S)
                return E.finish(im, 70, 70)

            c.show(c.sp("glass_shared", glass), 600, 500, T["m"], 0.5, rot=-15, mode="elastic", bob=4)
            c.show(c.sp(f"{scene.id}_m", lambda: _mas(expr, 245, mlab)), 175, 790, T["m"], 0.5, mode="elastic", bob=4)

        ev = [(T["k"], "whoosh", 0.5), (T["t1"], "pop", 0.7), (T["b"], "pop", 0.8), (T["m"], "ding", 0.7)]
        return draw, ev

    # Default / outro
    l1 = str(data.get("line1", "ACTU TECH")).upper()
    l2 = str(data.get("line2", "IA & CYBERSÉCURITÉ")).upper()
    tagline = str(data.get("tagline", "Veille IA, Cyber & Concepts Tech"))
    cta = str(data.get("cta", "S'ABONNER")).upper()
    mlab = str(data.get("mascot_label", "IA"))[:3]
    T = {"t1": 0.30, "t2": 0.55, "tag": 1.15, "btn": min(dur - 1.1, 1.55), "mas": 0.85}

    def draw_outro(c: Ctx) -> None:
        sz1 = fit_line([(l1, E.WHITE)], 114, 620)
        sz2 = fit_line([(l2, E.WHITE)], 78, 640)
        c.show(c.sp("out_d1", lambda: E.multi_text([(l1, E.WHITE)], sz1, 900)), 360, 245, T["t1"], 0.5)
        c.show(c.sp("out_d2", lambda: E.multi_text([(l2, E.WHITE)], sz2, 900)), 360, 355, T["t2"], 0.5)

        def tg(d, img, x, y, w, h):
            sz = fit_text_size(tagline, 25, w - 36, 800, 15)
            E.dtext(d, x + w / 2, y + h / 2 + 1, tagline, sz, 800, E.INK)

        c.show(c.sp("out_tg", lambda: E.card(540, 66, fill=E.WHITE, r=18, sh=7, fn=tg)), 360, 472, T["tag"], 0.45, mode="slide")

        def bt(d, img, x, y, w, h):
            sz = fit_text_size(cta, 32, w - 32, 900, 18)
            E.dtext(d, x + w / 2, y + h / 2 + 1, cta, sz, 900, E.WHITE)

        pulse = 1.0 + 0.05 * math.sin((c.t - T["btn"]) * 7) if c.t > T["btn"] else 1.0
        c.show(c.sp("out_bt", lambda: E.card(310, 78, fill=E.INK, r=39, sh=0, ow=0, fn=bt)), 360, 585, T["btn"], 0.45, scale=pulse, mode="elastic")
        c.show(c.sp("out_mas", lambda: _mas("happy", 390, mlab)), 360, 875, T["mas"], 0.6, mode="elastic", bob=5)
        _confetti(c, 0.30, 360, 700, 60, seed=11, spread=(-130, -50), speed=(500, 1000))

    ev = [(T["t1"], "impact", 0.9), (T["t2"], "pop", 0.8), (T["tag"], "swipe", 0.6), (T["btn"], "coin", 0.8), (T["mas"], "pop_lo", 0.8), (0.30, "chime", 0.8)]
    return draw_outro, ev


# ---------- Sound FX & Music Synthesis (from video-explicatif-tiktok) ----------

def _tarr(d: float) -> np.ndarray:
    return np.arange(int(d * SR)) / SR


def _sine_sweep(f0: float, f1: float, d: float, decay: float) -> np.ndarray:
    t = _tarr(d)
    f = f0 * (f1 / f0) ** (t / d)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * decay)


def _tone(f: float, d: float, decay: float, harm=((1, 1.0), (2.76, 0.35), (5.4, 0.12))) -> np.ndarray:
    t = _tarr(d)
    return sum(a * np.sin(2 * np.pi * f * h * t) for h, a in harm) * np.exp(-t * decay)


def _lp(x: np.ndarray, fc: float) -> np.ndarray:
    b, a = ss.butter(2, fc / (SR / 2), "low")
    return ss.lfilter(b, a, x)


def _hp(x: np.ndarray, fc: float) -> np.ndarray:
    b, a = ss.butter(2, fc / (SR / 2), "high")
    return ss.lfilter(b, a, x)


def _bp(x: np.ndarray, f0: float, f1: float) -> np.ndarray:
    b, a = ss.butter(2, [f0 / (SR / 2), f1 / (SR / 2)], "band")
    return ss.lfilter(b, a, x)


def _norm(x: np.ndarray, peak: float = 0.8) -> np.ndarray:
    return x / (np.abs(x).max() + 1e-9) * peak


def _swept_noise(rng: np.random.Generator, d: float, f0: float, f1: float, amp_shape) -> np.ndarray:
    n = rng.standard_normal(int(d * SR))
    out = np.zeros_like(n)
    y = 0.0
    z = 0.0
    fc = np.geomspace(f0, f1, len(n))
    a = 1.0 - np.exp(-2 * np.pi * fc / SR)
    for i in range(len(n)):
        y += a[i] * (n[i] - y)
        z += a[i] * (y - z)
        out[i] = y - z
    out = out / (np.abs(out).max() + 1e-9)
    t = np.linspace(0, 1, len(n))
    return out * amp_shape(t)


def _build_sfx_cache() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(7)
    noise = lambda d: rng.standard_normal(int(d * SR))

    def s_pop():
        return _norm(_sine_sweep(380, 900, 0.11, 28) + 0.3 * _hp(noise(0.11), 3000) * np.exp(-_tarr(0.11) * 80))

    def s_pop_lo():
        return _norm(_sine_sweep(170, 430, 0.16, 20) + 0.2 * _lp(noise(0.16), 900) * np.exp(-_tarr(0.16) * 40))

    def s_tick():
        t = _tarr(0.07)
        return _norm(_hp(noise(0.07), 2500) * np.exp(-t * 90) * 0.8 + np.sin(2 * np.pi * 1900 * t) * np.exp(-t * 70) * 0.6)

    def s_whoosh():
        return _norm(_swept_noise(rng, 0.42, 350, 3800, lambda t: np.sin(np.pi * t) ** 1.5)) * 0.9

    def s_swipe():
        return _norm(_swept_noise(rng, 0.22, 500, 3500, lambda t: np.sin(np.pi * t))) * 0.8

    def s_ding():
        a = _tone(1318, 0.9, 5.5)
        b = _tone(1976, 0.6, 7.0, ((1, 1),))
        a[: len(b)] += 0.5 * b
        return _norm(a)

    def s_chime():
        out = np.zeros(int(1.3 * SR))
        for i, f in enumerate((1047, 1319, 1568, 2093)):
            s = _tone(f, 0.8, 5, ((1, 1), (2.0, 0.25), (3.0, 0.1)))
            o = int(i * 0.075 * SR)
            out[o : o + len(s)] += s[: len(out) - o]
        return _norm(out)

    def s_coin():
        out = np.zeros(int(0.9 * SR))
        a = _tone(988, 0.12, 18, ((1, 1), (2, 0.4), (3, 0.2)))
        b = _tone(1319, 0.6, 6, ((1, 1), (2, 0.4), (3, 0.2)))
        out[: len(a)] += a
        o = int(0.085 * SR)
        out[o : o + len(b)] += b
        return _norm(out)

    def s_impact():
        t = _tarr(0.7)
        return _norm(_sine_sweep(95, 38, 0.7, 5) + 0.35 * _lp(noise(0.7), 400) * np.exp(-t * 9) + 0.12 * _hp(noise(0.7), 4000) * np.exp(-t * 25), 0.95)

    def s_stamp():
        t = _tarr(0.35)
        return _norm(_sine_sweep(210, 60, 0.35, 12) + 0.5 * _lp(noise(0.35), 1500) * np.exp(-t * 30) + 0.2 * _hp(noise(0.35), 3500) * np.exp(-t * 60), 0.9)

    def s_riser():
        d = 1.3
        r = _swept_noise(rng, d, 250, 6000, lambda t: t**1.6)
        s = _sine_sweep(220, 1400, d, 0.0) * np.linspace(0, 1, int(d * SR)) ** 2 * 0.35
        x = r + s * 0.6
        fade = np.ones(len(x))
        fade[-int(0.04 * SR) :] = np.linspace(1, 0, int(0.04 * SR))
        return _norm(x * fade, 0.7)

    def s_fail():
        out = np.zeros(int(0.7 * SR))
        for i, f in enumerate((311, 261, 208)):
            t = _tarr(0.22)
            w = ss.sawtooth(2 * np.pi * f * t) * np.exp(-t * 7)
            w = _lp(w, 1400)
            o = int(i * 0.17 * SR)
            out[o : o + len(w)] += w[: len(out) - o]
        return _norm(out, 0.8)

    def s_sparkle():
        out = np.zeros(int(0.9 * SR))
        for i in range(6):
            f = rng.choice([2093, 2637, 3136, 3520, 4186])
            s = _tone(float(f), 0.25, 14, ((1, 1), (2, 0.3)))
            o = int(i * 0.09 * SR + rng.random() * 0.02 * SR)
            out[o : o + len(s)] += s[: len(out) - o] * 0.5
        return _norm(out, 0.6)

    return {
        "pop": s_pop(),
        "pop_lo": s_pop_lo(),
        "tick": s_tick(),
        "whoosh": s_whoosh(),
        "swipe": s_swipe(),
        "ding": s_ding(),
        "chime": s_chime(),
        "coin": s_coin(),
        "impact": s_impact(),
        "stamp": s_stamp(),
        "riser": s_riser(),
        "fail": s_fail(),
        "sparkle": s_sparkle(),
    }


def mix_audio(
    timeline: list[dict[str, Any]],
    scene_events: dict[str, list[tuple[float, str, float]]],
    total_dur: float,
    work_dir: pathlib.Path,
) -> pathlib.Path:
    """Mix TTS voice tracks, synthesized SFX, and 100 bpm sidechained backing track."""
    audio_dir = work_dir / "audio"
    total = total_dur + 1.0
    n_samples = int(total * SR)
    voice = np.zeros(n_samples, dtype=np.float64)
    fx = np.zeros(n_samples, dtype=np.float64)
    music = np.zeros(n_samples, dtype=np.float64)

    for sc in timeline:
        _, x = wf.read(str(audio_dir / f"{sc['id']}.wav"))
        xf = x.astype(np.float32) / 32767.0
        o = int((sc["start"] + sc["vt"]) * SR)
        if o < n_samples:
            voice[o : o + len(xf)] += xf[: n_samples - o]

    sfx_cache = _build_sfx_cache()
    for sc in timeline:
        for t, name, gain in scene_events.get(sc["id"], []):
            if name not in sfx_cache:
                continue
            sx = sfx_cache[name] * gain
            o = int((sc["start"] + t) * SR)
            if 0 <= o < n_samples:
                fx[o : o + len(sx)] += sx[: n_samples - o]

    rng = np.random.default_rng(17)
    bpm = 100
    beat = 60.0 / bpm
    note_f = lambda m: 440.0 * 2.0 ** ((m - 69) / 12.0)
    prog = [(57, [57, 60, 64]), (53, [53, 57, 60]), (48, [48, 52, 55]), (55, [55, 59, 62])]
    kick = _sine_sweep(130, 48, 0.2, 14) * 0.9
    hat = _hp(rng.standard_normal(int(0.05 * SR)), 7000) * np.exp(-_tarr(0.05) * 80) * 0.25
    clap = _bp(rng.standard_normal(int(0.12 * SR)), 1200, 4500) * np.exp(-_tarr(0.12) * 35) * 0.4

    nbeats = int(total / beat) + 8
    for b in range(nbeats):
        o = int(b * beat * SR)
        if o >= n_samples:
            break
        bar = b // 4
        chord = prog[(bar // 2) % 4]
        pos = b % 4

        def put(sig: np.ndarray, gain: float = 1.0, off: float = 0.0) -> None:
            oo = o + int(off * SR)
            if 0 <= oo < n_samples:
                music[oo : oo + len(sig)] += sig[: n_samples - oo] * gain

        if pos in (0, 2):
            put(kick, 0.8)
        if pos in (1, 3):
            put(clap, 0.5)
        put(hat, 0.8, 0.0)
        put(hat, 0.5, beat / 2)

        t_bass = _tarr(beat * 0.9)
        fb = note_f(chord[0] - 12)
        put(np.sin(2 * np.pi * fb * t_bass) * np.exp(-t_bass * 2.5) * 0.55, 1.0)

        for k_arp, off in enumerate((0.0, beat / 2)):
            m = chord[1][(b * 2 + k_arp) % 3] + 12
            t2 = _tarr(0.3)
            put((ss.sawtooth(2 * np.pi * note_f(m) * t2) * 0.5) * np.exp(-t2 * 9) * 0.18, 1.0, off)

        if pos == 0 and bar % 2 == 0:
            d_pad = beat * 8
            t3 = _tarr(d_pad)
            env_pad = np.minimum(t3 / 0.8, 1.0) * np.minimum((d_pad - t3) / 1.0, 1.0)
            pad_sig = sum(np.sin(2 * np.pi * note_f(m) * t3) + 0.3 * np.sin(4 * np.pi * note_f(m) * t3) for m in chord[1]) / 3.0
            put(pad_sig * env_pad * 0.28, 1.0)

    music = _lp(music, 9000)
    win = int(0.12 * SR)
    env = np.convolve(np.abs(voice), np.ones(win) / win, mode="same")
    env = np.minimum(env / 0.15, 1.0)
    music *= 1.0 - 0.55 * env

    fade = np.ones(n_samples)
    f_in = min(int(1.0 * SR), n_samples)
    f_out = min(int(2.0 * SR), n_samples)
    fade[:f_in] = np.linspace(0, 1, f_in)
    fade[-f_out:] = np.linspace(1, 0, f_out)
    music *= fade

    mix = voice * 1.0 + fx * 0.42 + music * 0.16
    mix = np.tanh(mix * 1.25) / np.tanh(1.25)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.93
    st = np.stack([mix, mix], axis=1)
    mix_path = work_dir / "mix.wav"
    wf.write(str(mix_path), SR, (np.clip(st, -1.0, 1.0) * 32767).astype(np.int16))
    return mix_path


# ---------- Main Render Entrypoint ----------

def _make_bg(base: tuple[int, int, int], line: tuple[int, int, int]) -> np.ndarray:
    fr = np.zeros((E.FH, E.FW, 3), np.uint8)
    fr[:] = base
    step = 36 * E.S
    fr[::step, :] = line
    fr[:, ::step] = line
    fr[1::step, :] = line
    fr[:, 1::step] = line
    return fr


def _find_ffmpeg() -> str:
    return shutil.which("ffmpeg") or r"C:\Users\HOUNDJO\.gemini\antigravity\bin\ffmpeg.exe"


def _find_ffprobe() -> str:
    return shutil.which("ffprobe") or r"C:\Users\HOUNDJO\.gemini\antigravity\bin\ffprobe.exe"


def render_video(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    work_dir: pathlib.Path,
    output_mp4: pathlib.Path,
    tts_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Full end-to-end TTS, animation rendering, audio mixing, and MP4 encoding."""
    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    t_start = time.time()
    info = synthesize_tts(storyboard, work_dir, brand=brand, tts_dir=tts_dir)
    engines = {str(v.get("engine", "piper")) for v in info.values()}
    edge_voice = (os.environ.get("EDGE_TTS_VOICE") or brand.get("tts", {}).get("edge_voice") or "fr-FR-RemyMultilingualNeural").strip()
    if engines == {"edge"}:
        tts_engine_label = f"edge-tts ({edge_voice})"
    elif engines == {"piper"}:
        tts_engine_label = "piper (fallback)"
    else:
        tts_engine_label = "mix (edge+piper)"

    timeline: list[dict[str, Any]] = []
    cur_t = 0.0
    for scene in storyboard.scenes:
        dur = info[scene.id]["dur"] + PAD_IN + PAD_OUT
        timeline.append(
            {
                "id": scene.id,
                "start": cur_t,
                "D": dur,
                "tts": scene.tts,
                "disp": scene.display,
                "vt": PAD_IN,
                "scene": scene,
            }
        )
        cur_t += dur
    total_dur = cur_t

    scene_chunks: dict[str, list[tuple[str, float]]] = {}
    scene_draw: dict[str, Any] = {}
    scene_events: dict[str, list[tuple[float, str, float]]] = {}

    for entry in timeline:
        sid = entry["id"]
        words = compute_word_timings(entry, info)
        scene_chunks[sid] = compute_caption_chunks(words)
        draw_fn, ev = _render_and_events_for_scene(
            entry["scene"],
            entry["D"],
            info[sid]["speech_start"],
            info[sid]["speech_end"],
        )
        scene_draw[sid] = draw_fn
        scene_events[sid] = ev

    mix_path = mix_audio(timeline, scene_events, total_dur, work_dir)

    bg_cream = _make_bg(E.BG, E.GRID)
    bg_red = _make_bg(E.RED, (208, 48, 30))
    chip_text = str(brand.get("top_chip", "ACTU TECH • IA & CYBER"))
    sprite_cache: dict[str, E.Sprite] = {}
    chip_sp = E.text_sprite(chip_text, 17, 800, (128, 118, 100))
    chip_cx = int(chip_sp.ax / E.S) + 26

    def frame_at(gt: float) -> np.ndarray:
        sc = timeline[-1]
        for cand in timeline:
            if cand["start"] <= gt < cand["start"] + cand["D"]:
                sc = cand
                break
        t = gt - sc["start"]
        sid = sc["id"]
        is_outro = sc["scene"].type == "outro"
        fr = (bg_red if is_outro else bg_cream).copy()
        ctx = Ctx(fr, t, sc["D"], sid, sprite_cache)
        scene_draw[sid](ctx)
        _draw_caption(ctx, scene_chunks[sid], is_outro)
        if not is_outro:
            E.place(fr, chip_sp, chip_cx, 58, 1, 0, 0.9)
        return cv2.resize(fr, (E.W, E.H), interpolation=cv2.INTER_AREA)

    # Save 4-panel preview contact sheet for quick visual verification
    sheet_indices = sorted({0, min(2, len(timeline) - 1), min(len(timeline) // 2, len(timeline) - 1), len(timeline) - 1})
    sheet_imgs = []
    for idx in sheet_indices:
        sc = timeline[idx]
        gt = sc["start"] + min(sc["D"] - 0.3, sc["D"] * 0.78)
        sheet_imgs.append(cv2.resize(frame_at(gt), (360, 640), interpolation=cv2.INTER_AREA))
    if sheet_imgs:
        sheet_path = output_mp4.parent / "preview_sheet.png"
        cv2.imwrite(str(sheet_path), np.hstack(sheet_imgs)[:, :, ::-1])

    ffmpeg_bin = _find_ffmpeg()
    silent_mp4 = work_dir / "silent.mp4"
    n_frames = int(total_dur * E.FPS)
    proc = subprocess.Popen(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{E.W}x{E.H}",
            "-r",
            str(E.FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(silent_mp4),
        ],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    for k in range(n_frames):
        proc.stdin.write(frame_at(k / E.FPS).tobytes())
        if k % 150 == 0:
            print(f"[render] frame {k}/{n_frames} ({round(time.time() - t_start, 1)}s)", flush=True)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg silent encode failed with code {rc}")

    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-i",
            str(silent_mp4),
            "-i",
            str(mix_path),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ],
        check=True,
    )

    ffprobe_bin = _find_ffprobe()
    probe = subprocess.run(
        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration,size", "-of", "json", str(output_mp4)],
        capture_output=True,
        text=True,
        check=True,
    )
    fmt_info = json.loads(probe.stdout).get("format", {})
    return {
        "duration_sec": round(float(fmt_info.get("duration", total_dur)), 2),
        "size_mb": round(int(fmt_info.get("size", output_mp4.stat().st_size)) / (1024 * 1024), 2),
        "frames": n_frames,
        "elapsed_sec": round(time.time() - t_start, 1),
        "tts_engine": tts_engine_label,
    }
