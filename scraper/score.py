"""Bewertung eines Inserats nach unseren Kriterien. Ergebnis: Punkte (0–100), Gründe, Warnungen.

"Hell" kann niemand automatisch sicher erkennen. Wir nähern uns an über Stockwerk und
Begriffe im Text. Die Rangliste ist eine Vorauswahl, kein Urteil.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from config import (MAX_TOTAL_DKK, EST_UTILITIES_DKK, MIN_ROOMS, MIN_M2, ZIP_SCORE,
                    ALLOWED_ZIPS, MOVE_IN_IDEAL, MOVE_IN_OK, AREA_NAMES)

LIGHT_WORDS = [
    r"\blys\b", r"\blyse\b", r"\blyst\b", r"lysindfald", r"lysfyldt", r"masser af lys", r"sydvendt",
    r"vestvendt", r"syd-?vest", r"store vinduer", r"gulv til loft", r"panorama", r"udsigt",
    r"højt til loftet", r"solrig", r"sol hele dagen", r"aftensol", r"morgensol", r"øverste etage",
    r"tagterrasse", r"bright", r"sunny", r"light-filled", r"lots of light", r"large windows", r"view",
]
DARK_WORDS = [r"baghus", r"gårdhus", r"mørk", r"souterrain", r"kælderlejlighed", r"\bkld\b",
              r"ud til gården", r"gårdside", r"basement", r"dark"]
STUDENT_WORDS = [r"kollegie", r"ungdomsbolig", r"studiebolig", r"studielejlighed", r"kun for studerende",
                 r"delelejlighed", r"deleværelse", r"værelse til leje", r"roommate", r"bofælle",
                 r"\bshared\b", r"flatshare"]
FURNISHED_WORDS = [r"(?<!u)møbleret", r"\bfurnished\b", r"fuldt møbleret", r"fully furnished"]
UNFURNISHED_WORDS = [r"umøbleret", r"unfurnished", r"ikke møbleret"]
BALCONY_WORDS = [r"altan", r"balkon", r"terrasse", r"terasse", r"balcony", r"fransk altan"]
WORKSPACE_WORDS = [r"kontor", r"arbejdsværelse", r"hjemmekontor", r"skrivebord", r"spisebord",
                   r"office", r"desk", r"home office", r"workspace"]
SHORT_PERIOD = re.compile(r"under 1 år|1-?\s*6 m|[1-9] måned|6 måneder|kortvarig|max\.? ?\d+ ?måned", re.I)


def _any(words, text):
    return [w for w in words if re.search(w, text, re.I)]


def area_name(zip_code: str | None) -> str | None:
    if not zip_code or not zip_code.isdigit():
        return None
    z = int(zip_code)
    for (a, b), name in AREA_NAMES:
        if a <= z <= b:
            return name
    return None


def _date(s):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def evaluate(it: dict, now: datetime) -> dict:
    reasons, warnings = [], []
    text = " ".join(str(it.get(k) or "") for k in ("title", "description", "address")) + " " + \
        " ".join(it.get("flags") or [])
    low = text.lower()
    excluded = None

    # --- harte Filter
    rooms, m2, rent = it.get("rooms"), it.get("m2"), it.get("rent")
    if rooms is not None and rooms < MIN_ROOMS:
        excluded = "zu wenige Zimmer"
    if m2 is not None and m2 < MIN_M2:
        excluded = excluded or "zu klein"
    zip_code = str(it.get("zip") or "")
    if zip_code and zip_code not in ALLOWED_ZIPS:
        excluded = excluded or "Lage zu weit draußen"
    if it.get("floor") == "st":
        excluded = excluded or "Erdgeschoss/Souterrain"
    if _any(STUDENT_WORDS, low):
        excluded = excluded or "Student/WG"
    period = (it.get("period") or "")
    if SHORT_PERIOD.search(period):
        excluded = excluded or "Mietdauer zu kurz"

    util = it.get("utilities")
    util_estimated = util is None
    total = (rent or 0) + (util if util is not None else EST_UTILITIES_DKK)
    if rent is None:
        excluded = excluded or "kein Preis"
    elif total > MAX_TOTAL_DKK:
        excluded = excluded or "über Budget"

    score = 0
    # --- Helligkeit (wichtigstes Kriterium): Stockwerk + Begriffe
    fl = it.get("floor")
    if fl == "0":
        fl = "st"
    if fl == "st":
        excluded = excluded or "Erdgeschoss"
    if fl and str(fl).isdigit():
        f = int(fl)
        pts = 6 if f == 1 else 12 if f == 2 else 18 if f <= 5 else 20
        score += pts
        reasons.append(f"{f}. Stock")
    else:
        warnings.append("Stockwerk unbekannt")
    light = _any(LIGHT_WORDS, low)
    if light:
        score += min(15, 5 * len(light))
        reasons.append("Text: hell/Ausblick")
    dark = _any(DARK_WORDS, low)
    if dark:
        score -= 12
        warnings.append("Hinweis auf Hof/Hinterhaus")

    # --- möbliert (stark bevorzugt)
    furnished = it.get("furnished")
    if not furnished and _any(FURNISHED_WORDS, low) and not _any(UNFURNISHED_WORDS, low):
        furnished = True
    if furnished is None:
        if _any(UNFURNISHED_WORDS, low):
            furnished = False
        elif _any(FURNISHED_WORDS, low):
            furnished = True
    if furnished:
        score += 20
        reasons.append("möbliert")
    elif furnished is None:
        warnings.append("Möblierung unklar")

    # --- Balkon
    balcony = it.get("balcony")
    if balcony is None and _any(BALCONY_WORDS, low):
        balcony = True
    if balcony:
        score += 8
        reasons.append("Balkon/Terrasse")

    # --- Größe / Arbeitsplatz
    if m2:
        score += 10 if m2 >= 80 else 7 if m2 >= 65 else 3 if m2 >= 55 else 0
    if rooms and rooms >= 3:
        score += 5
        reasons.append(f"{rooms} Zimmer")
    if _any(WORKSPACE_WORDS, low):
        score += 3

    # --- Lage
    score += ZIP_SCORE.get(zip_code, 0)

    # --- Mietdauer / Einzug
    pl = period.lower()
    if any(w in pl for w in ("ubegrænset", "unlimited", "2 år", "3 år", "24 måneder")):
        score += 5
    elif "1 år" in pl or "12 måneder" in pl:
        warnings.append("Mietdauer evtl. nur 12 Monate")
    avail = _date(it.get("available"))
    if avail:
        if MOVE_IN_IDEAL[0] <= avail <= MOVE_IN_IDEAL[1]:
            score += 10
            reasons.append("Einzug passt")
        elif MOVE_IN_OK[0] <= avail <= MOVE_IN_OK[1]:
            score += 4
        elif avail < MOVE_IN_OK[0]:
            warnings.append("frei ab sofort/Jan.")
        else:
            warnings.append("Einzug spät")

    # --- Budget-Puffer
    if rent:
        if total <= MAX_TOTAL_DKK - 3000:
            score += 4
    if util_estimated:
        warnings.append("Nebenkosten geschätzt")
    if not it.get("detail_url"):
        warnings.append("Details nur im Original-Inserat")

    first = it.get("first_seen")
    is_new = False
    if first:
        try:
            is_new = (now - datetime.fromisoformat(first)).total_seconds() < 48 * 3600
        except ValueError:
            pass

    return {
        "excluded": excluded,
        "score": max(0, min(100, score)),
        "total": total if rent else None,
        "utilities_estimated": util_estimated,
        "furnished": furnished,
        "balcony": balcony,
        "area": area_name(zip_code),
        "reasons": reasons,
        "warnings": warnings,
        "new": is_new,
        "description": (it.get("description") or "")[:700],
    }
