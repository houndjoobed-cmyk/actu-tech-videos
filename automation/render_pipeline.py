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
from typing import Any, Callable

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
PAD_IN = 0.04
PAD_OUT = 0.06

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


def _moving_rms(x: np.ndarray, win: int) -> np.ndarray:
    """O(N) centered moving RMS (replaces slow O(N*M) np.convolve on large audio buffers)."""
    w = max(1, int(win))
    sq = np.asarray(x, dtype=np.float64) ** 2
    try:
        from scipy.ndimage import uniform_filter1d

        mean_sq = uniform_filter1d(sq, size=w, mode="constant", cval=0.0)
    except Exception:
        cs = np.concatenate(([0.0], np.cumsum(sq, dtype=np.float64)))
        n = len(sq)
        half = w // 2
        idx_r = np.minimum(n, np.arange(n) + (w - half))
        idx_l = np.maximum(0, np.arange(n) - half)
        mean_sq = (cs[idx_r] - cs[idx_l]) / float(w)
    return np.sqrt(np.maximum(0.0, mean_sq) + 1e-12)


def _tighten_speech_audio(
    x: np.ndarray,
    max_pause: float = 0.12,
    target_pause: float = 0.07,
) -> tuple[np.ndarray, float, float, Callable[[float], float]]:
    """Polish voice (HPF + gentle leveling), trim leading/trailing silence, and compress dead pauses."""
    x = x.astype(np.float32, copy=True)
    if len(x) < int(0.05 * SR):
        return x, 0.01, max(0.05, len(x) / SR - 0.01), (lambda t: max(0.0, t))

    try:
        sos = ss.butter(2, 85.0, btype="highpass", fs=SR, output="sos")
        x = ss.sosfiltfilt(sos, x).astype(np.float32)
    except Exception:
        pass

    peak = float(np.abs(x).max())
    if peak > 1e-6:
        x = x / peak * 0.92
    x = (np.tanh(x * 1.30) / math.tanh(1.30)).astype(np.float32)
    peak = float(np.abs(x).max())
    if peak > 1e-6:
        x = x / peak * 0.90

    win = max(1, int(0.020 * SR))
    rms = _moving_rms(x, win).astype(np.float32)
    thresh = max(0.012, 0.022 * float(rms.max()))
    active = rms > thresh
    active_idx = np.where(active)[0]
    if len(active_idx) == 0:
        return x, 0.02, max(0.15, len(x) / SR - 0.02), (lambda t: max(0.0, t))

    lead_pad = int(0.014 * SR)
    trail_pad = int(0.022 * SR)
    s_lead = max(0, int(active_idx[0]) - lead_pad)
    e_trail = min(len(x), int(active_idx[-1]) + trail_pad)

    max_p_samp = max(int(0.05 * SR), int(max_pause * SR))
    tgt_p_samp = max(int(0.02 * SR), min(max_p_samp - 1, int(target_pause * SR)))
    half_p = tgt_p_samp // 2

    # Identify internal silent gaps > max_pause inside [s_lead, e_trail]
    cuts: list[tuple[int, int]] = []
    in_gap = False
    gap_start = 0
    for i in range(s_lead, e_trail):
        if not active[i]:
            if not in_gap:
                in_gap = True
                gap_start = i
        else:
            if in_gap:
                if (i - gap_start) > max_p_samp:
                    c0 = gap_start + half_p
                    c1 = i - (tgt_p_samp - half_p)
                    if c1 > c0 + int(0.015 * SR):
                        cuts.append((c0, c1))
                in_gap = False

    # Build kept sample intervals [(orig_a, orig_b, new_a), ...]
    segments: list[tuple[int, int, int]] = []
    chunks: list[np.ndarray] = []
    cur = s_lead
    new_pos = 0
    xf_len = int(0.010 * SR)
    for c0, c1 in cuts:
        if c0 > cur:
            seg = x[cur:c0].copy()
            if len(chunks) > 0 and len(seg) > xf_len:
                seg[:xf_len] *= np.linspace(0.0, 1.0, xf_len, dtype=np.float32)
            if len(seg) > xf_len:
                seg[-xf_len:] *= np.linspace(1.0, 0.0, xf_len, dtype=np.float32)
            segments.append((cur, c0, new_pos))
            chunks.append(seg)
            new_pos += len(seg)
        cur = c1

    if e_trail > cur:
        seg = x[cur:e_trail].copy()
        if len(chunks) > 0 and len(seg) > xf_len:
            seg[:xf_len] *= np.linspace(0.0, 1.0, xf_len, dtype=np.float32)
        segments.append((cur, e_trail, new_pos))
        chunks.append(seg)
        new_pos += len(seg)

    if not chunks:
        return x, 0.01, max(0.15, len(x) / SR - 0.01), (lambda t: max(0.0, t))

    out = np.concatenate(chunks).astype(np.float32)
    edge_f = min(int(0.008 * SR), len(out) // 4)
    if edge_f > 2:
        out[:edge_f] *= np.linspace(0.0, 1.0, edge_f, dtype=np.float32)
        out[-edge_f:] *= np.linspace(1.0, 0.0, edge_f, dtype=np.float32)

    dur = float(len(out) / SR)
    seg_times = [(a / SR, b / SR, na / SR) for a, b, na in segments]

    def remap_t(orig_sec: float) -> float:
        for oa, ob, na in seg_times:
            if orig_sec <= oa:
                return max(0.0, na)
            if orig_sec <= ob:
                return min(dur, na + (orig_sec - oa))
        last_oa, last_ob, last_na = seg_times[-1]
        return min(dur, last_na + (last_ob - last_oa))

    return out, 0.012, max(0.05, dur - 0.015), remap_t


def _synthesize_edge_scene(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    wav_out: pathlib.Path,
    ffmpeg_bin: str,
    max_pause: float = 0.12,
    target_pause: float = 0.07,
) -> tuple[float, float, float, list[tuple[str, float, float]]]:
    """Synthesize one scene with Microsoft Edge TTS, trim dead gaps, and capture WordBoundary timings."""
    import edge_tts

    mp3_tmp = wav_out.with_suffix(".tmp.mp3")

    async def _run(use_wb: bool = True) -> list[tuple[str, float, float]]:
        bounds_raw: list[tuple[str, float, float]] = []
        kwargs: dict[str, Any] = {"voice": voice, "rate": rate, "pitch": pitch}
        if use_wb:
            kwargs["boundary"] = "WordBoundary"
        comm = edge_tts.Communicate(text, **kwargs)
        with open(mp3_tmp, "wb") as fh:
            async for chunk in comm.stream():
                ctype = chunk.get("type")
                if ctype == "audio" and chunk.get("data"):
                    fh.write(chunk["data"])
                elif ctype == "WordBoundary":
                    wtxt = str(chunk.get("text") or "").strip()
                    if wtxt:
                        off = float(chunk.get("offset", 0)) / 1e7
                        dur_w = float(chunk.get("duration", 0)) / 1e7
                        bounds_raw.append((wtxt, off, off + max(0.04, dur_w)))
        return bounds_raw

    last_err: Exception | None = None
    raw_bounds: list[tuple[str, float, float]] = []
    for attempt in range(2):
        try:
            try:
                raw_bounds = asyncio.run(asyncio.wait_for(_run(use_wb=True), timeout=45.0))
            except TypeError:
                raw_bounds = asyncio.run(asyncio.wait_for(_run(use_wb=False), timeout=45.0))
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
    x, s0, s1, remap_t = _tighten_speech_audio(x, max_pause=max_pause, target_pause=target_pause)
    remapped_bounds: list[tuple[str, float, float]] = []
    for wtxt, ba, bb in raw_bounds:
        na = remap_t(ba)
        nb = max(na + 0.04, remap_t(bb))
        remapped_bounds.append((wtxt, round(na, 4), round(nb, 4)))
    wf.write(str(wav_out), SR, (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16))
    return float(len(x) / SR), s0, s1, remapped_bounds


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


def _phonetize_for_edge(text: str) -> str:
    """Fix French Edge TTS pronunciation for tech/cyber acronyms & English loanwords (audio only)."""
    out = text

    def _cve_repl(m: re.Match[str]) -> str:
        year = m.group(1)
        num = m.group(2)
        if len(num) >= 5:
            mid = len(num) - 3
            num_spoken = f"{num[:mid]} {num[mid:]}"
        else:
            num_spoken = num
        return f"C V E {year}, {num_spoken}"

    out = re.sub(r"\bCVE[-\s](\d{4})[-\s](\d+)\b", _cve_repl, out, flags=re.IGNORECASE)
    out = out.replace(" & ", " et ")

    replacements: list[tuple[re.Pattern[str], str]] = [
        (re.compile(r"\borjson\b", re.IGNORECASE), "O R Ji-sonne"),
        (re.compile(r"\bJSON\b", re.IGNORECASE), "Ji-sonne"),
        (re.compile(r"\bYAML\b", re.IGNORECASE), "Yamèle"),
        (re.compile(r"\bOAuth\b", re.IGNORECASE), "O-Othe"),
        (re.compile(r"\bJWT\b"), "J W T"),
        (re.compile(r"\bMFA\b"), "M F A"),
        (re.compile(r"\bTrail of Bits\b", re.IGNORECASE), "Trèïle of Bits"),
        (re.compile(r"\bcybersécurité\b", re.IGNORECASE), "sibère-sécurité"),
        (re.compile(r"\bcyberattaques?\b", re.IGNORECASE), "sibère-attaque"),
        (re.compile(r"\bcyber\b", re.IGNORECASE), "sibère"),
        (re.compile(r"\bGitHub\b", re.IGNORECASE), "Guite-Heub"),
        (re.compile(r"\bGitLab\b", re.IGNORECASE), "Guite-Lab"),
        (re.compile(r"\bBitbucket\b", re.IGNORECASE), "Bite-beukète"),
        (re.compile(r"\bGit\b", re.IGNORECASE), "Guite"),
        (re.compile(r"\bCommits?\b", re.IGNORECASE), "Commite"),
        (re.compile(r"\bREADME\b", re.IGNORECASE), "Ridmi"),
        (re.compile(r"\bPull Requests?\b", re.IGNORECASE), "Poul Récoueste"),
        (re.compile(r"\bout-of-band\b", re.IGNORECASE), "aoute of bande"),
        (re.compile(r"\bIIS\b"), "I I S"),
        (re.compile(r"\bAPI\b"), "A P I"),
        (re.compile(r"\bRCE\b"), "R C E"),
        (re.compile(r"\bCVSS\b"), "C V S S"),
        (re.compile(r"\b2FA\b", re.IGNORECASE), "double authentification"),
        (re.compile(r"\bCLI\b"), "C L I"),
        (re.compile(r"\bLLM\b"), "L L M"),
        (re.compile(r"\bSQL\b"), "S Q L"),
        (re.compile(r"\bSSH\b"), "S S H"),
        (re.compile(r"\bVPN\b"), "V P N"),
        (re.compile(r"\bDNS\b"), "D N S"),
        (re.compile(r"\bTLS\b"), "T L S"),
        (re.compile(r"\bSSL\b"), "S S L"),
        (re.compile(r"\bGPU\b"), "G P U"),
        (re.compile(r"\bCPU\b"), "C P U"),
        (re.compile(r"\bSDK\b"), "S D K"),
        (re.compile(r"\bMCP\b"), "M C P"),
        (re.compile(r"\bDocker\b", re.IGNORECASE), "Dokère"),
        (re.compile(r"\bKubernetes\b", re.IGNORECASE), "Koubèrnétèsse"),
        (re.compile(r"\bVercel\b", re.IGNORECASE), "Vèrcèle"),
        (re.compile(r"\bAnthropic\b", re.IGNORECASE), "Antropike"),
        (re.compile(r"\bOpenAI\b", re.IGNORECASE), "Opène É Aïe"),
        (re.compile(r"\bChatGPT\b", re.IGNORECASE), "Tchatte G P T"),
        (re.compile(r"\bDevOps\b", re.IGNORECASE), "Dévopse"),
        (re.compile(r"\bSaaS\b", re.IGNORECASE), "Sasse"),
        (re.compile(r"\bRAG\b"), "Rague"),
        (re.compile(r"\bphishing\b", re.IGNORECASE), "fichingue"),
        (re.compile(r"\bransomware\b", re.IGNORECASE), "ransomouère"),
        (re.compile(r"\btokens?\b", re.IGNORECASE), "tokène"),
        (re.compile(r"\bprompts?\b", re.IGNORECASE), "promte"),
        (re.compile(r"\bbenchmarks?\b", re.IGNORECASE), "bèntchemark"),
        (re.compile(r"\bframeworks?\b", re.IGNORECASE), "fréme-oueurke"),
    ]
    for pat, repl in replacements:
        out = pat.sub(repl, out)
    return out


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
    max_pause: float = 0.12,
    target_pause: float = 0.07,
) -> tuple[float, float, float]:
    """Synthesize one scene with local Piper TTS (offline fallback)."""
    parts: list[np.ndarray] = []
    sr = 22050
    for chunk in voice.synthesize(text, syn_config=syn):
        arr = chunk.audio_float_array.astype(np.float32)
        sr = chunk.sample_rate
        if len(arr) > 0:
            parts.append(arr)
            parts.append(np.zeros(int(0.08 * sr), dtype=np.float32))

    if not parts:
        x = np.zeros(int(1.5 * SR), dtype=np.float32)
        s0, s1 = 0.05, 1.45
    else:
        raw = np.concatenate(parts[:-1]) if len(parts) > 1 else parts[0]
        x = ss.resample_poly(raw, SR, sr).astype(np.float32)
        x, s0, s1, _ = _tighten_speech_audio(x, max_pause=max_pause, target_pause=target_pause)

    wf.write(str(wav_out), SR, (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16))
    return float(len(x) / SR), s0, s1


def _synthesize_elevenlabs_scene(
    text: str,
    voice_id: str,
    model_id: str,
    api_key: str,
    wav_out: pathlib.Path,
    ffmpeg_bin: str,
    max_pause: float = 0.12,
    target_pause: float = 0.07,
) -> tuple[float, float, float]:
    """Synthesize one scene with ElevenLabs API (eleven_flash_v2_5 = 0.5 credit/char)."""
    import requests

    mp3_tmp = wav_out.with_suffix(".el.mp3")
    resp = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
        headers={
            "xi-api-key": api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        },
        json={
            "text": text,
            "model_id": model_id,
            "language_code": "fr",
            "voice_settings": {
                "stability": 0.48,
                "similarity_boost": 0.78,
            },
        },
        timeout=35,
    )
    if not resp.ok or len(resp.content) < 512:
        raise RuntimeError(f"ElevenLabs HTTP {resp.status_code}: {resp.text[:200]}")

    mp3_tmp.write_bytes(resp.content)
    try:
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(mp3_tmp),
                "-ac",
                "1",
                "-ar",
                str(SR),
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
        raise RuntimeError(f"WAV ElevenLabs invalide (sr={sr_read}, len={len(samples)})")
    x = samples.astype(np.float32) / 32767.0
    if float(np.abs(x).max()) <= 1e-5:
        raise RuntimeError("Audio ElevenLabs silencieux.")
    x, s0, s1, _ = _tighten_speech_audio(x, max_pause=max_pause, target_pause=target_pause)
    wf.write(str(wav_out), SR, (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16))
    return float(len(x) / SR), s0, s1


def synthesize_tts(
    storyboard: VideoStoryboard,
    work_dir: pathlib.Path,
    brand: dict[str, Any] | None = None,
    tts_dir: pathlib.Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Generate per-scene French TTS wav files (ElevenLabs -> Edge TTS -> Piper fallback)."""
    tts_cfg = (brand or {}).get("tts", {})
    provider = (os.environ.get("TTS_PROVIDER") or tts_cfg.get("provider") or "auto").strip().lower()
    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    mode_voice_key = "elevenlabs_voice_news" if storyboard.mode == "news" else "elevenlabs_voice_concept"
    default_mode_voice = "siSFVAngYKo0NHsyejNa" if storyboard.mode == "news" else "3mmkJpdLC82UM9M3nzwh"
    el_voice = (
        os.environ.get("ELEVENLABS_VOICE_ID")
        or tts_cfg.get(mode_voice_key)
        or tts_cfg.get("elevenlabs_voice_id")
        or default_mode_voice
    ).strip()
    el_model = (
        os.environ.get("ELEVENLABS_MODEL")
        or tts_cfg.get("elevenlabs_model")
        or "eleven_flash_v2_5"
    ).strip()
    edge_mode_key = "edge_voice_news" if storyboard.mode == "news" else "edge_voice_concept"
    default_edge_voice = "fr-FR-HenriNeural" if storyboard.mode == "news" else "fr-FR-RemyMultilingualNeural"
    edge_voice = (
        os.environ.get("EDGE_TTS_VOICE")
        or tts_cfg.get(edge_mode_key)
        or tts_cfg.get("edge_voice")
        or default_edge_voice
    ).strip()
    edge_rate_key = "edge_rate_news" if storyboard.mode == "news" else "edge_rate_concept"
    default_edge_rate = "+10%" if storyboard.mode == "news" else "+13%"
    edge_rate = (
        os.environ.get("EDGE_TTS_RATE")
        or tts_cfg.get(edge_rate_key)
        or tts_cfg.get("edge_rate")
        or default_edge_rate
    ).strip()
    edge_pitch = (os.environ.get("EDGE_TTS_PITCH") or tts_cfg.get("edge_pitch") or "+0Hz").strip()
    max_pause = 0.16 if storyboard.mode == "news" else 0.11
    target_pause = 0.09 if storyboard.mode == "news" else 0.06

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
            piper_syn = SynthesisConfig(length_scale=0.88, noise_scale=0.60, noise_w_scale=0.70)
        return piper_voice, piper_syn

    info: dict[str, dict[str, Any]] = {}
    el_disabled = (not el_key) or (provider in ("edge", "piper"))
    edge_disabled = provider == "piper"

    for scene in storyboard.scenes:
        wav_out = audio_dir / f"{scene.id}.wav"
        engine_used = ""
        word_bounds: list[tuple[str, float, float]] = []
        if not el_disabled:
            try:
                dur, s0, s1 = _synthesize_elevenlabs_scene(
                    text=scene.display,
                    voice_id=el_voice,
                    model_id=el_model,
                    api_key=el_key,
                    wav_out=wav_out,
                    ffmpeg_bin=ffmpeg_bin,
                    max_pause=max_pause,
                    target_pause=target_pause,
                )
                engine_used = "elevenlabs"
            except Exception as exc:
                print(f"[tts] ElevenLabs failed on {scene.id} ({exc}), falling back to Edge TTS", flush=True)
                el_disabled = True

        if not engine_used and not edge_disabled:
            try:
                dur, s0, s1, word_bounds = _synthesize_edge_scene(
                    text=_phonetize_for_edge(scene.display),
                    voice=edge_voice,
                    rate=edge_rate,
                    pitch=edge_pitch,
                    wav_out=wav_out,
                    ffmpeg_bin=ffmpeg_bin,
                    max_pause=max_pause,
                    target_pause=target_pause,
                )
                engine_used = "edge"
            except Exception as exc:
                print(f"[tts] edge-tts failed on {scene.id} ({exc}), falling back to Piper", flush=True)
                edge_disabled = True

        if not engine_used:
            pv, psyn = _ensure_piper()
            dur, s0, s1 = _synthesize_piper_scene(
                _phonetize_for_piper(scene.display),
                pv,
                psyn,
                wav_out,
                max_pause=max_pause,
                target_pause=target_pause,
            )
            engine_used = "piper"

        info[scene.id] = {
            "dur": dur,
            "speech_start": s0,
            "speech_end": s1,
            "engine": engine_used,
            "word_bounds": word_bounds,
        }
        print(f"[tts] {scene.id} OK ({engine_used}, {dur:.2f}s)", flush=True)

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


def compute_word_timings(scene_entry: dict[str, Any], info: dict[str, dict[str, Any]]) -> list[tuple[str, float, float]]:
    disp = re.sub(r"(\d) (%|\$|€|000)", lambda m: m.group(1) + "\u00a0" + m.group(2), scene_entry["disp"])
    disp = disp.replace(" :", "\u00a0:")
    ws = [w for w in disp.split(" ") if w]
    if not ws:
        return [("", scene_entry["vt"], max(scene_entry["vt"] + 0.1, scene_entry["D"] - 0.05))]

    sid = scene_entry["id"]
    bounds: list[tuple[str, float, float]] = list(info[sid].get("word_bounds") or [])
    if len(bounds) == len(ws):
        return [
            (w, scene_entry["vt"] + float(a), scene_entry["vt"] + max(float(a) + 0.04, float(b)))
            for w, (_, a, b) in zip(ws, bounds)
        ]

    weights = [_spoken_weight(w) for w in ws]
    tot = max(sum(weights), 1)
    if len(bounds) >= 2:
        # Map cumulative display weights monotonically over real spoken WordBoundary timestamps
        b_times_x = [0.0]
        b_times_y = [float(bounds[0][1])]
        b_weights = [_spoken_weight(bw[0]) for bw in bounds]
        b_tot = max(sum(b_weights), 1)
        acc_b = 0.0
        for (_, _, bb), bwt in zip(bounds, b_weights):
            acc_b += bwt
            b_times_x.append(acc_b / b_tot)
            b_times_y.append(float(bb))

        out_wb: list[tuple[str, float, float]] = []
        acc = 0.0
        for w, wt in zip(ws, weights):
            u0 = acc / tot
            u1 = (acc + wt) / tot
            t0 = float(np.interp(u0, b_times_x, b_times_y))
            t1 = float(np.interp(u1, b_times_x, b_times_y))
            out_wb.append((w, scene_entry["vt"] + t0, scene_entry["vt"] + max(t0 + 0.04, t1)))
            acc += wt
        return out_wb

    i0 = float(info[sid]["speech_start"])
    i1 = max(i0 + 0.1, float(info[sid]["speech_end"]))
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


def _decode_audio_mono(path: pathlib.Path, ffmpeg_bin: str) -> np.ndarray:
    proc = subprocess.run(
        [ffmpeg_bin, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


_SFX_MAX_SEC: dict[str, float] = {
    "ui_click": 0.14,
    "ui_pop": 0.18,
    "pop_soft": 0.22,
    "swoosh": 0.24,
    "whoosh": 0.24,
    "whip": 0.20,
    "typing": 0.28,
    "page": 0.34,
    "shutter": 0.32,
    "stamp": 0.34,
    "ding": 0.52,
    "boom": 0.68,
    "glitch": 0.12,
}


def _trim_sfx(arr: np.ndarray, max_sec: float) -> np.ndarray:
    pk = float(np.abs(arr).max())
    if pk <= 1e-6:
        return arr
    active = np.where(np.abs(arr) > 0.015 * pk)[0]
    if len(active) > 0:
        s0 = max(0, int(active[0]) - int(0.002 * SR))
        arr = arr[s0:]
    max_s = max(int(0.04 * SR), int(max_sec * SR))
    if len(arr) > max_s:
        arr = arr[:max_s].copy()
        f_len = max(16, int(0.32 * len(arr)))
        ang = np.linspace(0.0, math.pi / 2.0, f_len, dtype=np.float32)
        arr[-f_len:] *= np.cos(ang)
    pk2 = float(np.abs(arr).max())
    if pk2 > 1e-6:
        arr = arr / pk2 * 0.78
    return arr


def _build_sfx_cache() -> dict[str, np.ndarray]:
    ffmpeg_bin = _find_ffmpeg()
    sfx_dir = REPO_ROOT / "assets" / "sfx"
    cache: dict[str, np.ndarray] = {}
    for name in (
        "whoosh", "whip", "boom", "shutter", "page",
        "ui_pop", "ui_click", "ding", "stamp",
        "swoosh", "pop_soft", "typing", "glitch",
    ):
        mp3 = sfx_dir / f"{name}.mp3"
        if mp3.is_file():
            try:
                arr = _decode_audio_mono(mp3, ffmpeg_bin)
                cache[name] = _trim_sfx(arr, _SFX_MAX_SEC.get(name, 0.30))
            except Exception as exc:
                print(f"[sfx] failed to load {mp3.name}: {exc}", flush=True)

    # Fallback soft synthesized sounds only if any MP3 is missing
    if "whoosh" not in cache:
        rng = np.random.default_rng(7)
        cache["whoosh"] = _norm(_swept_noise(rng, 0.35, 320, 2800, lambda t: np.sin(np.pi * t) ** 1.5)) * 0.6
    if "ding" not in cache:
        cache["ding"] = _norm(_tone(1174, 0.7, 6.0)) * 0.65
    if "stamp" not in cache:
        cache["stamp"] = _norm(_sine_sweep(190, 55, 0.25, 14)) * 0.75

    # Map aliases cleanly
    cache.setdefault("pop", cache.get("ui_pop", cache["ding"]))
    cache.setdefault("pop_lo", cache.get("ui_pop", cache["whoosh"]))
    cache.setdefault("tick", cache.get("ui_click", cache["ding"]))
    cache.setdefault("swipe", cache.get("whoosh"))
    cache.setdefault("impact", cache.get("boom", cache["stamp"]))
    cache.setdefault("whip", cache.get("whoosh"))
    cache.setdefault("shutter", cache.get("ui_click", cache["ding"]))
    cache.setdefault("page", cache.get("whoosh"))
    cache.setdefault("ui_pop", cache["pop"])
    cache.setdefault("ui_click", cache["tick"])
    cache.setdefault("boom", cache["impact"])
    return cache


def _build_music_bed(n_samples: int, total: float, mode: str) -> np.ndarray:
    custom_mp3 = REPO_ROOT / "assets" / "music" / f"{mode}.mp3"
    if custom_mp3.is_file():
        try:
            loop = _decode_audio_mono(custom_mp3, _find_ffmpeg()).astype(np.float64)
            if len(loop) > SR:
                xf = min(int(1.5 * SR), len(loop) // 4)
                step = len(loop) - xf
                bed = np.zeros(n_samples + len(loop), dtype=np.float64)
                ang = np.linspace(0.0, math.pi / 2.0, xf)
                fade_in = np.sin(ang)
                fade_out = np.cos(ang)
                pos = 0
                first = True
                while pos < n_samples:
                    seg = loop.copy()
                    if not first and xf > 0:
                        seg[:xf] *= fade_in
                        bed[pos : pos + xf] *= fade_out
                    bed[pos : pos + len(seg)] += seg
                    pos += step
                    first = False
                bed = bed[:n_samples]
                pk = float(np.abs(bed).max())
                return bed / max(pk, 1e-9) * 0.75
        except Exception as exc:
            print(f"[music] failed loading {custom_mp3.name}: {exc}", flush=True)

    music = np.zeros(n_samples, dtype=np.float64)
    rng = np.random.default_rng(17 if mode == "concept" else 42)
    note_f = lambda m: 440.0 * 2.0 ** ((m - 69) / 12.0)

    if mode == "news":
        # Moody cinematic documentary bed: minor drone + soft slow pulse + muted low piano
        bpm = 84
        beat = 60.0 / bpm
        prog = [(45, [57, 60, 64]), (41, [53, 57, 60]), (43, [55, 59, 62]), (40, [52, 55, 59])]
        nbeats = int(total / beat) + 8
        for b in range(nbeats):
            o = int(b * beat * SR)
            if o >= n_samples:
                break
            bar = b // 4
            chord = prog[(bar // 2) % 4]
            pos = b % 4
            if pos == 0:
                t_b = _tarr(beat * 3.8)
                fb = note_f(chord[0])
                sub = (np.sin(2 * np.pi * fb * t_b) * 0.65 + np.sin(2 * np.pi * fb * 2 * t_b) * 0.18) * np.exp(-t_b * 1.1)
                music[o : o + len(sub)] += sub[: n_samples - o] * 0.55
            if pos in (0, 2):
                t_p = _tarr(beat * 1.6)
                note = note_f(chord[1][(bar + pos) % 3] + 12)
                key = (np.sin(2 * np.pi * note * t_p) + 0.18 * np.sin(4 * np.pi * note * t_p)) * np.exp(-t_p * 2.8)
                music[o : o + len(key)] += key[: n_samples - o] * 0.28
        music = _lp(music, 2200)
    else:
        # Warm lo-fi / editorial groove for 'concept' (no 8-bit sawtooth!)
        bpm = 92
        beat = 60.0 / bpm
        prog = [(53, [57, 60, 64, 67]), (55, [59, 62, 65, 69]), (57, [60, 64, 67, 71]), (52, [55, 59, 62, 67])]
        kick = _sine_sweep(105, 46, 0.18, 16) * 0.55
        brush = _bp(rng.standard_normal(int(0.045 * SR)), 2800, 6500) * np.exp(-_tarr(0.045) * 75) * 0.14
        nbeats = int(total / beat) + 8
        for b in range(nbeats):
            o = int(b * beat * SR)
            if o >= n_samples:
                break
            bar = b // 4
            chord = prog[(bar // 2) % 4]
            pos = b % 4
            if pos in (0, 2):
                music[o : o + len(kick)] += kick[: n_samples - o] * 0.65
            music[o : o + len(brush)] += brush[: n_samples - o]
            o2 = o + int((beat * 0.5) * SR)
            if o2 < n_samples:
                music[o2 : o2 + len(brush)] += brush[: n_samples - o2] * 0.6
            if pos == 0:
                d_pad = beat * 4.2
                t_c = _tarr(d_pad)
                env_c = np.minimum(t_c / 0.08, 1.0) * np.exp(-t_c * 0.9)
                ep = sum(
                    np.sin(2 * np.pi * note_f(m) * t_c) + 0.16 * np.sin(4 * np.pi * note_f(m) * t_c)
                    for m in chord[1]
                ) / 4.0
                music[o : o + len(ep)] += ep[: n_samples - o] * env_c * 0.36
                fb = note_f(chord[0] - 12)
                bass = np.sin(2 * np.pi * fb * t_c) * np.exp(-t_c * 1.4) * 0.45
                music[o : o + len(bass)] += bass[: n_samples - o]
        music = _lp(music, 3800)

    pk = float(np.abs(music).max())
    if pk > 1e-6:
        music = music / pk * 0.72
    return music


def mix_audio(
    timeline: list[dict[str, Any]],
    scene_events: dict[str, list[tuple[float, str, float]]],
    total_dur: float,
    work_dir: pathlib.Path,
    mode: str = "concept",
) -> pathlib.Path:
    """Mix TTS voice tracks, real CC0 SFX, and sidechained editorial music bed."""
    audio_dir = work_dir / "audio"
    total = total_dur + 0.6
    n_samples = int(total * SR)
    voice = np.zeros(n_samples, dtype=np.float64)
    fx = np.zeros(n_samples, dtype=np.float64)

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

    music = _build_music_bed(n_samples, total, mode)
    win = int(0.28 * SR)
    rms_env = _moving_rms(voice, win)
    env = np.minimum(rms_env / 0.14, 1.0)
    duck_amt = 0.28 if mode == "concept" else 0.34
    music *= 1.0 - duck_amt * env

    fade = np.ones(n_samples)
    f_in = min(int(0.45 * SR), n_samples)
    f_out = min(int(1.0 * SR), n_samples)
    fade[:f_in] = np.linspace(0, 1, f_in)
    fade[-f_out:] = np.linspace(1, 0, f_out)
    music *= fade

    fx_gain = 0.44 if mode == "concept" else 0.52
    music_gain = 0.24 if mode == "concept" else 0.20
    mix = voice * 1.0 + fx * fx_gain + music * music_gain
    mix = np.tanh(mix * 1.15) / np.tanh(1.15)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.92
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


def _build_full_qa_sheet(
    timeline: list[dict[str, Any]],
    frame_at: Callable[[float], np.ndarray],
    dest_path: pathlib.Path,
) -> pathlib.Path:
    """Render a 4-column grid containing 1 labeled high-res tile per scene for Vision QA."""
    from PIL import Image, ImageFont

    tiles: list[np.ndarray] = []
    font = ImageFont.load_default()
    for sc in timeline:
        gt = sc["start"] + min(sc["D"] - 0.35, max(0.8, sc["D"] * 0.72))
        tile = cv2.resize(frame_at(gt), (360, 640), interpolation=cv2.INTER_AREA)
        pil_t = Image.fromarray(tile)
        draw = ImageDraw.Draw(pil_t)
        badge = f"{sc['id']} • {sc['scene'].type}"
        draw.rectangle([8, 8, 172, 30], fill=(18, 18, 18))
        draw.text((14, 13), badge[:22], font=font, fill=(255, 240, 210))
        tiles.append(np.array(pil_t))

    cols = 4
    rows = max(1, math.ceil(len(tiles) / cols))
    grid = np.full((rows * 640, cols * 360, 3), 24, dtype=np.uint8)
    for idx, tile in enumerate(tiles):
        r = idx // cols
        c = idx % cols
        grid[r * 640 : (r + 1) * 640, c * 360 : (c + 1) * 360] = tile

    cv2.imwrite(str(dest_path), grid[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
    return dest_path


def render_video(
    storyboard: VideoStoryboard,
    brand: dict[str, Any],
    work_dir: pathlib.Path,
    output_mp4: pathlib.Path,
    tts_dir: pathlib.Path | None = None,
    on_progress: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Full end-to-end TTS, animation rendering, audio mixing, and MP4 encoding."""
    work_dir.mkdir(parents=True, exist_ok=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    t_start = time.time()
    if on_progress:
        on_progress("audio_start", "Synthèse voix off française…")
    info = synthesize_tts(storyboard, work_dir, brand=brand, tts_dir=tts_dir)
    engines = {str(v.get("engine", "piper")) for v in info.values()}
    edge_mode_key = "edge_voice_news" if storyboard.mode == "news" else "edge_voice_concept"
    default_edge = "fr-FR-HenriNeural" if storyboard.mode == "news" else "fr-FR-RemyMultilingualNeural"
    edge_voice = (
        os.environ.get("EDGE_TTS_VOICE")
        or brand.get("tts", {}).get(edge_mode_key)
        or brand.get("tts", {}).get("edge_voice")
        or default_edge
    ).strip()
    if engines == {"elevenlabs"}:
        tts_engine_label = "elevenlabs (flash_v2_5)"
    elif engines == {"edge"}:
        tts_engine_label = f"edge-tts ({edge_voice})"
    elif engines == {"piper"}:
        tts_engine_label = "piper (fallback)"
    else:
        tts_engine_label = f"mix ({'+'.join(sorted(engines))})"

    pad_in = 0.03 if storyboard.mode == "concept" else 0.05
    pad_out = 0.05 if storyboard.mode == "concept" else 0.08
    timeline: list[dict[str, Any]] = []
    cur_t = 0.0
    for scene in storyboard.scenes:
        dur = info[scene.id]["dur"] + pad_in + pad_out
        timeline.append(
            {
                "id": scene.id,
                "start": cur_t,
                "D": dur,
                "tts": scene.tts,
                "disp": scene.display,
                "vt": pad_in,
                "scene": scene,
            }
        )
        cur_t += dur
    total_dur = cur_t

    word_timings_by_scene: dict[str, list[tuple[str, float, float]]] = {
        entry["id"]: compute_word_timings(entry, info) for entry in timeline
    }
    print(f"[audio] TTS OK ({len(timeline)} scènes, {total_dur:.1f}s) — préparation visuels & mixage…", flush=True)

    engine_pref = os.environ.get("RENDER_ENGINE", "html").strip().lower()
    ffmpeg_bin = _find_ffmpeg()
    silent_mp4 = work_dir / "silent.mp4"
    preview_sheet_path = output_mp4.parent / "preview_sheet.png"
    qa_sheet_path = output_mp4.parent / "qa_sheet.jpg"
    n_frames = int(total_dur * E.FPS)
    render_engine_used = "pillow"
    mix_path: pathlib.Path | None = None

    if engine_pref != "pillow":
        try:
            if storyboard.mode == "news":
                from automation.html_news import build_news_html

                html_path, scene_events = build_news_html(
                    storyboard, brand, timeline, word_timings_by_scene, work_dir
                )
            else:
                from automation.html_concept import build_concept_html

                html_path, scene_events = build_concept_html(
                    storyboard, brand, timeline, word_timings_by_scene, work_dir
                )

            print(f"[render-html] HTML généré ({html_path.name}), mixage audio…", flush=True)
            mix_path = mix_audio(timeline, scene_events, total_dur, work_dir, mode=storyboard.mode)
            print(f"[audio] mix.wav prêt ({round(time.time() - t_start, 1)}s)", flush=True)
            if on_progress:
                on_progress("audio_done", f"{tts_engine_label} + SFX + musique")
                on_progress("render_start", f"Rendu HTML/GSAP {len(timeline)} scènes ({round(total_dur, 1)}s)…")

            from automation.html_renderer import render_html_to_mp4

            render_html_to_mp4(
                html_path=html_path,
                timeline=timeline,
                total_dur=total_dur,
                fps=E.FPS,
                silent_mp4=silent_mp4,
                preview_sheet_path=preview_sheet_path,
                qa_sheet_path=qa_sheet_path,
                ffmpeg_bin=ffmpeg_bin,
                t_start=t_start,
            )
            render_engine_used = "html-gsap-chromium"
        except Exception as exc:
            print(f"[render] HTML/Chromium renderer unavailable ({exc}), falling back to Pillow renderer", flush=True)
            render_engine_used = "pillow-fallback"

    if render_engine_used != "html-gsap-chromium":
        if storyboard.mode == "news":
            from automation.style_news import build_news_renderer

            frame_at, scene_events = build_news_renderer(
                storyboard, brand, timeline, word_timings_by_scene, work_dir
            )
        else:
            from automation.style_concept import build_concept_renderer

            frame_at, scene_events = build_concept_renderer(
                storyboard, brand, timeline, word_timings_by_scene, work_dir
            )

        mix_path = mix_audio(timeline, scene_events, total_dur, work_dir, mode=storyboard.mode)
        if on_progress:
            on_progress("audio_done", f"{tts_engine_label} + SFX + musique")
            on_progress("render_start", f"Encodage {len(timeline)} scènes ({round(total_dur, 1)}s)…")

        sheet_indices = sorted({0, min(2, len(timeline) - 1), min(len(timeline) // 2, len(timeline) - 1), len(timeline) - 1})
        sheet_imgs = []
        for idx in sheet_indices:
            sc = timeline[idx]
            gt = sc["start"] + min(sc["D"] - 0.3, sc["D"] * 0.78)
            sheet_imgs.append(cv2.resize(frame_at(gt), (360, 640), interpolation=cv2.INTER_AREA))
        if sheet_imgs:
            cv2.imwrite(str(preview_sheet_path), np.hstack(sheet_imgs)[:, :, ::-1])

        qa_sheet_path = _build_full_qa_sheet(timeline, frame_at, qa_sheet_path)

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

    assert mix_path is not None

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
    stats_out = {
        "duration_sec": round(float(fmt_info.get("duration", total_dur)), 2),
        "size_mb": round(int(fmt_info.get("size", output_mp4.stat().st_size)) / (1024 * 1024), 2),
        "frames": n_frames,
        "elapsed_sec": round(time.time() - t_start, 1),
        "tts_engine": tts_engine_label,
        "render_engine": render_engine_used,
        "qa_sheet_path": str(qa_sheet_path),
    }
    if on_progress:
        on_progress("render_done", f"{stats_out['duration_sec']}s • {stats_out['size_mb']} Mo")
    return stats_out
