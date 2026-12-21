"""Sammelt Mietwohnungen in Kopenhagen von EDC (inkl. Boligportal-Feed) und Lejebolig,
filtert nach unseren Vorgaben, bewertet sie und schreibt das Ergebnis verschlüsselt nach docs/data.enc.

Aufruf:  DATA_PASSWORD=... python scraper/scrape.py
Ohne DATA_PASSWORD wird nur docs/data.local.json geschrieben (zum Testen, nicht committen).
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from config import (
    MAX_TOTAL_DKK, MIN_ROOMS, MIN_M2, EST_UTILITIES_DKK, AREAS_EDC, AREAS_LEJEBOLIG,
    ZIP_SCORE, ALLOWED_ZIPS, MOVE_IN_IDEAL, MOVE_IN_OK,
)
from score import evaluate

try:
    import photos
except ImportError:  # ohne Bildmodell läuft alles wie bisher
    photos = None

ROOT = Path(__file__).resolve().parent.parent
DATA_ENC = ROOT / "docs" / "data.enc"
DATA_LOCAL = ROOT / "docs" / "data.local.json"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
DELAY = float(os.environ.get("SCRAPE_DELAY", "1.2"))
DETAIL_TTL = timedelta(days=14)         # Detailseiten nur neu laden, wenn älter als 14 Tage
MAX_DETAILS_PER_RUN = int(os.environ.get("MAX_DETAILS", "150"))
NOW = datetime.now(timezone.utc)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "da,en;q=0.8"})
log_lines: list[str] = []


def log(msg: str) -> None:
    print(msg, flush=True)
    log_lines.append(msg)


def get(url: str, **kw) -> requests.Response | None:
    time.sleep(DELAY)
    try:
        r = session.get(url, timeout=30, **kw)
    except requests.RequestException as e:
        log(f"ERROR {url}: {e}")
        return None
    if r.status_code != 200:
        log(f"HTTP {r.status_code} {url}")
        return None
    return r


def text_of(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"<script.*?</script>|<style.*?</style>", "", fragment, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    return re.sub(r"[ \t]+", " ", t).strip()


def num(s) -> int | None:
    if s is None:
        return None
    m = re.search(r"\d[\d.]*", str(s))
    return int(m.group(0).replace(".", "")) if m else None


# --------------------------------------------------------------------------- Verschlüsselung

def _key(password: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=250_000).derive(password.encode())


def encrypt(obj, password: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(_key(password, salt)).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": 250_000, "salt": b(salt), "iv": b(iv), "ct": b(ct)}


def decrypt(blob: dict, password: str):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    d = lambda x: base64.b64decode(x)
    pt = AESGCM(_key(password, d(blob["salt"]))).decrypt(d(blob["iv"]), d(blob["ct"]), None)
    return json.loads(pt)


def load_previous(password: str | None) -> dict:
    try:
        if password and DATA_ENC.exists():
            return decrypt(json.loads(DATA_ENC.read_text()), password)
        if DATA_LOCAL.exists():
            return json.loads(DATA_LOCAL.read_text())
    except Exception as e:  # falsches Passwort o. Ä.: neu anfangen
        log(f"Previous data unreadable ({e}), starting fresh")
    return {}


# --------------------------------------------------------------------------- EDC

def edc_json_blocks(page: str):
    for m in re.findall(r'<script type="application/json">(.*?)</script>', page, re.S):
        try:
            yield json.loads(m)
        except ValueError:
            continue


def floor_from_address(addr: str) -> str | None:
    """'Aldersrogade 5, 4. 3' -> '4', 'Husumgade 2. sal' -> '2', 'Xvej 3, st. tv' -> 'st'."""
    a = addr.lower()
    if re.search(r"(,|\s)\s*(st\.?|stuen|kl\.?|kld\.?|kælder|souterrain)(\s|$|,)", a):
        return "st"
    m = re.search(r"(\d{1,2})\.\s*sal", a) or re.search(r",\s*(\d{1,2})\.", a)
    if not m:
        return None
    return "st" if m.group(1) == "0" else m.group(1)


def scrape_edc() -> list[dict]:
    out: dict[str, dict] = {}
    for slug in AREAS_EDC:
        page_no, pages = 1, 1
        while page_no <= pages and page_no <= 15:
            r = get(f"https://www.edc.dk/lejebolig/lejlighed/{slug}/?side={page_no}")
            if not r:
                break
            data = next((b for b in edc_json_blocks(r.text) if "initialCases" in b), None)
            if not data:
                log(f"EDC {slug}: no data found")
                break
            ic = data["initialCases"]
            pages = ic.get("totalPages") or 1
            for it in ic.get("items", []):
                url = it.get("urlPath", "")
                ext = it.get("source", "EDC") != "EDC"
                if not url.startswith("http"):
                    url = "https://www.edc.dk" + url
                area_m2 = (it.get("livingArea") or {}).get("value")
                rooms = (it.get("rooms") or {}).get("value")
                if ext and not area_m2:
                    m = re.search(r"/(\d+)m2-(\d+)-", url)
                    if m:
                        area_m2, rooms = int(m.group(1)), rooms or int(m.group(2))
                imgs = it.get("images") or []
                img = next((i["src"] for i in imgs if "620x" in i["src"] or "400x" in i["src"]),
                           imgs[-1]["src"] if imgs else None)
                src = it.get("source", "EDC")
                lid = f"edc:{it['caseNumber']}"
                out[lid] = {
                    "id": lid,
                    "source": "Boligportal (via EDC)" if "boligportal" in src else (src if ext else "EDC"),
                    "url": url.split("?EDC=")[0] if "boligportal" in url else url,
                    "detail_url": None if ext else url,
                    "address": it.get("address"),
                    "zip": str(it.get("zipCode") or ""),
                    "city": it.get("city"),
                    "rent": (it.get("rent") or {}).get("value"),
                    "m2": area_m2,
                    "rooms": rooms,
                    "floor": floor_from_address(it.get("address") or ""),
                    "image": img,
                }
            page_no += 1
        log(f"EDC {slug}: {len(out)} listings so far")
    return list(out.values())


def edc_detail(item: dict) -> dict:
    r = get(item["detail_url"])
    if not r:
        return {}
    d = next((b for b in edc_json_blocks(r.text) if "propertyFacts" in b), None)
    if not d:
        return {}
    facts = {}
    for grp in d.get("propertyFacts") or []:
        for f in grp.get("facts") or grp.get("items") or []:
            facts[f.get("type") or f.get("caseFactsKey")] = f.get("value")
    util = sum(num(facts.get(k)) or 0 for k in
               ("consumptionHeating", "consumptionWater", "consumptionElectricity",
                "consumptionOther", "antenna", "internetConnection"))
    avail = facts.get("availableFrom")
    avail_iso = None
    if avail:
        m = re.match(r"(\d+)/(\d+)/(\d{4})", avail)
        if m:
            avail_iso = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    desc = text_of(d.get("description") or "")
    return {
        "title": d.get("headline"),
        "description": desc[:2500],
        "utilities": util if util else None,
        "balcony": {"Ja": True, "Nej": False}.get(facts.get("balcony")),
        "elevator": {"Ja": True, "Nej": False}.get(facts.get("elevator")),
        "period": facts.get("rentPeriod"),
        "available": avail_iso,
        "deposit": facts.get("depositType_Deposit"),
        "lat": (d.get("geoCoordinates") or {}).get("latitude"),
        "lon": (d.get("geoCoordinates") or {}).get("longitude"),
    }


# --------------------------------------------------------------------------- Lejebolig

def parse_lejebolig_cards(page: str) -> list[dict]:
    res = []
    for m in re.finditer(r'<a href="(/lejebolig/(\d+)/[^"]+)" id="lease-\d+" class="lease-info"(.*?)</a>', page, re.S):
        path, lid, body = m.group(1), m.group(2), m.group(3)
        # Bild steht im Block davor
        start = page.rfind('class="lease-item', 0, m.start())
        before = page[start:m.start()]
        img = re.search(r'data-lazy-bg="([^"]+)"', before)
        sub = re.search(r'lease-sub-header"><div>([^<]+)', body)
        rent = re.search(r'class="rent[^"]*"><div>([\d.]+)', body)
        specs = re.findall(r'<span>([^<]+)</span>', body)
        title = re.search(r"<h2>(.*?)</h2>", body, re.S)
        res.append({
            "id": f"lb:{lid}",
            "source": "Lejebolig",
            "url": "https://www.lejebolig.dk" + path,
            "detail_url": "https://www.lejebolig.dk" + path,
            "title": html.unescape(title.group(1)).strip() if title else None,
            "subheader": html.unescape(sub.group(1)).strip() if sub else "",
            "rent": num(rent.group(1)) if rent else None,
            "m2": num(specs[0]) if len(specs) > 0 else None,
            "rooms": num(specs[1]) if len(specs) > 1 else None,
            "period": html.unescape(specs[2]).strip() if len(specs) > 2 else None,
            "image": img.group(1).replace(".webp", ".jpg") if img else None,
        })
    return res


def scrape_lejebolig() -> list[dict]:
    out: dict[str, dict] = {}
    for slug in AREAS_LEJEBOLIG:
        session.cookies.clear()
        r = get(f"https://www.lejebolig.dk/lejeboliger/koebenhavn/alle-vaerelser/{slug}")
        if not r:
            continue
        total = num(re.search(r"→\s*([\d.]+) ledige", r.text).group(1)) if re.search(r"→\s*([\d.]+) ledige", r.text) else 0
        cards = parse_lejebolig_cards(r.text)
        seen = {c["id"] for c in cards}
        for c in cards:
            out.setdefault(c["id"], c)
        for _ in range(12):  # "Vis flere boliger"
            if len(seen) >= total:
                break
            mr = get("https://www.lejebolig.dk/Hunter/MoreResultsV2?isCitySearch=False",
                     headers={"X-Requested-With": "XMLHttpRequest"})
            if not mr:
                break
            more = [c for c in parse_lejebolig_cards(mr.text) if c["id"] not in seen]
            if not more:
                break
            for c in more:
                seen.add(c["id"])
                out.setdefault(c["id"], c)
        log(f"Lejebolig {slug}: read {len(seen)} of {total}, total {len(out)}")
    return list(out.values())


DA_MONTHS = {"januar": 1, "februar": 2, "marts": 3, "april": 4, "maj": 5, "juni": 6, "juli": 7,
             "august": 8, "september": 9, "oktober": 10, "november": 11, "december": 12}


def lejebolig_detail(item: dict) -> dict:
    r = get(item["detail_url"])
    if not r:
        return {}
    p = r.text
    h2 = re.search(r'<h2 class="unstyled">(.*?)</h2>', p, re.S)
    head = html.unescape(h2.group(1)).strip() if h2 else ""
    # "Vangedevej, Gentofte - 1. tv"
    floor = None
    fm = re.search(r"-\s*(.+)$", head)
    if fm:
        fl = fm.group(1).lower()
        if re.match(r"(st|stuen|kl|kld|kælder|souterrain)\b", fl):
            floor = "st"
        else:
            n = re.match(r"(\d{1,2})\.", fl)
            floor = n.group(1) if n else None
            if floor == "0":
                floor = "st"
    zipm = re.search(r'id="subarea-search"><a [^>]*>Boliger til leje i (\d{4})', p)
    dl = dict((text_of(a), text_of(b)) for a, b in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", p, re.S))
    flags = [text_of(x) for x in re.findall(r"<li>(.*?)</li>",
                                            (re.search(r'<ul id="lease-flags">(.*?)</ul>', p, re.S) or [None, ""])[1], re.S)]
    desc_m = re.search(r"</dl>(.*?)<ul id=\"lease-flags\">", p, re.S) or re.search(r"</dl>(.*?)<section", p, re.S)
    desc = text_of(desc_m.group(1)) if desc_m else ""
    desc = re.sub(r"^\s*Kontakt udlejer\s*", "", desc)
    util = None
    um = re.search(r"A/C-forbrug:\s*([^<]*?)\s*<", p)
    if um and num(um.group(1)):
        util = num(um.group(1))
    avail = None
    am = re.search(r"Ledig:\s*(?:<[^>]+>)?\s*([^<]+)", p)
    if am:
        s = am.group(1).strip().lower()
        dm = re.search(r"(\d{1,2})\.\s*([a-zæø]+)\s*(\d{4})", s)
        if dm and dm.group(2) in DA_MONTHS:
            avail = f"{dm.group(3)}-{DA_MONTHS[dm.group(2)]:02d}-{int(dm.group(1)):02d}"
        else:
            dm = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s)
            if dm:
                y = int(dm.group(3)); y = y + 2000 if y < 100 else y
                avail = f"{y}-{int(dm.group(2)):02d}-{int(dm.group(1)):02d}"
    furnished = None
    if any("møbleret" in f.lower() and "ikke" not in f.lower() for f in flags):
        furnished = True
    elif flags:  # Lejebolig nennt "udlejes møbleret" nur, wenn es zutrifft
        furnished = False
    imgs = re.findall(r'<meta property="og:image" content="([^"]+)"', p)
    street = head.split(" - ")[0].strip() if head else None
    return {
        "address": street,
        "zip": zipm.group(1) if zipm else None,
        "floor": floor,
        "period": dl.get("Lejeperiode") or item.get("period"),
        "description": desc[:2500],
        "flags": flags,
        "balcony": True if any("altan" in f.lower() or "terasse" in f.lower() or "terrasse" in f.lower() for f in flags) else None,
        "furnished": furnished,
        "utilities": util,
        "available": avail,
        "image": imgs[0] if imgs else item.get("image"),
        "images": [i.replace("_large.jpg", "_thumb.webp") for i in imgs[:6]],
    }


PERIODS = {"ubegrænset": "unlimited lease", "1 år og mere": "1 year+", "2 år og mere": "2 years+",
           "under 1 år": "under 1 year", "1-2 år": "1–2 years", "2-3 år": "2–3 years",
           "1 år": "1 year", "2 år": "2 years", "3 år": "3 years"}


def period_en(p):
    if not p:
        return p
    k = p.strip().lower()
    if k in PERIODS:
        return PERIODS[k]
    k = re.sub(r"\bår\b", "years", k)
    k = re.sub(r"\bmåneder\b|\bmdr\.?", "months", k)
    k = k.replace(" og mere", "+").replace("min.", "min").replace("ubegrænset", "unlimited")
    return k


# --------------------------------------------------------------------------- Vorfilter

LEJEBOLIG_AREA_OK = ("københavn", "frederiksberg", "nørrebro", "østerbro", "vesterbro", "valby",
                     "nordhavn", "amager", "christianshavn", "indre by", "hellerup", "islands brygge",
                     "sydhavn", "ørestad", "nordvest", "bispebjerg")


def prefilter(it: dict) -> bool:
    rooms, rent = it.get("rooms"), it.get("rent")
    if rooms is not None and rooms < MIN_ROOMS:
        return False
    if rent is not None and rent > MAX_TOTAL_DKK:
        return False
    if it.get("floor") == "st":
        return False
    if it.get("m2") is not None and it["m2"] < MIN_M2:
        return False
    if it.get("zip") and it["zip"] not in ALLOWED_ZIPS:
        return False
    sub = (it.get("subheader") or "").lower()
    if it["source"] == "Lejebolig":
        if sub and not sub.startswith(("lejlighed", "rækkehus", "hus")):
            return False
        if sub and not any(a in sub for a in LEJEBOLIG_AREA_OK):
            return False
    return True


# --------------------------------------------------------------------------- Fotos

MAX_PHOTO_LISTINGS = int(os.environ.get("MAX_PHOTO_LISTINGS", "400"))


def photo_furnished(results: list[dict], candidates: list[dict], prev_items: dict) -> None:
    by_id = {it["id"]: it for it in candidates}
    todo, reused = [], 0
    for r in results:
        urls = r.get("images") or ([r["image"]] if r.get("image") else [])
        if not urls:
            continue
        key = photos.images_key(urls) if photos else None
        old = prev_items.get(r["id"], {}).get("photo")
        if old and old.get("key") == key:
            r["photo"] = by_id[r["id"]]["photo"] = old
            reused += 1
        elif r.get("furnished") is None:
            todo.append((r, urls, key))
    done = 0
    if photos and todo:
        try:
            img_session = requests.Session()
            img_session.headers.update({"User-Agent": UA})
            for r, urls, key in todo[:MAX_PHOTO_LISTINGS]:
                res = photos.classify(urls, img_session)
                res["key"] = key
                r["photo"] = by_id[r["id"]]["photo"] = res
                done += 1
        except Exception as e:  # Modell fehlt o. Ä.: ohne Fotos weitermachen
            log(f"Photo check failed: {e!r}")
    log(f"Photo check: {done} new, {reused} cached, {max(0, len(todo) - done)} pending")
    stats = {}
    for r in results:
        if r.get("photo") and r.get("furnished") is None:
            v = r["photo"].get("verdict") or "unclear"
            stats[v] = stats.get(v, 0) + 1
            r.update(evaluate({**r["_src"], "photo": r["photo"]}, NOW))
    log(f"Photo verdicts: {stats}")

    # Kontrolle: Wie gut trifft die Foto-Schätzung, wo der Text es weiß? (nur auf Wunsch)
    n_eval = int(os.environ.get("PHOTO_EVAL", "0") or 0)
    if photos and n_eval:
        known = [r for r in results if r.get("furnished") is not None and (r.get("images") or r.get("image"))]
        known = [r for r in known if r["furnished"]][:n_eval // 2] + \
                [r for r in known if not r["furnished"]][:n_eval // 2]
        img_session = requests.Session()
        img_session.headers.update({"User-Agent": UA})
        tally = {}
        for r in known:
            urls = r.get("images") or [r["image"]]
            res = photos.classify(urls, img_session)
            k = ("text furnished" if r["furnished"] else "text unfurnished", res["verdict"] or "unclear")
            tally[k] = tally.get(k, 0) + 1
            log(f"EVAL {r['id']} text={r['furnished']} photo={res}")
        log(f"Photo eval: {tally}")


# --------------------------------------------------------------------------- Hauptablauf

def main() -> int:
    password = os.environ.get("DATA_PASSWORD")
    prev = load_previous(password)
    prev_items = {i["id"]: i for i in prev.get("all", [])}

    raw = []
    for name, fn in (("EDC", scrape_edc), ("Lejebolig", scrape_lejebolig)):
        try:
            raw += fn()
        except Exception as e:  # eine kaputte Quelle soll den Rest nicht stoppen
            log(f"Source {name} failed: {e!r}")
    log(f"Raw listings: {len(raw)}")

    if not raw and prev_items:
        log("No new data, keeping previous state")
        return 1

    candidates = [i for i in raw if prefilter(i)]
    log(f"After pre-filter: {len(candidates)}")

    def pre_rank(it):  # vielversprechende zuerst mit Details versorgen
        old = prev_items.get(it["id"], {})
        has = 1 if old.get("detail") else 0
        fl = it.get("floor")
        return (has, -ZIP_SCORE.get(str(it.get("zip") or ""), 5), -(int(fl) if fl and fl.isdigit() else 1),
                -(it.get("m2") or 0))
    candidates.sort(key=pre_rank)

    details_loaded = 0
    for it in candidates:
        old = prev_items.get(it["id"], {})
        it["first_seen"] = old.get("first_seen") or NOW.isoformat()
        cached = old.get("detail")
        fresh = old.get("detail_at") and NOW - datetime.fromisoformat(old["detail_at"]) < DETAIL_TTL
        if it["id"].startswith("lb:") and "images" not in (cached or {}):
            fresh = False  # ältere Details ohne Fotoliste einmal neu laden
        if it.get("detail_url") and (not cached or not fresh) and details_loaded < MAX_DETAILS_PER_RUN:
            fn = edc_detail if it["id"].startswith("edc:") else lejebolig_detail
            det = fn(it)
            details_loaded += 1
            if det:
                it["detail"], it["detail_at"] = det, NOW.isoformat()
        elif cached:
            it["detail"], it["detail_at"] = cached, old.get("detail_at")

    log(f"Detail pages loaded: {details_loaded}")

    results = []
    for it in candidates:
        merged = {**it, **{k: v for k, v in (it.get("detail") or {}).items() if v not in (None, "", [])}}
        if not merged.get("zip"):
            continue  # Lage noch unbekannt (Details folgen in einem späteren Lauf)
        ev = evaluate(merged, NOW)
        if ev["excluded"]:
            continue
        src = dict(merged)
        merged.update(ev)
        merged["_src"] = src
        merged.pop("detail", None)
        merged.pop("detail_at", None)
        results.append(merged)

    results.sort(key=lambda x: (-x["score"], x.get("total") or 99999))
    log(f"Matches: {len(results)}")

    # --- Möbel auf den Fotos schätzen (nur wo der Text nichts sagt; Ergebnis pro Inserat gecacht)
    photo_furnished(results, candidates, prev_items)
    results.sort(key=lambda x: (-x["score"], x.get("total") or 99999))

    # --- Beschreibungen ins Englische (offline, mit Cache pro Inserat)
    by_id = {it["id"]: it for it in candidates}
    todo = []
    for r in results:
        da = re.sub(r"\s+", " ", re.sub(r"^\s*Kontakt udlejer\s*", "", r.get("description") or "")).strip()
        h = hashlib.sha1(da.encode()).hexdigest()[:12]
        old = prev_items.get(r["id"], {})
        if old.get("desc_hash") == h and old.get("desc_en") is not None:
            r["description"] = old["desc_en"]
        else:
            todo.append((r, da, h))
        by_id[r["id"]]["desc_hash"] = h
        r["period"] = period_en(r.get("period"))
    if todo:
        try:
            from translate import translate_many
            en = translate_many([da for _, da, _ in todo])
            for (r, _, h), t in zip(todo, en):
                r["description"] = t
            log(f"Translated descriptions: {len(todo)}")
        except Exception as e:
            log(f"Translation failed ({e!r}), showing Danish text")
            for r, da, _ in todo:
                r["description"] = da
                by_id[r["id"]]["desc_hash"] = None
    for r in results:
        by_id[r["id"]]["desc_en"] = r["description"]

    payload = {
        "updated": NOW.isoformat(),
        "criteria": {"max_total_dkk": MAX_TOTAL_DKK, "min_rooms": MIN_ROOMS, "min_m2": MIN_M2,
                     "est_utilities_dkk": EST_UTILITIES_DKK},
        "results": [{k: v for k, v in r.items() if k not in ("detail_url", "subheader", "_src", "images")} for r in results],
        "all": [{k: it.get(k) for k in ("id", "first_seen", "detail", "detail_at", "desc_hash", "desc_en",
                                         "photo")}
                for it in candidates],
        "log": log_lines[-60:],
    }
    if password:
        DATA_ENC.write_text(json.dumps(encrypt(payload, password)))
        log(f"written: {DATA_ENC.name}")
    else:
        DATA_LOCAL.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
        print(f"geschrieben: {DATA_LOCAL} (unverschlüsselt, nur lokal)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
