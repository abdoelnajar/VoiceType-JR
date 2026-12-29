"""Transcription worker: supports Hybrid Dual-Model (arabic-ft-v3 + large-v3-turbo),
Arabic-only, or Turbo-only. Stays warm for worker_idle_seconds, then exits so VRAM = 0.
Protocol (stdin -> stdout ASCII JSON lines):
  PREVIEW <npy_path>  -> fast preview (beam_size=1) -> {"status":"preview","text":"..."}
  <npy_path>          -> final pass (hybrid or single) -> {"status":"done","text":"...","language":"...","transcribe_seconds":X}
  CANCEL              -> {"status":"cancelled"}
  EXIT / EOF          -> exit(0), OS reclaims 100% of VRAM
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, setup_env, add_cuda_dlls, load_config, merge_hybrid  # noqa: E402

ARABIC_DIR = os.path.join(ROOT, "models", "arabic-ft-v3-ct2-int8")
TURBO_DIR = os.path.join(ROOT, "models", "large-v3-turbo")
HYBRID_TURBO_PROMPT = (
    "النهارده هنتكلم عن الـ project عشان نعمل sustainability و add value، "
    "ونعمل push للـ code على GitHub ونراجع الـ API والـ design في الـ meeting."
)


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def normalize_audio(audio, np):
    """Boost quiet laptop mic recordings safely so Whisper and Silero VAD hear clear speech."""
    if audio.size == 0:
        return audio, 1.0, 0.0
    raw_peak = float(np.max(np.abs(audio)))
    p995 = float(np.percentile(np.abs(audio), 99.5))
    if p995 < 0.002:
        return audio, 1.0, raw_peak
    gain = min(20.0, 0.55 / p995)
    if gain > 1.05:
        audio = np.clip(audio * gain, -1.0, 1.0).astype(np.float32)
    else:
        gain = 1.0
    return audio, round(gain, 2), round(raw_peak, 4)


def _model_exists(d):
    return os.path.isfile(os.path.join(d, "model.bin"))


def _resolve_mode(cfg):
    mode = (cfg.get("model_mode") or "").lower()
    if mode in ("hybrid", "arabic", "turbo"):
        pass
    else:
        md = (cfg.get("model_dir") or "").lower()
        mode = "turbo" if "turbo" in md else "arabic"
    has_ar = _model_exists(ARABIC_DIR)
    has_tb = _model_exists(TURBO_DIR)
    if mode == "hybrid" and not (has_ar and has_tb):
        return "arabic" if has_ar else "turbo"
    if mode == "arabic" and not has_ar and has_tb:
        return "turbo"
    if mode == "turbo" and not has_tb and has_ar:
        return "arabic"
    return mode


def _transcribe_one(model, audio, lang, beam_size, prompt, vad=True, min_sil=500, pad=250):
    kwargs = dict(
        language=lang,
        beam_size=beam_size,
        temperature=0.0,
        initial_prompt=prompt,
        vad_filter=vad,
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
    )
    if vad:
        kwargs["vad_parameters"] = {"threshold": 0.35, "min_silence_duration_ms": min_sil, "speech_pad_ms": pad}
    else:
        kwargs["compression_ratio_threshold"] = 2.4
    segs, info = model.transcribe(audio, **kwargs)
    return " ".join(s.text.strip() for s in segs).strip(), info.language, float(getattr(info, "language_probability", 0.0) or 0.0)


def main():
    setup_env(offline=True)
    add_cuda_dlls()
    cfg = load_config()
    mode = _resolve_mode(cfg)
    t0 = time.perf_counter()
    ar_model = None
    tb_model = None
    try:
        from faster_whisper import WhisperModel
        if mode in ("hybrid", "arabic"):
            ar_model = WhisperModel(ARABIC_DIR, device=cfg.get("device", "cuda"), compute_type="int8")
        if mode in ("hybrid", "turbo"):
            tb_model = WhisperModel(TURBO_DIR, device=cfg.get("device", "cuda"), compute_type="int8_float16")
    except Exception as e:
        send({"status": "error", "stage": "load", "error": repr(e)})
        return 1

    send({"status": "ready", "mode": mode, "load_seconds": round(time.perf_counter() - t0, 2)})

    import numpy as np

    while True:
        raw = sys.stdin.readline()
        if not raw:
            return 0
        line = raw.strip()
        if not line or line == "EXIT":
            return 0
        if line == "CANCEL":
            send({"status": "cancelled"})
            continue

        is_preview = line.startswith("PREVIEW ")
        path = line[8:].strip() if is_preview else line
        try:
            if not is_preview:
                try:
                    cfg = load_config()
                except Exception:
                    pass
            audio = np.load(path).astype(np.float32)
            audio, gain, raw_peak = normalize_audio(audio, np)
            t1 = time.perf_counter()
            lang_cfg = cfg.get("language") or None
            beam = int(cfg.get("beam_size", 5))
            user_prompt = cfg.get("initial_prompt") or None

            if is_preview:
                # Fast auto-detect single pass for live preview (handles pure English, pure Arabic, and mixed)
                pm = tb_model if tb_model is not None else ar_model
                p_lang = None if pm is tb_model else (lang_cfg or "ar")
                p_prompt = None if pm is tb_model else user_prompt
                text, _, _ = _transcribe_one(pm, audio, p_lang, beam_size=1, prompt=p_prompt, vad=True, min_sil=400, pad=200)
                send({"status": "preview", "text": text})
            elif mode == "hybrid" and ar_model is not None and tb_model is not None:
                # Step 1: Ultra-fast (~30ms) language check on Turbo (NO forced Arabic bias!)
                det_lang, det_prob = None, 0.0
                try:
                    dres = tb_model.detect_language(audio)
                    det_lang, det_prob = dres[0], float(dres[1])
                except Exception:
                    det_lang, det_prob = None, 0.0

                if det_lang == "en" and det_prob >= 0.68:
                    # Pure English (or strongly English-dominant): never force-translate to Arabic!
                    en_text, _, _ = _transcribe_one(tb_model, audio, "en", beam_size=beam, prompt=None, vad=True)
                    send({
                        "status": "done",
                        "mode": "hybrid-en",
                        "text": en_text,
                        "language": "en",
                        "lang_prob": round(det_prob, 2),
                        "gain": gain,
                        "raw_peak": raw_peak,
                        "transcribe_seconds": round(time.perf_counter() - t1, 2),
                    })
                else:
                    # Egyptian Arabic or Arabic+English code-switching: run Egyptian specialist + merge English terms
                    ar_text, ar_lang, _ = _transcribe_one(ar_model, audio, "ar", beam_size=beam, prompt=user_prompt, vad=True)
                    tb_prompt = user_prompt or HYBRID_TURBO_PROMPT
                    if HYBRID_TURBO_PROMPT not in (tb_prompt or ""):
                        tb_prompt = HYBRID_TURBO_PROMPT + " " + (tb_prompt or "")
                    tb_text, _, _ = _transcribe_one(tb_model, audio, "ar", beam_size=beam, prompt=tb_prompt, vad=True)
                    merged = merge_hybrid(ar_text, tb_text)
                    send({
                        "status": "done",
                        "mode": "hybrid",
                        "text": merged,
                        "language": ar_lang,
                        "lang_prob": round(det_prob, 2),
                        "gain": gain,
                        "raw_peak": raw_peak,
                        "transcribe_seconds": round(time.perf_counter() - t1, 2),
                    })
            elif tb_model is not None:
                text, lang, _ = _transcribe_one(tb_model, audio, None, beam_size=beam, prompt=None, vad=True)
                send({
                    "status": "done",
                    "mode": "turbo",
                    "text": text,
                    "language": lang,
                    "gain": gain,
                    "raw_peak": raw_peak,
                    "transcribe_seconds": round(time.perf_counter() - t1, 2),
                })
            else:
                text, lang, _ = _transcribe_one(ar_model, audio, lang_cfg or "ar", beam_size=beam, prompt=user_prompt, vad=True)
                send({
                    "status": "done",
                    "mode": "arabic",
                    "text": text,
                    "language": lang,
                    "gain": gain,
                    "raw_peak": raw_peak,
                    "transcribe_seconds": round(time.perf_counter() - t1, 2),
                })
        except Exception as e:
            if is_preview:
                send({"status": "preview", "text": ""})
            else:
                send({"status": "error", "stage": "transcribe", "error": repr(e)})


if __name__ == "__main__":
    sys.exit(main())
