#!/usr/bin/env python
"""BiVox M0 smoke: ru/en/mixed offline + streaming-sim + RTF (GPU & ONNX-CPU).

Run: conda activate bivox && python asr/m0_smoke.py [--multilingual]
Writes docs/M0_RESULTS.md and prints a report.
"""
from __future__ import annotations

import argparse
import pathlib
import time

import numpy as np
import soundfile as sf
import torch

import gigaam

ROOT = pathlib.Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
OUT = ROOT / "docs" / "M0_RESULTS.md"
SR = 16000

GIGAAM_CDN = "https://cdn.chatwm.opensmodel.sberdevices.ru/GigaAM"
# two en_us utterances (LibriSpeech text) with reference transcripts via
# HF datasets-server; rows expose cached audio URLs + text
DUMMY_ROWS = (
    "https://datasets-server.huggingface.co/rows?dataset="
    "hf-internal-testing%2Flibrispeech_asr_dummy&config=clean"
    "&split=validation&offset={offset}&length=1"
)


def wer(ref: str, hyp: str) -> float:
    import re

    norm = lambda s: re.sub(
        r"[^a-zа-я0-9' ]", " ", s.lower().replace("ё", "е")
    ).split()
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hc in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rc != hc))
    return d[-1] / max(len(r), 1)


def fetch_en_rows() -> list[pathlib.Path]:
    import json
    import urllib.request

    outs = []
    for i, offset in enumerate([0, 1], start=1):
        with urllib.request.urlopen(
            DUMMY_ROWS.format(offset=offset), timeout=30
        ) as r:
            row = json.load(r)["rows"][0]["row"]
        a = row["audio"]
        if isinstance(a, list):
            a = a[0]
        src = a["src"][0]["src"] if isinstance(a.get("src"), list) else a["src"]
        p = SAMPLES / f"en_{i}{'.flac' if '.flac' in src else '.wav'}"
        if not p.exists():
            urllib.request.urlretrieve(src, p)
        (SAMPLES / f"en_{i}.txt").write_text(row["text"])
        outs.append(p)
    return outs

report: list[str] = []


def log(s: str = "") -> None:
    print(s, flush=True)
    report.append(s)


def fetch(url: str, name: str) -> pathlib.Path:
    import urllib.request

    p = SAMPLES / name
    if not p.exists():
        print(f"downloading {url} -> {p.name}")
        tmp = p.with_suffix(p.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(p)
    return p


def load_mono(path: pathlib.Path, target_sr: int = SR):
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    x = data.mean(axis=1)
    if sr != target_sr:
        import torchaudio

        x = torchaudio.functional.resample(
            torch.from_numpy(x)[None], sr, target_sr
        )[0].numpy()
    return x


def prepare_samples() -> dict[str, pathlib.Path]:
    SAMPLES.mkdir(exist_ok=True)
    paths = {}
    paths["ru_short"] = fetch(f"{GIGAAM_CDN}/example.wav", "ru_short.wav")
    paths["ru_long"] = fetch(f"{GIGAAM_CDN}/long_example.wav", "ru_long.wav")
    paths["en_1"], paths["en_2"] = fetch_en_rows()
    # mixed ru->en (sentence-level code-switch)
    mixed_p = SAMPLES / "mixed_ru_en.wav"
    if not mixed_p.exists():
        ru = load_mono(paths["ru_short"])
        en = load_mono(paths["en_1"])
        gap = np.zeros(int(0.35 * SR), dtype=np.float32)
        sf.write(mixed_p, np.concatenate([ru, gap, en]), SR)
    paths["mixed"] = mixed_p
    for k, p in paths.items():
        d = len(load_mono(p)) / SR
        log(f"sample {k:9s} {p.name:20s} {d:6.2f}s")
    return paths


def rtf(run, audio_s: float, runs: int = 3) -> tuple[float, float, str]:
    """Return (best_wall, rtf, last_result)."""
    best, last = 1e9, None
    for _ in range(runs):
        t0 = time.perf_counter()
        last = run()
        best = min(best, time.perf_counter() - t0)
    return best, best / audio_s, last


def offline_gpu(paths) -> None:
    log("\n## Offline ASR — GigaAM-v4 rnnt, CUDA (fp16 encoder)")
    model = gigaam.load_model("v4_rnnt", device="cuda:0")
    # warmup
    model.transcribe(str(paths["en_1"]))
    for key in ["ru_short", "ru_long", "en_1", "en_2", "mixed"]:
        p = paths[key]
        dur = len(load_mono(p)) / SR
        if dur > 29:
            runf = lambda p=p: model.transcribe_longform(str(p))
        else:
            runf = lambda p=p: model.transcribe(str(p))
        wall, r, res = rtf(runf, dur)

        def txt(head: str) -> str:
            o = res[head]
            t = getattr(o, "text", None)
            if t:
                return t
            segs = getattr(o, "segments", None)
            return " ".join(s.text for s in segs) if segs else str(o)

        e2e = txt("e2e")
        raw = txt("raw")
        log(f"\n### {key} ({dur:.1f}s) wall={wall:.2f}s RTF={r:.3f}")
        log(f"e2e: {e2e}")
        log(f"raw: {raw[:220]}{'…' if len(raw) > 220 else ''}")
        refp = SAMPLES / f"{key}.txt"
        if refp.exists():
            ref = refp.read_text()
            log(f"WER(e2e)={100*wer(ref, e2e):.1f}%  WER(raw)={100*wer(ref, raw):.1f}%")
    return model


def streaming_sim(model_cls_kwargs, path, ctx_ms=320, packet_ms=320) -> None:
    log(f"\n## Streaming sim ctx={ctx_ms}ms packets={packet_ms}ms — {path.name}")
    stream = gigaam.load_model(
        "v4_rnnt", streaming=True, future_context_ms=ctx_ms, device="cuda:0"
    )
    audio = gigaam.load_audio(str(path))
    packet = int(packet_ms / 1000 * SR)
    t0 = time.perf_counter()
    chunks, times, last_text = 0, [], ""
    first_word_at = None
    for pkt in audio.split(packet):
        c0 = time.perf_counter()
        part = stream.transcribe_partial(pkt)
        dt = time.perf_counter() - c0
        times.append(dt)
        chunks += 1
        text = part["e2e"].text
        if text and first_word_at is None:
            first_word_at = (chunks + 1) * packet_ms / 1000
        if text != last_text:
            last_text = text
        if dt > 0.25:
            log(f"  chunk{chunks}: slow compute {dt*1000:.0f}ms")
    tail = stream.flush()
    total = time.perf_counter() - t0
    log(f"chunks={chunks} mean_compute={np.mean(times)*1000:.0f}ms "
        f"p95={np.percentile(times,95)*1000:.0f}ms "
        f"compute_frac_of_realtime={100*np.mean(times)*1000/packet_ms:.0f}% "
        f"wall={total:.1f}s first_text_after={None if first_word_at is None else f'{first_word_at*1000:.0f}ms'}")
    log(f"final e2e: {(tail['e2e'].text or last_text)}")


def vad_check(paths) -> None:
    log("\n## GigaAM VAD")
    vad = gigaam.load_model("vad")
    for key in ["ru_short", "en_1"]:
        probs = vad.speech_probs(gigaam.load_audio(str(paths[key])))
        arr = np.asarray(probs)
        dur = len(load_mono(paths[key])) / SR
        log(f"{key}: frames={arr.size} step={dur/arr.size*1000:.0f}ms "
            f"voiced_frac={(arr>0.5).mean():.2f} mean={arr.mean():.2f}")


def onnx_cpu(paths) -> None:
    log("\n## ONNX full-context, CPU threads=8")
    torch.set_num_threads(8)
    model = gigaam.load_model("v4_rnnt", device="cpu", fp16_encoder=False)
    onnx_dir = ROOT / "models" / "onnx_v4_rnnt"
    if not onnx_dir.exists():
        onnx_dir.mkdir(parents=True, exist_ok=True)
        model.to_onnx(str(onnx_dir))
    from gigaam.onnx_utils import infer_onnx, load_onnx

    sessions, cfg = load_onnx(str(onnx_dir), "v4_rnnt")
    p = paths["ru_short"]
    dur = len(load_mono(p)) / SR
    wall, r, res = rtf(
        lambda: infer_onnx([str(p)], cfg, sessions), dur
    )
    log(f"ru_short: wall={wall:.2f}s RTF={r:.2f} text={res['e2e'][0][:120]}")


def multilingual_control(paths) -> None:
    log("\n## Bench control — multilingual_v2 rnnt (D-001)")
    try:
        m = gigaam.load_model("multilingual_v2_rnnt", device="cuda:0")
        for key in ["ru_short", "en_1"]:
            dur = len(load_mono(paths[key])) / SR
            wall, r, res = rtf(lambda: m.transcribe(str(paths[key])), dur)
            text = res["e2e"].text if "e2e" in res else res["raw"].text
            log(f"{key} RTF={r:.3f} {text[:120]}")
    except Exception as e:
        log(f"control skipped: {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--multilingual", action="store_true")
    ap.add_argument("--skip-onnx", action="store_true")
    args = ap.parse_args()

    log(f"# BiVox M0 results — {time.strftime('%F %T')}")
    log(f"torch={torch.__version__} cuda={torch.cuda.is_available()} "
        f"{torch.cuda.get_device_name(0) if torch.cuda.is_available() else ''}")

    paths = prepare_samples()
    vad_check(paths)
    offline_gpu(paths)
    streaming_sim(None, paths["ru_short"], 320, 320)
    streaming_sim(None, paths["mixed"], 160, 160)
    if not args.skip_onnx:
        onnx_cpu(paths)
    if args.multilingual:
        multilingual_control(paths)

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(report) + "\n")
    log(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
