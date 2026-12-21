"""Unsere Vorgaben (aus Fakten.md, Stand 09.12.2026). Hier anpassen, wenn sich etwas ändert."""
from datetime import date

# Hart: max. 22.000 DKK pro Monat inkl. aller Nebenkosten
MAX_TOTAL_DKK = 22_000
# Wenn ein Inserat keine Nebenkosten (forbrug/aconto) nennt, wird dieser Betrag geschätzt
EST_UTILITIES_DKK = 1_200
MIN_ROOMS = 2
MIN_M2 = 60          # hart; größer gibt Punkte (Rouven, 21.12.2026)

# Einzug: Start 1.3.2027, 15.2.–15.3. ideal; außerhalb 1.2.–31.3. fliegt raus (Rouven, 21.12.2026)
MOVE_IN_IDEAL = (date(2027, 2, 15), date(2027, 3, 15))
MOVE_IN_OK = (date(2027, 2, 1), date(2027, 3, 31))
# Wird angenommen, wenn ein Inserat kein Einzugsdatum nennt (für die Berechnung des Mietendes)
MOVE_IN_ASSUMED = date(2027, 3, 1)

# Mietende: bestenfalls Aug. 2028, halbwegs flexibel
LEASE_END_OK = (date(2028, 6, 1), date(2028, 12, 31))
# Längste Zeit, die man nicht kündigen darf ("uopsigelig"), ohne Abzug
MAX_NON_CANCEL_MONTHS = 18

# Postleitzahlen, die "nicht zu weit draußen" sind, mit Lage-Punkten (Beispiele, flexibel)
def _zips():
    z = {}
    for n in range(1000, 1500): z[str(n)] = 12   # Indre By, Christianshavn
    for n in range(1500, 1800): z[str(n)] = 12   # Vesterbro
    for n in range(1800, 2001): z[str(n)] = 15   # Frederiksberg
    z.update({"2100": 12, "2200": 15,             # Østerbro, Nørrebro
              "2150": 5, "2300": 4,               # Nordhavn, Amager (Islands Brygge bis Ørestad)
              "2400": 2, "2450": 2,               # Nordvest, Sydhavn
              "2500": 0, "2900": 0})              # Valby, Hellerup
    return z

ZIP_SCORE = _zips()
ALLOWED_ZIPS = set(ZIP_SCORE)

AREA_NAMES = [
    ((1000, 1499), "Indre By"), ((1500, 1799), "Vesterbro"), ((1800, 2000), "Frederiksberg"),
    ((2100, 2100), "Østerbro"), ((2150, 2150), "Nordhavn"), ((2200, 2200), "Nørrebro"),
    ((2300, 2300), "Amager"), ((2400, 2400), "Nordvest"), ((2450, 2450), "Sydhavn"),
    ((2500, 2500), "Valby"), ((2900, 2900), "Hellerup"),
]

AREAS_EDC = [
    "1000-1399-koebenhavn-k", "1400-1473-koebenhavn-k", "1500-1648-koebenhavn-v",
    "1650-1799-koebenhavn-v", "1800-1999-frederiksberg-c", "2000-frederiksberg",
    "2100-koebenhavn-oe", "2150-nordhavn", "2200-koebenhavn-n", "2300-koebenhavn-s",
    "2400-koebenhavn-nv", "2450-koebenhavn-sv", "2500-valby", "2900-hellerup",
]

AREAS_LEJEBOLIG = [
    "koebenhavn-k", "koebenhavn-v", "frederiksberg", "frederiksberg-c", "koebenhavn-oe",
    "nordhavn", "koebenhavn-n", "koebenhavn-s", "koebenhavn-nv", "koebenhavn-sv", "valby", "hellerup",
]
