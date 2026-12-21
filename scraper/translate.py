"""Offline-Übersetzung Dänisch -> Englisch mit dem freien Argos-/OPUS-MT-Modell (CTranslate2 + BPE).
Kein Account, kein API-Schlüssel. Das Modell (~70 MB) wird beim ersten Lauf geladen und im
GitHub-Actions-Cache gehalten.
"""
from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

import requests

MODEL_URL = "https://argos-net.com/v1/translate-da_en-1_9.argosmodel"
CACHE = Path(os.environ.get("ARGOS_DIR", Path.home() / ".cache" / "kbh-argos"))
_translator = None
_sp = None


def _load():
    global _translator, _sp
    if _translator:
        return
    import ctranslate2
    from argostranslate.tokenizer import BPETokenizer
    root = CACHE / "translate-da_en-1_9"
    if not (root / "model" / "model.bin").exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        pkg = CACHE / "da_en.argosmodel"
        with requests.get(MODEL_URL, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(pkg, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        zipfile.ZipFile(pkg).extractall(CACHE)
        pkg.unlink()
    _translator = ctranslate2.Translator(str(root / "model"), device="cpu",
                                         inter_threads=2, intra_threads=2)
    _sp = BPETokenizer(root / "bpe.model", "da", "en")


_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ0-9\"'(])|\n+")


def translate_many(texts: list[str]) -> list[str]:
    """Übersetzt mehrere Texte; Sätze werden gebündelt übersetzt (schneller)."""
    _load()
    sents, owners = [], []
    for i, t in enumerate(texts):
        for s in _SPLIT.split(t or ""):
            s = s.strip()
            letters = [c for c in s if c.isalpha()]
            if len(letters) > 8 and sum(c.isupper() for c in letters) / len(letters) > 0.7:
                s = s.capitalize()  # VERSALIEN-Überschriften übersetzt das Modell schlecht
            if s:
                sents.append(s)
                owners.append(i)
    if not sents:
        return ["" for _ in texts]
    tokens = [_sp.encode(s) for s in sents]
    res = _translator.translate_batch(tokens, beam_size=2, max_batch_size=32,
                                      max_decoding_length=256)
    out = [[] for _ in texts]
    for owner, r in zip(owners, res):
        out[owner].append(_sp.decode(r.hypotheses[0]))
    return [" ".join(x) for x in out]


def translate(text: str) -> str:
    return translate_many([text])[0]
