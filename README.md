# KBH Wohnungen

Private Übersicht über Mietwohnungen in Kopenhagen, gefiltert und bewertet nach unseren Vorgaben.

- **Seite:** `docs/index.html` (GitHub Pages), mobile first, mit Passwort.
- **Daten:** `data.enc` im Branch `gh-pages`, verschlüsselt (AES-256-GCM, Schlüssel aus dem Passwort). Ohne Passwort ist nichts lesbar.
- **Aktualisierung:** GitHub Actions (`.github/workflows/update.yml`), dreimal täglich, manuell über „Run workflow“. Veröffentlicht wird in den Branch `gh-pages` (immer nur ein Commit, damit das Repo nicht wächst). GitHub Pages zeigt diesen Branch an.
- **Quellen:** EDC (enthält auch Inserate von Boligportal) und Lejebolig. Boligportal selbst blockt automatische Abfragen.
- **Vorgaben ändern:** `scraper/config.py` (Budget, Zimmer, Postleitzahlen, Einzugsfenster). Punkte: `scraper/score.py`.

## Passwort
Liegt als Repository-Secret `DATA_PASSWORD`. Wird es geändert, beim nächsten Lauf neu verschlüsseln lassen
(der alte Stand ist dann nicht mehr lesbar, „zuerst gesehen“-Daten beginnen neu).

## Hinweise
- Kein „hell“-Detektor: Stockwerk und Begriffe wie „lys“, „sydvendt“, „udsigt“ sind nur eine Annäherung.
- Abfragen sind gedrosselt (ca. 1 Anfrage pro Sekunde, Detailseiten höchstens alle 14 Tage).
- Nur für den privaten Gebrauch.
