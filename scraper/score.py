"""Bewertung eines Inserats nach unseren Kriterien. Ergebnis: Punkte (0–100), Gründe, Warnungen.

"Hell" kann niemand automatisch sicher erkennen. Wir nähern uns an über Stockwerk und
Begriffe im Text. Mietdauer und Mietende werden aus dem Text gelesen und können danebenliegen.
Die Rangliste ist eine Vorauswahl, kein Urteil. Gewichtung mit Rouven besprochen am 21.12.2026.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from config import (MAX_TOTAL_DKK, EST_UTILITIES_DKK, MIN_ROOMS, MIN_M2, ZIP_SCORE,
                    ALLOWED_ZIPS, MOVE_IN_IDEAL, MOVE_IN_OK, MOVE_IN_ASSUMED, LEASE_END_OK,
                    MAX_NON_CANCEL_MONTHS, AREA_NAMES)

LIGHT_WORDS = [
    r"\blys\b", r"\blyse\b", r"\blyst\b", r"lysindfald", r"lysfyldt", r"masser af lys", r"sydvendt",
    r"vestvendt", r"syd-?vest", r"solrig", r"sol hele dagen", r"aftensol", r"morgensol", r"øverste etage",
    r"bright", r"sunny", r"light-filled", r"lots of light",
]
DARK_WORDS = [r"baghus", r"gårdhus", r"mørk", r"souterrain", r"kælderlejlighed", r"\bkld\b",
              r"ud til gården", r"gårdside", r"basement", r"dark"]
# Nur eine ganze Wohnung für uns zwei: keine WG, kein Zimmer, keine geteilte Küche/kein geteiltes Bad
SHARED_WORDS = [r"kollegie", r"ungdomsbolig", r"studiebolig", r"studielejlighed", r"kun for studerende",
                r"delelejlighed", r"deleværelse", r"værelse til leje", r"værelse udlejes", r"lejer et værelse",
                r"roommate", r"bofælle", r"\bshared\b", r"flatshare", r"room for rent", r"live-in landlord",
                r"udlejer bor", r"sammen med udlejer", r"bor selv i lejligheden"]
NO_OWN_KITCHEN_BATH = [r"fælles ?køkken", r"delt køkken", r"deler køkken", r"deles om køkken", r"køkken deles",
                       r"fælles ?bad\b", r"fælles ?badeværelse", r"delt bad", r"deler bad", r"deles om bad",
                       r"bad(?:eværelse)? deles", r"fælles ?toilet", r"uden køkken", r"intet køkken",
                       r"uden (?:eget )?bad", r"shared kitchen", r"shared bath"]
FURNISHED_WORDS = [r"(?<!u)møbleret", r"\bfurnished\b", r"fuldt møbleret", r"fully furnished"]
UNFURNISHED_WORDS = [r"umøbleret", r"unfurnished", r"ikke møbleret"]
BALCONY_WORDS = [r"altan", r"balkon", r"balcony"]
# "Funky features": je +4, zusammen höchstens +16
FEATURES = {
    "balcony": BALCONY_WORDS,
    "terrace": [r"terrasse", r"terasse", r"terrace"],
    "large windows": [r"store vinduer", r"store vinduespartier", r"gulv til loft", r"panoramavindue",
                      r"large windows", r"floor-to-ceiling"],
    "bay window": [r"karnap", r"bay window"],
    "fireplace": [r"\bpejs", r"brændeovn", r"fireplace", r"wood ?stove", r"wood-burning"],
    "high ceilings": [r"højt til loft", r"høje? lofter", r"loftshøjde", r"high ceilings?"],
    "view": [r"udsigt", r"panorama", r"\bview\b"],
    "garden": [r"egen have", r"privat have", r"adgang til (?:fælles )?have", r"fælles have", r"gårdhave",
               r"haveareal", r"\bgarden\b"],
}
WORKSPACE_WORDS = [r"kontor", r"arbejdsværelse", r"hjemmekontor", r"skrivebord", r"spisebord",
                   r"office", r"desk", r"home office", r"workspace"]

# --- Mietdauer aus Feld und Beschreibung
NUM_WORDS = {"en": 1, "et": 1, "ét": 1, "én": 1, "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6,
             "syv": 7, "otte": 8, "ni": 9, "ti": 10, "elleve": 11, "tolv": 12, "atten": 18,
             "fireogtyve": 24, "seksogtredive": 36}
_NUM = r"(\d{1,2}|" + "|".join(NUM_WORDS) + r")"
_UNIT = r"\s*(måneder|mdr\.?|år)\b"
MONTHS_DA = {"januar": 1, "jan": 1, "februar": 2, "feb": 2, "marts": 3, "mar": 3, "april": 4, "apr": 4,
             "maj": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7, "august": 8, "aug": 8, "september": 9,
             "sept": 9, "sep": 9, "oktober": 10, "okt": 10, "november": 11, "nov": 11, "december": 12,
             "dec": 12}
_MON = "(" + "|".join(sorted(MONTHS_DA, key=len, reverse=True)) + r")\b"
SHORT_RE = re.compile(r"under (?:ét|et|én|1) år|op til (?:ét|et|1) år|kortvarig|korttidsleje|"
                      r"max\.? ?\d+ ?måned", re.I)
UNLIMITED_RE = re.compile(r"ubegrænset|uden tidsbegrænsning|ikke tidsbegrænset|tidsubegrænset|"
                          r"unlimited|open-ended", re.I)
FIXED_RE = re.compile(r"tidsbegræns|tidsbestemt|fixed[- ]term", re.I)
DURATION_RE = re.compile(r"(?:tidsbegrænset|tidsbestemt|lejeperioden?(?: er)?:?|periode på|udlejes i)"
                         r"([^\n.;·]{0,50}?)\b" + _NUM + _UNIT, re.I)
# Dauer-Angaben, die kein festes Ende bedeuten (Mindestdauer, Bindung, Spanne, "1 år eller længere")
DURATION_SKIP = re.compile(r"binding|uopsig|opsig|depositum|forudbetal|ubegrænset|minimum|mindst|min\.|"
                           r"eller|ca\.|\d\s*[-–]\s*$", re.I)
END_CUE = r"(?:tidsbegrænset til|udløber|ophører|slutter|frem til|indtil|til og med|until)"
END_TEXT_RE = re.compile(END_CUE + r"\D{0,25}?(\d{1,2})\.?\s*" + _MON + r"\.?\s*(20\d\d)", re.I)
END_NUM_RE = re.compile(END_CUE + r"\D{0,25}?(\d{1,2})[./-](\d{1,2})[./-](20\d\d)", re.I)
END_MONTH_RE = re.compile(END_CUE + r"\D{0,25}?" + _MON + r"\s+(20\d\d)", re.I)
NON_CANCEL_RE = re.compile(r"(?:uopsigelig\w*|binding\w*)\D{0,40}?\b" + _NUM + _UNIT, re.I)


def _months(n: str, unit: str) -> int:
    v = int(n) if n.isdigit() else NUM_WORDS[n.lower()]
    return v * 12 if unit.lower() == "år" else v


def _add_months(d: date, m: int) -> date:
    y, mo = divmod(d.month - 1 + m, 12)
    return date(d.year + y, mo + 1, 1)


def lease_info(period: str, text: str, start: date) -> dict:
    """Liest Mietdauer, Mietende und Kündigungsverzicht so gut es geht aus Feld und Text."""
    p, t = (period or "").lower(), text
    info = {"short": False, "kind": None, "end": None, "non_cancel": None, "min_years": None}
    if SHORT_RE.search(p) or SHORT_RE.search(t):
        info["short"] = True
    m = NON_CANCEL_RE.search(t)
    if m:
        info["non_cancel"] = _months(m.group(1), m.group(2))
    # konkretes Enddatum im Text
    end = None
    for rx, kind in ((END_TEXT_RE, "text"), (END_NUM_RE, "num"), (END_MONTH_RE, "month")):
        m = rx.search(t)
        if not m:
            continue
        try:
            if kind == "text":
                end = date(int(m.group(3)), MONTHS_DA[m.group(2).lower()], int(m.group(1)))
            elif kind == "num":
                end = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            else:
                end = date(int(m.group(2)), MONTHS_DA[m.group(1).lower()], 1)
        except ValueError:
            end = None
        if end and end > start:
            break
        end = None
    # Dauer im Text ("tidsbegrænset i 7 måneder", "Lejeperioden er 3 år")
    months = None
    for m in DURATION_RE.finditer(t):
        before, gap, after = t[max(0, m.start() - 12):m.start()], m.group(1), t[m.end():m.end() + 16]
        if DURATION_SKIP.search(before + "|" + gap) or re.match(r"\s*(?:eller|og mere|\+)", after):
            continue
        n = _months(m.group(2), m.group(3))
        if "op til" in gap.lower():  # "op til 3 måneder" ist zu kurz, "op til 2 år" offen
            if n < 12:
                info["short"] = True
            continue
        months = n
        break
    if end or months:
        info["kind"] = "fixed"
        info["end"] = end or _add_months(start, months)
        if months and months < 12:
            info["short"] = True
    elif UNLIMITED_RE.search(p) or UNLIMITED_RE.search(t):
        info["kind"] = "unlimited"
    elif FIXED_RE.search(t):
        info["kind"] = "fixed"
    else:
        ym = re.match(r"(\d)\s*(?:\+|år og mere|\+ år)", p)
        if ym:
            info["min_years"] = int(ym.group(1))
    return info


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


def _mon(d: date) -> str:
    return d.strftime("%b %Y")


def evaluate(it: dict, now: datetime) -> dict:
    reasons, warnings = [], []
    text = " ".join(str(it.get(k) or "") for k in ("title", "description", "address")) + " " + \
        " ".join(it.get("flags") or [])
    low = text.lower()
    excluded = None

    # --- harte Filter
    rooms, m2, rent = it.get("rooms"), it.get("m2"), it.get("rent")
    if rooms is not None and rooms < MIN_ROOMS:
        excluded = "too few rooms"
    if m2 is not None and m2 < MIN_M2:
        excluded = excluded or "too small"
    zip_code = str(it.get("zip") or "")
    if zip_code and zip_code not in ALLOWED_ZIPS:
        excluded = excluded or "too far out"
    fl = it.get("floor")
    if fl == "0":
        fl = "st"
    if fl == "st":
        excluded = excluded or "ground floor/basement"
    if _any(SHARED_WORDS, low):
        excluded = excluded or "room/shared flat"
    if _any(NO_OWN_KITCHEN_BATH, low):
        excluded = excluded or "no own kitchen/bath"

    avail = _date(it.get("available"))
    if avail and not (MOVE_IN_OK[0] <= avail <= MOVE_IN_OK[1]):
        excluded = excluded or "move-in date outside Feb/Mar"
    start = avail if avail and avail >= MOVE_IN_OK[0] else MOVE_IN_ASSUMED
    period = it.get("period") or ""
    lease = lease_info(period, low, start)
    if lease["short"]:
        excluded = excluded or "lease too short"

    util = it.get("utilities")
    util_estimated = util is None
    total = (rent or 0) + (util if util is not None else EST_UTILITIES_DKK)
    if rent is None:
        excluded = excluded or "no price"
    elif total > MAX_TOTAL_DKK:
        excluded = excluded or "over budget"

    score = 0
    # --- Helligkeit (nice to have): Stockwerk + Begriffe
    if fl and str(fl).isdigit():
        f = int(fl)
        score += 3 if f == 1 else 6 if f == 2 else 9 if f <= 5 else 10
        reasons.append(f"floor {f}")
    else:
        warnings.append("floor unknown")
    light = _any(LIGHT_WORDS, low)
    if light:
        score += min(10, 4 * len(light))
        reasons.append("bright (per text)")
    if _any(DARK_WORDS, low):
        score -= 6
        warnings.append("may face courtyard")

    # --- möbliert (stark bevorzugt; unmöbliert nur bei sehr gutem Preis)
    furnished = it.get("furnished")
    if not furnished and _any(FURNISHED_WORDS, low) and not _any(UNFURNISHED_WORDS, low):
        furnished = True
    if furnished is None and _any(UNFURNISHED_WORDS, low):
        furnished = False
    photo = (it.get("photo") or {}).get("verdict")
    photo_tag = None
    if furnished:
        score += 25
        reasons.append("furnished")
    elif furnished is False:
        score -= 15
        warnings.append("unfurnished")
    elif photo == "furnished":  # Foto-Schätzung, Test 21.12.: trifft nur ca. 6 von 10 -> wenig Punkte
        score += 6
        photo_tag = "looks furnished (photos)"
        reasons.append(photo_tag)
    elif photo == "empty":  # Test 21.12.: 7 von 7 richtig
        score -= 12
        warnings.append("looks unfurnished (photos)")
    else:
        warnings.append("furnishing unclear")

    # --- besondere Features (Balkon, große Fenster, Erker, Kamin …)
    balcony = it.get("balcony")
    # "Altan/terasse" oder "altan eller terrasse" ist ein Feature, nicht zwei
    feat_text = re.sub(r"altan ?(?:/|eller) ?ter+asse", "altan", low)
    features = [name for name, words in FEATURES.items() if _any(words, feat_text)]
    if balcony and "balcony" not in features:
        features.insert(0, "balcony")
    if balcony is None and "balcony" in features:
        balcony = True
    if features:
        score += min(16, 4 * len(features))
        reasons += features

    # --- Größe / Arbeitsplatz
    if m2:
        score += 15 if m2 >= 100 else 10 if m2 >= 85 else 5 if m2 >= 70 else 0
    if rooms and rooms >= 3:
        score += 5
        reasons.append(f"{rooms} rooms")
    if _any(WORKSPACE_WORDS, low):
        score += 3

    # --- Lage
    score += ZIP_SCORE.get(zip_code, 0)

    # --- Einzug
    if avail and MOVE_IN_IDEAL[0] <= avail <= MOVE_IN_IDEAL[1]:
        score += 10
        reasons.append("move-in fits")

    # --- Mietdauer / Mietende (bestenfalls Aug. 2028)
    if lease["kind"] == "unlimited":
        score += 8
        reasons.append("open-ended lease")
    elif lease["kind"] == "fixed" and lease["end"]:
        end = lease["end"]
        if LEASE_END_OK[0] <= end <= LEASE_END_OK[1]:
            score += 8
            reasons.append(f"lease until {_mon(end)}")
        elif end < LEASE_END_OK[0]:
            score -= 5
            warnings.append(f"lease ends {_mon(end)}")
        else:
            score -= 5
            warnings.append(f"fixed lease until {_mon(end)}")
    elif lease["kind"] == "fixed":
        warnings.append("fixed-term, end unclear")
    elif lease["min_years"] and lease["min_years"] >= 2:
        warnings.append("check: lease 2+ years")
    if lease["non_cancel"] and lease["non_cancel"] > MAX_NON_CANCEL_MONTHS:
        score -= 5
        warnings.append(f"no notice for {lease['non_cancel']} months")

    # --- Preis: je 600 DKK unter Budget ein Punkt, höchstens 10
    if rent and total < MAX_TOTAL_DKK:
        score += min(10, (MAX_TOTAL_DKK - total) // 600)
    if util_estimated:
        warnings.append("utilities estimated")
    if not it.get("detail_url"):
        warnings.append("details in original listing only")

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
        "features": ([photo_tag] if photo_tag else []) + [f for f in features if f != "balcony"],
        "lease_end": lease["end"].isoformat() if lease["end"] else None,
        "area": area_name(zip_code),
        "reasons": reasons,
        "warnings": warnings,
        "new": is_new,
        "description": (it.get("description") or "")[:700],
    }
