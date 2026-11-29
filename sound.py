#!/usr/bin/env python3
"""
SOUND - the Short's soundtrack, all generated here (no samples to license).

  robot_voices(lines, out_dir)  ->  one robot voice clip per chat line (Kokoro TTS, Apache-2.0),
                                     returns their lengths in seconds
  build_mix(intro_seconds, chat_cues, chat_seconds, voice_files, out_wav)
                                ->  rain, thunder, keyboard, Enter, whooshes, ding, fast-forward,
                                     rewind, the AGREED bass hit, a low drone, and the voices
"""
from __future__ import annotations

import pathlib
import subprocess
import wave

import numpy as np

SR = 48_000
rng = np.random.default_rng(7)

# The two robots: Kokoro voice, pitch shift (semitones), how much robot buzz to blend in.
VOICES = {"A": ("am_michael", +1.5, 0.45), "B": ("bm_george", -2.0, 0.55)}


# --------------------------------------------------------------------------- voices
def robot_voices(lines: list[dict], out_dir: pathlib.Path) -> list[float]:
    from kokoro import KPipeline
    import soundfile as sf

    pipes = {"a": KPipeline(lang_code="a"), "b": KPipeline(lang_code="b")}
    durations = []
    for k, ln in enumerate(lines):
        voice, semis, buzz = VOICES.get(ln["who"], VOICES["A"])
        pipe = pipes["b" if voice.startswith("b") else "a"]
        chunks = [audio for _, _, audio in pipe(ln["text"], voice=voice, speed=1.22)]
        dry = out_dir / f"voice_{k}_dry.wav"
        sf.write(dry, np.concatenate([np.asarray(c) for c in chunks]), 24_000)
        wet = out_dir / f"voice_{k}.wav"
        rate = 2 ** (semis / 12)
        # robot: blend the clean voice with a phase-flattened copy, a short metallic echo, then shift pitch
        fx = (f"[0:a]aresample=48000,asplit=2[d][r];"
              f"[r]afftfilt=real='hypot(re,im)':imag='0':win_size=512:overlap=0.75[rb];"
              f"[d][rb]amix=inputs=2:weights='1 {buzz}':normalize=0,"
              f"aecho=0.8:0.45:11:0.28,highpass=f=110,lowpass=f=7800,"
              f"asetrate={int(48000 * rate)},aresample=48000,atempo={1 / rate:.4f},"
              f"loudnorm=I=-16:TP=-2:LRA=7")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dry), "-filter_complex", fx,
                        "-ac", "1", "-ar", str(SR), str(wet)], check=True)
        dry.unlink()
        with wave.open(str(wet)) as w:
            durations.append(w.getnframes() / w.getframerate())
    return durations


def read_wav(path: pathlib.Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        if w.getnchannels() == 2:
            data = data.reshape(-1, 2).mean(axis=1)
    return data


# --------------------------------------------------------------------------- synth helpers
def env(n, attack, release, curve=3.0):
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    r = np.clip((n / SR - t) / max(release, 1e-4), 0, 1) ** curve
    return a * r


def lowpass(x, cutoff):
    """One-pole low-pass (cheap and smooth enough for noise shaping)."""
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x); acc = 0.0
    for i in range(len(x)):  # small buffers only
        acc = (1 - a) * x[i] + a * acc; y[i] = acc
    return y


def lp_fast(x, cutoff):
    """Low-pass via FFT (for long buffers)."""
    f = np.fft.rfft(x); freqs = np.fft.rfftfreq(len(x), 1 / SR)
    f *= 1 / np.sqrt(1 + (freqs / cutoff) ** 4)
    return np.fft.irfft(f, len(x)).astype(np.float32)


def bp_fast(x, lo, hi):
    f = np.fft.rfft(x); freqs = np.fft.rfftfreq(len(x), 1 / SR)
    f *= (1 / np.sqrt(1 + (freqs / hi) ** 4)) * (1 / np.sqrt(1 + (lo / np.maximum(freqs, 1)) ** 4))
    return np.fft.irfft(f, len(x)).astype(np.float32)


def noise(sec):
    return rng.standard_normal(int(sec * SR)).astype(np.float32)


def click(strength=1.0, tone=3500):
    n = int(0.03 * SR)
    x = rng.standard_normal(n).astype(np.float32) * env(n, 0.0005, 0.025, 4)
    x = bp_fast(np.pad(x, (0, 512)), tone * 0.5, tone * 1.6)[:n]
    return x * strength


def thump(freq=55, sec=1.6, strength=1.0):
    n = int(sec * SR); t = np.arange(n) / SR
    f = freq * (1 + 1.8 * np.exp(-t * 18))                       # pitch drop
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.6)
    return (x * strength).astype(np.float32)


def whoosh(sec, lo=300, hi=4000, strength=1.0, rise=0.5):
    """Noise whose brightness sweeps up and back down (rise>=1: only up, for risers)."""
    x = noise(sec); n = len(x); pos = np.arange(n) / n
    shape = pos if rise >= 1 else np.sin(np.pi * pos)
    centre = np.log(lo) + (np.log(hi) - np.log(lo)) * shape          # moving centre frequency (log scale)
    bands = np.geomspace(lo, hi, 7)
    out = np.zeros(n, np.float32)
    for b in bands:                                                    # blend fixed bands around the moving centre
        w = np.exp(-((np.log(b) - centre) ** 2) / 0.18).astype(np.float32)
        out += bp_fast(x, b * 0.7, b * 1.4) * w
    e = (np.sin(np.pi * pos) ** 1.5) if rise < 1 else (pos ** 2 * (1 - np.clip((pos - 0.97) / 0.03, 0, 1)))
    return out * e.astype(np.float32) * strength


def ding(f1=1318.5, f2=1975.5, strength=0.5):
    n = int(1.2 * SR); t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * f1 * t) * np.exp(-t * 5) + 0.7 * np.sin(2 * np.pi * f2 * t) * np.exp(-t * 6) * (t > 0.09))
    return (x * strength).astype(np.float32)


def tape(sec, up=True, strength=0.4):
    n = int(sec * SR); t = np.arange(n) / SR
    f = (220 + 900 * (t / sec)) if up else (1100 - 900 * (t / sec))
    wob = 1 + 0.08 * np.sin(2 * np.pi * (14 if up else 22) * t)
    x = np.sign(np.sin(2 * np.pi * np.cumsum(f * wob) / SR)) * 0.3 + 0.7 * bp_fast(noise(sec), 400, 3000)
    return (lp_fast(x.astype(np.float32), 2600) * env(n, 0.05, 0.12) * strength).astype(np.float32)


def drone(sec, strength=0.12):
    n = int(sec * SR); t = np.arange(n) / SR
    x = np.zeros(n, np.float32)
    for f in (55.0, 82.41, 110.0, 130.81, 164.81):            # A minor-ish, slowly detuned
        for d in (-0.6, 0.6):
            ph = 2 * np.pi * (f + d) * t
            x += (2 * ((ph / (2 * np.pi)) % 1) - 1).astype(np.float32) * 0.1
    x = lp_fast(x, 700) * (0.75 + 0.25 * np.sin(2 * np.pi * 0.07 * t))
    return x * strength * env(n, 2.0, 2.0, 1)


def rain(sec, strength=0.25):
    x = bp_fast(noise(sec), 500, 9000) * 0.6
    drops = np.zeros(len(x), np.float32)
    for p in rng.integers(0, len(x) - 600, int(sec * 90)):
        drops[p:p + 600] += click(rng.uniform(0.2, 0.9), rng.uniform(2500, 7000))[:600] * 0.35
    return (x + drops) * strength


# --------------------------------------------------------------------------- the mix
class Track:
    def __init__(self, sec):
        self.L = np.zeros(int(sec * SR) + SR, np.float32); self.R = np.zeros_like(self.L)

    def add(self, t, x, gain=1.0, pan=0.0):
        i = int(max(0, t) * SR); x = np.asarray(x, np.float32)[: max(0, len(self.L) - i)]
        lg, rg = np.sqrt((1 - pan) / 2) * 1.414, np.sqrt((1 + pan) / 2) * 1.414
        self.L[i:i + len(x)] += x * gain * lg; self.R[i:i + len(x)] += x * gain * rg


def build_mix(intro_sec: float, cues: list[dict], chat_sec: float, voice_files: list[pathlib.Path],
              out_wav: pathlib.Path, intro_times: dict) -> None:
    total = intro_sec + chat_sec
    tr = Track(total)
    I = intro_times

    # ambience: rain the whole way, muffled whenever the camera is inside
    r = rain(total)
    inside = np.zeros(len(r), np.float32)
    for a, b in ((I["inside_a0"], I["inside_a1"]), (I["inside_b0"], intro_sec), (intro_sec, total)):
        inside[int(a * SR): int(b * SR)] = 1
    w = int(0.25 * SR); cs = np.concatenate([[0], np.cumsum(inside)])          # quarter-second crossfades
    k = ((cs[np.clip(np.arange(len(inside)) + w // 2, 0, len(inside))] -
          cs[np.clip(np.arange(len(inside)) - w // 2, 0, len(inside))]) / w).astype(np.float32)
    tr.add(0, r * (1 - 0.8 * k) + lp_fast(r, 600) * 0.8 * k, 0.9)
    tr.add(0, drone(total), 1.0)
    thunder = lp_fast(noise(4.0), 140) * env(int(4.0 * SR), 0.4, 3.0, 2) * 2.2
    tr.add(0.05, thunder, 0.9, -0.3)

    # the cold open
    t = I["type0"]
    while t < I["enter"] - 0.08:                                  # the Builder typing
        tr.add(t, click(rng.uniform(0.25, 0.45), rng.uniform(2600, 4200)), 0.5, -0.1)
        t += rng.uniform(0.05, 0.11)
    tr.add(I["enter"], click(1.0, 1400), 0.9); tr.add(I["enter"], thump(90, 0.4, 0.4), 0.6)
    tr.add(I["enter"] + 0.02, whoosh(0.9, 400, 5000, 1.0, 0.5), 0.55, -0.6)   # past the camera
    tr.add(I["enter"] + 0.9, whoosh(2.2, 250, 2500, 0.8, 0.4), 0.35, 0.4)    # across the street
    tr.add(I["land"], ding(), 0.8, 0.2)
    tr.add(intro_sec - 0.7, whoosh(0.7, 200, 6000, 1.0, 1.0), 0.6)            # riser into the flash
    tr.add(intro_sec, thump(70, 1.0, 0.7), 0.7)

    # the phone chat
    vi = 0
    for c in cues:
        at = intro_sec + c["t"]
        if c["type"] == "fastforward":
            tr.add(at, tape(3.0, True), 0.5)
        elif c["type"] == "rewind":
            tr.add(at, tape(0.8, False), 0.6); tr.add(at, whoosh(0.8, 300, 3000, 1, 0.5), 0.3)
        elif c["type"] == "jump":
            tr.add(at, whoosh(0.5, 600, 4000, 1, 0.5), 0.35); tr.add(at + 0.45, click(0.8, 2000), 0.4)
        elif c["type"] == "typing":                               # his thumbs on the glass
            tt = at
            while tt < at + 0.8:
                tr.add(tt, click(rng.uniform(0.15, 0.3), rng.uniform(4500, 6500)), 0.35, 0.1); tt += rng.uniform(0.06, 0.1)
        elif c["type"] == "typing_in":
            tr.add(at, ding(880, 1320, 0.12), 0.3, -0.2)
        elif c["type"] == "line":
            tr.add(at, click(0.6, 2400), 0.4)
            vf = voice_files[c["k"]] if c["k"] < len(voice_files) else None
            if vf and vf.exists():
                tr.add(at + 0.12, read_wav(vf), 1.0, -0.15 if c.get("who") == "A" else 0.15)
            vi += 1
        elif c["type"] == "slam":
            tr.add(at - 0.5, whoosh(0.5, 200, 5000, 1, 1.0), 0.5)
            tr.add(at, thump(48, 2.2, 1.0), 1.0); tr.add(at, click(1.0, 900), 0.8)
        elif c["type"] == "endcard":
            tr.add(at, ding(659.3, 987.8, 0.35), 0.5)

    mix = np.stack([tr.L, tr.R], axis=1)[: int(total * SR)]
    mix /= max(1e-6, np.abs(mix).max()) / 0.9
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())
