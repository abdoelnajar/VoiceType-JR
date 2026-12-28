"""Shared helpers for VoiceType. Fully portable: ROOT is derived from this file's location."""
import difflib
import json
import os
import re
import sys
import sysconfig

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP_DIR)
CONFIG_PATH = os.path.join(ROOT, "config.json")
TEMPLATE_CONFIG_PATH = os.path.join(ROOT, "config.template.json")
TMP_DIR = os.path.join(ROOT, "cache", "tmp")
LOG_DIR = os.path.join(ROOT, "logs")


def resolve_path(p):
    """Resolve relative paths (e.g. 'models\\arabic-ft-v3-ct2-int8') against ROOT."""
    if not p:
        return p
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(ROOT, p))


def setup_env(offline=True):
    """Point every cache/temp dir inside the install folder and (by default) forbid network access."""
    os.makedirs(TMP_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    os.environ["HF_HOME"] = os.path.join(ROOT, "cache", "hf")
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["TEMP"] = TMP_DIR
    os.environ["TMP"] = TMP_DIR
    if offline:
        os.environ["HF_HUB_OFFLINE"] = "1"


def add_cuda_dlls():
    """Make the bundled NVIDIA DLLs (cuBLAS, cuDNN) findable for both portable runtime and venv.
    Call BEFORE importing faster_whisper."""
    candidates = [
        os.path.join(os.path.dirname(sys.executable), "Lib", "site-packages", "nvidia"),
        os.path.join(ROOT, "runtime", "Lib", "site-packages", "nvidia"),
        os.path.join(sysconfig.get_paths().get("purelib", ""), "nvidia"),
    ]
    seen = set()
    found = []
    for nv in candidates:
        if not nv or not os.path.isdir(nv):
            continue
        nv_norm = os.path.normcase(os.path.abspath(nv))
        if nv_norm in seen:
            continue
        seen.add(nv_norm)
        for name in sorted(os.listdir(nv)):
            d = os.path.join(nv, name, "bin")
            if os.path.isdir(d):
                os.add_dll_directory(d)
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
                found.append(d)
    return found


def load_config():
    path = CONFIG_PATH if os.path.isfile(CONFIG_PATH) else TEMPLATE_CONFIG_PATH
    with open(path, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if cfg.get("model_dir"):
        cfg["model_dir"] = resolve_path(cfg["model_dir"])
    return cfg


def clean_punctuation(text):
    """Fix doubled Arabic/Latin punctuation (e.g. 'ألو،،' -> 'ألو،') and stray spaces."""
    if not text:
        return text
    text = re.sub(r"([،,;:\؟!?])\s*\1+", r"\1", text)
    text = re.sub(r"\.{4,}", "...", text)
    text = re.sub(r"(?<!\.)\.\.(?!\.)", ".", text)
    text = re.sub(r"\s+([,.،؛؟!?])", r"\1", text)
    text = re.sub(r"([،؛؟!?])([^\s,.،؛؟!?\"'»)])", r"\1 \2", text)
    text = re.sub(r"^(?:[,.،؛]+\s*)+", "", text)
    return " ".join(text.split())


def remove_filler_words(text, fillers):
    """Remove standalone spoken hesitation words without touching real words."""
    if not text or not fillers:
        return text
    escaped = [re.escape(w.strip()) for w in fillers if w and w.strip()]
    if not escaped:
        return text
    escaped.sort(key=len, reverse=True)
    pattern = r"(?<!\w)(?:" + "|".join(escaped) + r")(?!\w)"
    text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    return clean_punctuation(text)


def apply_replacements(text, replacements):
    """Custom dictionary: longest keys first, then clean punctuation."""
    for src in sorted(replacements, key=len, reverse=True):
        text = text.replace(src, replacements[src])
    return clean_punctuation(text)


def _has_latin(token):
    return bool(re.search(r"[A-Za-z]", token))


def _has_arabic(token):
    return bool(re.search(r"[\u0600-\u06FF]", token))


def _norm_tok(t):
    t = re.sub(r"[^\w\u0600-\u06FF]", "", t).lower()
    t = re.sub(r"[\u064B-\u0652\u0640]", "", t)
    return re.sub("[إأآ]", "ا", t).replace("ة", "ه").replace("ى", "ي")


def merge_hybrid(ar_text, turbo_text):
    """Combine Egyptian Arabic strength of arabic-ft-v3 with English tech accuracy of large-v3-turbo.
    Base sentence comes from arabic-ft-v3; wherever turbo outputs real Latin/English words
    corresponding to Arabic-transliterated tokens, substitute turbo's English terms cleanly."""
    ar_text = (ar_text or "").strip()
    turbo_text = (turbo_text or "").strip()
    if not ar_text:
        return clean_punctuation(turbo_text)
    if not turbo_text:
        return clean_punctuation(ar_text)
    # If turbo didn't find any Latin/English words, keep the superior Egyptian Arabic transcript.
    if not _has_latin(turbo_text):
        return clean_punctuation(ar_text)

    ar_toks = ar_text.split()
    tb_toks = turbo_text.split()
    ar_norm = [_norm_tok(t) for t in ar_toks]
    tb_norm = [_norm_tok(t) for t in tb_toks]

    sm = difflib.SequenceMatcher(None, ar_norm, tb_norm, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        ar_span = ar_toks[i1:i2]
        tb_span = tb_toks[j1:j2]
        if tag == "equal":
            out.extend(ar_span)
        elif tag == "replace":
            # Prefer turbo's span if it contains English words replacing Arabic phonetic transliteration
            tb_latin = sum(1 for t in tb_span if _has_latin(t))
            ar_latin = sum(1 for t in ar_span if _has_latin(t))
            if tb_latin > ar_latin and len(tb_span) <= max(4, len(ar_span) + 2):
                # Preserve leading "الـ" feel when replacing a single Arabic "ال..." noun with English
                if (len(ar_span) == 1 and ar_span[0].startswith("ال") and len(tb_span) == 1
                        and _has_latin(tb_span[0]) and not _has_arabic(tb_span[0])):
                    out.append("الـ " + tb_span[0])
                else:
                    out.extend(tb_span)
            else:
                out.extend(ar_span)
        elif tag == "delete":
            out.extend(ar_span)
        elif tag == "insert":
            # Only insert English tokens from turbo if ar genuinely skipped them
            for tok in tb_span:
                if _has_latin(tok):
                    out.append(tok)
    return clean_punctuation(" ".join(out))
