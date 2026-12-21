"""Schätzt anhand der Inseratsfotos, ob eine Wohnung möbliert ist.

Läuft offline mit einem CLIP-Modell (open_clip, ViT-B-32), ohne API und ohne Kosten.
Das Modell vergleicht jedes Foto mit kurzen Beschreibungen ("möbliertes Wohnzimmer",
"leerer Raum", "Hausfassade" …). Fotos ohne Innenraum zählen nicht.

Grenzen: Möbel auf Fotos heißen nicht, dass sie mitvermietet werden (oft wohnt noch
jemand drin oder die Fotos sind gestellt). Deshalb ist das nur ein schwaches Signal;
was im Text steht, hat immer Vorrang.
"""
from __future__ import annotations

import hashlib
import io
import time

import requests

FURNISHED = [
    "a photo of a furnished living room with a sofa and a coffee table",
    "a photo of a furnished bedroom with a bed",
    "a photo of a dining room with a table and chairs",
    "a photo of a cozy furnished apartment interior",
]
EMPTY = [
    "a photo of an empty room with no furniture",
    "a photo of an empty unfurnished apartment with bare walls and a wooden floor",
    "a photo of a vacant room",
]
OTHER = [
    "a photo of a building facade",
    "a photo of a street",
    "a photo of a kitchen",
    "a photo of a bathroom",
    "a floor plan",
    "a map",
    "a photo of a courtyard or garden",
    "a photo of a staircase",
]

FURNISHED_MIN = 0.75   # Anteil "möbliert" unter den Innenraum-Fotos, ab dem wir "möbliert" sagen
EMPTY_MAX = 0.30       # darunter "leer"
MAX_IMAGES = 6

_model = None


def _load():
    global _model
    if _model is None:
        import open_clip
        import torch
        model, _, preprocess = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained="laion2b_s34b_b79k")
        model.eval()
        tokenizer = open_clip.get_tokenizer("ViT-B-32")
        prompts = FURNISHED + EMPTY + OTHER
        with torch.no_grad():
            t = model.encode_text(tokenizer(prompts))
            t /= t.norm(dim=-1, keepdim=True)
        _model = (model, preprocess, t)
    return _model


def images_key(urls: list[str]) -> str:
    return hashlib.sha1("|".join(urls).encode()).hexdigest()[:12]


def _fetch(session: requests.Session, url: str):
    from PIL import Image
    try:
        r = session.get(url, timeout=20)
        if r.status_code != 200:
            return None
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception:  # kaputtes Bild, Timeout …
        return None


def classify(urls: list[str], session: requests.Session) -> dict:
    """Ergebnis: {"verdict": "furnished" | "empty" | None, "share": 0..1 | None, "rooms": n, "seen": n}"""
    import torch
    model, preprocess, text = _load()
    imgs = []
    for u in urls[:MAX_IMAGES]:
        im = _fetch(session, u)
        time.sleep(0.2)
        if im is not None:
            imgs.append(im)
    if not imgs:
        return {"verdict": None, "share": None, "rooms": 0, "seen": 0}
    with torch.no_grad():
        f = model.encode_image(torch.stack([preprocess(i) for i in imgs]))
        f /= f.norm(dim=-1, keepdim=True)
        probs = (100.0 * f @ text.T).softmax(dim=-1)
    nf, ne = len(FURNISHED), len(EMPTY)
    shares = []
    for p in probs:
        pf, pe = float(p[:nf].sum()), float(p[nf:nf + ne].sum())
        po = 1.0 - pf - pe
        if pf + pe > po:  # Innenraum ohne Küche/Bad
            shares.append(pf / (pf + pe))
    if not shares:
        return {"verdict": None, "share": None, "rooms": 0, "seen": len(imgs)}
    share = sum(shares) / len(shares)
    verdict = "furnished" if share >= FURNISHED_MIN else "empty" if share <= EMPTY_MAX else None
    return {"verdict": verdict, "share": round(share, 2), "rooms": len(shares), "seen": len(imgs)}
