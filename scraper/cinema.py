"""Kinoprogramm: ausgewählte Programmkinos in Kopenhagen, nächste 7 Tage.

Quellen
- kino.dk: dieselbe Schnittstelle, aus der kino.dk seine Kinoseiten lädt (robots.txt erlaubt
  das Abrufen, Crawl-delay 2). Übernommen werden nur Fakten (Titel, Zeit, Sprache, Untertitel,
  Format, Ticket-Link), keine Poster und keine Texte.
- Cinemateket: die Programm-Schnittstelle, aus der dfi.dk sein Programm lädt.

Schreibt docs/cinema.json (öffentliche Programmdaten, deshalb unverschlüsselt).
Schlägt eine Quelle fehl, bleiben deren Vorstellungen aus dem letzten Stand erhalten.

Aufruf:  python scraper/cinema.py
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "cinema.json"
CPH = ZoneInfo("Europe/Copenhagen")
DAYS = 7
DELAY = 2.0  # kino.dk robots.txt: Crawl-delay 2

KINO_API = "https://kinodk-movieinfoqs.azurewebsites.net/graphql"
DFI_API = "https://data.dfi.dk/v2/cinemateket/Program"
DFI_EVENT = "https://www.dfi.dk/cinemateket/biograf/events/event/"

# key: (firmId bei kino.dk oder None, Name, Viertel, Website, nur Vorstellungen auf Film?)
CINEMAS = {
    "cinemateket": dict(firm=None, name="Cinemateket", area="Indre By",
                        url="https://www.dfi.dk/cinemateket/biograf"),
    "grand": dict(firm=9, name="Grand Teatret", area="Indre By", url="https://grandteatret.dk"),
    "vestervovvov": dict(firm=5, name="Vester Vov Vov", area="Vesterbro", url="https://vestervovvov.dk"),
    "empire": dict(firm=6, name="Empire Bio", area="Nørrebro",
                   url="https://kino.dk/biografer/empire-bio"),
    "gloria": dict(firm=7, name="Gloria", area="Rådhuspladsen", url="https://kino.dk/biografer/gloria-biograf"),
    "imperial": dict(firm=19, name="Imperial", area="Vesterbro",
                     url="https://kino.dk/biografer/imperial", film_only=True),
    "huset": dict(firm=None, name="Husets Biograf", area="Indre By",
                  url="https://www.facebook.com/HusetsBiograf/events/", link_only=True,
                  note="16mm/35mm, cult nights. Programme only on Facebook."),
}

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Safari/605.1.15")
session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept": "application/json"})
log_lines: list[str] = []


def log(msg: str) -> None:
    print(msg, flush=True)
    log_lines.append(msg)


# ---------- Sprache, Untertitel, Format vereinheitlichen ----------

LANG_EN = {
    "dansk": "Danish", "engelsk": "English", "fransk": "French", "tysk": "German", "svensk": "Swedish",
    "norsk": "Norwegian", "italiensk": "Italian", "spansk": "Spanish", "japansk": "Japanese",
    "koreansk": "Korean", "kinesisk": "Chinese", "mandarin": "Mandarin", "kantonesisk": "Cantonese",
    "russisk": "Russian", "polsk": "Polish", "portugisisk": "Portuguese", "arabisk": "Arabic",
    "persisk": "Persian", "farsi": "Persian", "tyrkisk": "Turkish", "islandsk": "Icelandic",
    "finsk": "Finnish", "hollandsk": "Dutch", "græsk": "Greek", "ungarsk": "Hungarian",
    "tjekkisk": "Czech", "rumænsk": "Romanian", "hebraisk": "Hebrew", "hindi": "Hindi",
    "ukrainsk": "Ukrainian", "stum": "Silent", "uden dialog": "No dialogue",
}


def lang_en(s: str | None) -> str | None:
    if not s:
        return None
    parts = re.split(r"\s*(?:,|/| og | and )\s*", s.strip())
    out = []
    for p in parts:
        k = re.sub(r"\s*tale$", "", p.strip().lower())
        if k:
            out.append(LANG_EN.get(k, p.strip().removesuffix(" tale").capitalize()))
    return ", ".join(dict.fromkeys(out)) or None


def subs_code(*texts: str | None) -> str | None:
    """'en' | 'da' | 'none' | None aus beliebigen Hinweistexten. Englisch hat Vorrang."""
    t = " ".join(x for x in texts if x).lower()
    if re.search(r"engelsk(e)? (under)?tekst|english sub", t):
        return "en"
    if re.search(r"dansk(e)? (under)?tekst|danish sub", t):
        return "da"
    if re.search(r"ingen tekst|uden (under)?tekst|no sub", t):
        return "none"
    return None


def film_format(*texts: str | None) -> str | None:
    t = " ".join(x for x in texts if x).lower()
    m = re.search(r"\b(16|35|70)\s?mm\b", t)
    return f"{m.group(1)}mm" if m else None


def pick_title(local: str, orig: str) -> tuple[str, str | None]:
    """Originaltitel zuerst, wenn sie in lateinischer Schrift ist; sonst der dänische Titel."""
    local, orig = (local or "").strip(), (orig or "").strip()
    if orig and re.fullmatch(r"[\x00-\u024f\u2000-\u206f]+", orig) and orig.lower() != local.lower():
        return orig, local or None
    return local or orig, None


def clean_note(s: str | None) -> str | None:
    s = (s or "").strip()
    if not s or subs_code(s):
        return None
    return s


# ---------- kino.dk ----------

KINO_QUERY = """query($date: String $firmId: Int) { movieQuery {
  getCurrentMovies(date: $date locations: null removePastShows: false firmId: $firmId) {
    title titleOriginal productionYear lengthInMinutes
    shows { id showStart screenName showType ticketSaleUrl theaterName versionTags { tag type } }
} } }"""


def kino_day(firm: int, day: date) -> list[dict] | None:
    time.sleep(DELAY)
    try:
        r = session.get(KINO_API, timeout=30, params={
            "query": KINO_QUERY,
            "variables": json.dumps({"date": day.isoformat(), "firmId": firm}),
        })
        r.raise_for_status()
        j = r.json()
    except (requests.RequestException, ValueError) as e:
        log(f"kino.dk firm {firm} {day}: {e}")
        return None
    if j.get("errors"):
        log(f"kino.dk firm {firm} {day}: {j['errors'][0].get('message', 'error')}")
    return ((j.get("data") or {}).get("movieQuery") or {}).get("getCurrentMovies") or []


def parse_kino(key: str, movies: list[dict], film_only: bool = False) -> list[dict]:
    shows = []
    for m in movies:
        for s in m.get("shows") or []:
            tags = s.get("versionTags") or []
            by = {}
            for t in tags:
                by.setdefault(t.get("type"), []).append(t.get("tag") or "")
            info = " ".join(by.get("ShowInfo", []))
            fmt = film_format(*by.get("FORMAT", []), info, s.get("showType"))
            if film_only and not fmt:
                continue
            spoken = (by.get("DUB") or [None])[0]
            if not spoken:
                mm = re.search(r"(\w+) tale", info)
                spoken = mm.group(1) if mm else None
            start = s.get("showStart")
            if not start:
                continue
            title, local = pick_title(m.get("title") or s.get("movieTitle"), m.get("titleOriginal"))
            shows.append({
                "id": f"{key}-{s.get('id') or start}",
                "cinema": key,
                "start": start[:16],  # Ortszeit Kopenhagen, ohne Zone
                "title": title,
                "local_title": local,
                "year": m.get("productionYear") or None,
                "minutes": m.get("lengthInMinutes") or None,
                "lang": lang_en(spoken),
                "subs": subs_code(s.get("showType"), *by.get("SUBTITLES", [])),
                "format": fmt,
                "screen": s.get("screenName") or None,
                "note": clean_note(s.get("showType")),
                "url": s.get("ticketSaleUrl") or None,
            })
    return shows


# ---------- Cinemateket ----------

def parse_dfi(j: dict, first: date, last: date) -> list[dict]:
    films = {str(k): v for k, v in (j.get("films") or {}).items()}
    events = {str(k): v for k, v in (j.get("events") or {}).items()}
    showtimes = {str(k): v for k, v in (j.get("showtimes") or {}).items()}
    out = []
    for eid, ev in events.items():
        fl = [films[str(f)] for f in ev.get("filmIds") or [] if str(f) in films]
        title = ev.get("title") or (fl[0].get("title") if fl else None)
        if not title:
            continue
        f0 = fl[0] if len(fl) == 1 else {}
        texts = [ev.get("subtitle"), ev.get("description")] + [
            " ".join(str(v) for v in f.values() if isinstance(v, str)) for f in fl]
        fmt = film_format(*(f.get("format") for f in fl))
        langs = ", ".join(dict.fromkeys(filter(None, (lang_en(f.get("language")) for f in fl)))) or None
        for sid in ev.get("showtimeIds") or []:
            st = showtimes.get(str(sid))
            if not st or not st.get("date"):
                continue
            try:
                dt = datetime.fromisoformat(st["date"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if dt.tzinfo:
                dt = dt.astimezone(CPH).replace(tzinfo=None)
            if not (first <= dt.date() <= last):
                continue
            t, local = pick_title(title, f0.get("originalTitle"))
            out.append({
                "id": f"cinemateket-{sid}",
                "cinema": "cinemateket",
                "start": dt.strftime("%Y-%m-%dT%H:%M"),
                "title": t,
                "local_title": local,
                "year": f0.get("year") or None,
                "minutes": (st.get("duration") or f0.get("runningTime")) or None,
                "lang": langs,
                "subs": subs_code(*texts),
                "format": fmt,
                "screen": None,
                "note": None if len(fl) <= 1 else f"{len(fl)} films",
                "url": st.get("ticketUrl") or (DFI_EVENT + str(ev["aliasId"]) if ev.get("aliasId") else None),
            })
    return out


def fetch_dfi(first: date, last: date) -> list[dict] | None:
    try:
        r = session.get(DFI_API, timeout=60)
        r.raise_for_status()
        return parse_dfi(r.json(), first, last)
    except (requests.RequestException, ValueError) as e:
        log(f"Cinemateket: {e}")
        return None


# ---------- Ablauf ----------

def main() -> int:
    today = datetime.now(CPH).date()
    days = [today + timedelta(d) for d in range(DAYS)]
    try:
        prev = json.loads(OUT.read_text())
    except (OSError, ValueError):
        prev = {}
    prev_shows = prev.get("shows") or []

    shows: list[dict] = []
    stale: list[str] = []
    for key, c in CINEMAS.items():
        if c.get("link_only"):
            continue
        got: list[dict] | None
        if key == "cinemateket":
            got = fetch_dfi(days[0], days[-1])
        else:
            got, failed = [], 0
            for d in days:
                movies = kino_day(c["firm"], d)
                if movies is None:
                    failed += 1
                    continue
                got += parse_kino(key, movies, c.get("film_only", False))
            if failed == len(days):
                got = None
        if got is None:
            stale.append(key)
            keep = [s for s in prev_shows if s.get("cinema") == key and s.get("start", "")[:10] >= today.isoformat()]
            shows += keep
            log(f"{c['name']}: source failed, kept {len(keep)} shows from last run")
        else:
            uniq = {s["id"]: s for s in got}
            shows += uniq.values()
            log(f"{c['name']}: {len(uniq)} shows")

    shows.sort(key=lambda s: (s["start"], s["title"]))
    data = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cinemas": {k: {kk: v for kk, v in c.items() if kk != "firm"} for k, c in CINEMAS.items()},
        "stale": stale,
        "shows": shows,
        "log": log_lines,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    log(f"{len(shows)} shows written to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
