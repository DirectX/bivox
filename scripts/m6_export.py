#!/usr/bin/env python3
"""M6.1 — ONNX export inventory + golden vectors for the Rust `ort` worker.

Produces:
  models/onnx/full/        v4_rnnt full-context graphs (offline rescore path)
  models/onnx/streaming/   v4_rnnt streaming graphs (ctx dynamic) + yaml
  models/onnx/vad/         GigaAM VAD graph + yaml
  models/onnx/golden/      inventory.json, tokenizer_*.json, features/vad
                           golden npy, per-packet partials torch(cpu fp32) vs
                           OnnxGigaAMStreaming (cpu) for parity gate G2

Run: /home/denis/miniconda3/envs/bivox/bin/python scripts/m6_export.py
"""
from __future__ import annotations

import inspect
import json
import pathlib
import time

import numpy as np
import onnxruntime as rt
import sentencepiece as spm
import soundfile as sf
import torch

import gigaam
from gigaam.onnx_utils import OnnxGigaAMStreaming, load_onnx
from gigaam.preprocess import SAMPLE_RATE, FeatureExtractor

ROOT = pathlib.Path("/home/denis/projects/ai/deepseek-harness-workspace/bivox")
OUT = ROOT / "models/onnx"
GOLD = OUT / "golden"
OUT.mkdir(parents=True, exist_ok=True)
GOLD.mkdir(parents=True, exist_ok=True)

rep: dict = {"ts": time.strftime("%F %T"), "torch": torch.__version__,
             "ort": rt.__version__, "ort_providers": rt.get_available_providers()}


def log(msg):
    print(f"[export] {msg}", flush=True)


def sess_dump(d: pathlib.Path) -> dict:
    out = {"files": {}}
    for f in sorted(d.glob("*")):
        if f.suffix == ".onnx":
            try:
                s = rt.InferenceSession(str(f), providers=["CPUExecutionProvider"])
                out["files"][f.name] = {
                    "mb": round(f.stat().st_size / 1e6, 1),
                    "inputs": [{"n": i.name, "s": i.shape, "t": i.type}
                               for i in s.get_inputs()],
                    "outputs": [{"n": o.name, "s": o.shape, "t": o.type}
                                for o in s.get_outputs()],
                }
            except Exception as e:
                out["files"][f.name] = {"err": str(e)[:300]}
        elif f.suffix in (".yaml", ".yml"):
            out.setdefault("configs", {})[f.name] = f.read_text()
        elif f.suffix == ".data":
            out["files"].setdefault(f.name, {})["mb"] = round(f.stat().st_size / 1e6, 1)
    return out


def load16k(p: pathlib.Path) -> np.ndarray:
    x, sr = sf.read(str(p), dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    assert sr == SAMPLE_RATE, f"need {SAMPLE_RATE} Hz, got {sr}"
    return x


# ---------------------------------------------------------------- 1) full
log("full-context export (v4_rnnt)…")
m = gigaam.load_model("v4_rnnt", device="cuda:0")
fd = OUT / "full"
fd.mkdir(exist_ok=True)
m.to_onnx(str(fd))
rep["full"] = sess_dump(fd)

# ------------------------------------------------------------ 2) streaming
log("streaming export (v4_rnnt, dynamic context)…")
st = gigaam.load_model("v4_rnnt", streaming=True, future_context_ms=320,
                       device="cuda:0")
sd = OUT / "streaming"
sd.mkdir(exist_ok=True)
prefix = st.to_onnx(str(sd))
rep["streaming_prefix"] = prefix
rep["streaming"] = sess_dump(sd)
sessions, cfg = load_onnx(str(sd), prefix)
rep["streaming_cfg_keys"] = list(cfg.keys()) if hasattr(cfg, "keys") else str(cfg)[:500]

# ------------------------------------------------------------ 3) vad graph
log("vad export…")
vad = gigaam.load_model("vad")
vd = OUT / "vad"
vd.mkdir(exist_ok=True)
vad.to_onnx(str(vd))
rep["vad"] = sess_dump(vd)

# ------------------------------------------------------- 4) frontend golden
log("feature frontend sources + golden tensors…")
rep["load_audio_src"] = inspect.getsource(gigaam.load_audio)[:1500]
rep["feature_extractor_src"] = inspect.getsource(FeatureExtractor)[:5000]

pp = cfg.preprocessor
kwargs = {k: v for k, v in pp.items() if k != "_target_"}
fx = FeatureExtractor(**kwargs)
rep["preprocessor_kwargs"] = {k: str(v) for k, v in kwargs.items()}

for key, fn in {"ru_short": "samples/ru_short.wav", "en_1": "samples/en_1.flac"}.items():
    x = load16k(ROOT / fn)
    with torch.inference_mode():
        feats, lengths = fx(torch.from_numpy(x)[None], torch.tensor([len(x)]))
    np.save(GOLD / f"features_{key}.npy", feats.numpy())
    log(f"features_{key}: {tuple(feats.shape)} mean={feats.mean():.4f} std={feats.std():.4f}")

# VAD golden (torch pipeline, frame probs @ step)
for key, fn in {"ru_short": "samples/ru_short.wav", "en_1": "samples/en_1.flac",
                "blank": "samples/blank_6s.wav"}.items():
    probs = vad.speech_probs(gigaam.load_audio(str(ROOT / fn)))
    p = np.asarray(probs.cpu() if hasattr(probs, "cpu") else probs, dtype="float32")
    np.save(GOLD / f"vadprobs_{key}.npy", p)
    log(f"vadprobs_{key}: {p.shape}")

# --------------------------------------------- 5) G2 text parity torch-vs-onnx
log("per-packet parity torch(cpu fp32) vs onnx(cpu)…")
tref = gigaam.load_model("v4_rnnt", streaming=True, future_context_ms=320,
                         device="cpu", fp16_encoder=False)
onstream = OnnxGigaAMStreaming(cfg, sessions, future_context_ms=320)
x = load16k(ROOT / "samples/ru_short.wav")
pack = 2560  # 160 ms
t_pieces, o_pieces = [], []
n = len(x) - len(x) % pack
for i in range(0, n, pack):
    chunk = torch.from_numpy(x[i:i + pack])
    a = tref.transcribe_partial(chunk)["e2e"].text
    b = onstream.transcribe_partial(chunk)["e2e"].text
    t_pieces.append(a)
    o_pieces.append(b)
ta = tref.flush()["e2e"].text
ob = onstream.flush()["e2e"].text
same = sum(a == b for a, b in zip(t_pieces, o_pieces))
rep["parity"] = {"packets": len(t_pieces), "same_pieces": same,
                 "torch_final": ta, "onnx_final": ob,
                 "final_equal": ta == ob}
log(f"parity: {same}/{len(t_pieces)} identical packets; finals equal={ta == ob}")
(GOLD / "parity_pieces.json").write_text(
    json.dumps({"torch": t_pieces, "onnx": o_pieces,
                "torch_final": ta, "onnx_final": ob}, ensure_ascii=False))

# ---------------------------------------------------------- 6) tokenizers
log("tokenizer dumps…")
for name in ("e2e", "raw"):
    path = ROOT / f"models/gigaam-v4-rnnt/{name}_tokenizer.model"
    sp = spm.SentencePieceProcessor()
    sp.load(str(path))
    size = sp.get_piece_size()
    pieces = [sp.IdToPiece(i) for i in range(size)]
    special = {}
    for attr in ("bos_id", "eos_id", "unk_id", "pad_id"):
        try:
            special[attr] = getattr(sp, attr)()
        except Exception:
            special[attr] = None
    json.dump({"size": size, "special": special, "pieces": pieces},
              open(GOLD / f"tokenizer_{name}.json", "w"), ensure_ascii=False)
    log(f"tokenizer_{name}: {size} pieces, special={special}")

# cfg for the Rust worker (model dims, blank ids, ctx options)
def plain(o):
    return json.loads(json.dumps(o, default=str))
rep["streaming_cfg"] = plain(dict(cfg)) if hasattr(cfg, "items") else str(cfg)[:2000]

(GOLD / "inventory.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))
du = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
log(f"DONE — models/onnx total {du / 1e9:.2f} GB; inventory.json written")
