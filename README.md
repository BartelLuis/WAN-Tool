# WAN- & TK-Leitungstool

Mandantenfaehige Dokumentation von WAN- und TK-Leitungen inklusive Abwicklung von
Angebotsanfragen. Ausgelegt fuer den Betrieb in einer abgeschotteten Behoerdenumgebung:
Docker auf Linux, MySQL, keine externen Aufrufe zur Laufzeit.

Stack: FastAPI, SQLAlchemy, Jinja2, MySQL 8.4.

---

## Mandantentrennung

Jeder Fachdatensatz (Standort, Leitung, Angebotsanfrage) gehoert genau einem Mandanten.
Provider sind dagegen global: sie gelten fuer alle Mandanten und werden nur von
Administratoren angelegt, bearbeitet und geloescht. Mandanten bilden die
Organisationsstruktur ab:

| Art | Beispiel |
| --- | --- |
| `Amt` | Amt Musterland |
| `Gemeinde` | Gemeinde Musterhausen |
| `Stadt` | Stadt Musterstadt |
| `Kreis` | Kreis Musterland |
| `Zweckverband` | Zweckverband IT |

Mandanten koennen einander untergeordnet werden (z.B. Gemeinden unter einem Kreis).

### Nummern und Kuerzel

Jeder Mandant hat neben dem Kennzeichen (z.B. `ST-MS`) eine eindeutige dreistellige Nummer
(z.B. `110` fuer die Stadt Musterstadt). Daraus erhaelt jeder Standort automatisch ein
Kuerzel nach dem Schema `NNNOOOSSSHHH`:

| Teil | Bedeutung | Beispiel |
| --- | --- | --- |
| `NNN` | Nummer des Mandanten | `110` |
| `OOO` | erste drei Zeichen des Orts | `MUS` (Musterstadt) |
| `SSS` | erste drei Zeichen der Strasse | `HAU` (Hauptstrasse) |
| `HHH` | Hausnummer, dreistellig | `012` (12), `12A` (12a) |

Umlaute werden ausgeschrieben (Ueberlingen = `UEB`), fehlende Zeichen mit `X` aufgefuellt. Das
Kuerzel ist nicht editierbar, folgt Aenderungen der Anschrift und der Mandantennummer und
muss eindeutig sein: ergibt sich ein bereits vergebenes Kuerzel (gleiche Anschrift, aber auch
z.B. Hauptstrasse 12 und Hauptweg 12), wird das Speichern abgelehnt.

Bestandsdatenbanken werden beim Start umgestellt: Mandanten erhalten die naechsten freien
Nummern, Hausnummern werden von der Strasse getrennt und alle Kuerzel neu gebildet. Standorte
mit doppelter Anschrift behalten dabei kein Kuerzel und werden im Protokoll genannt.

In Auswahlfeldern erscheinen Mandanten als `Nummer - Art Name` (z.B. `110 - Stadt Musterstadt`)
und Standorte als `Kuerzel - Name` (z.B. `110MUSHAU012 - Rathaus`).

### Leitungen

Leitungen haben keine eigene Bezeichnung; sie werden als `Standortkuerzel - Provider` angezeigt
(Standort A, z.B. `110MUSHAU012 - Telekom`). Neben Art, Technologie und Vertragsdaten werden
erfasst:

| Feld | Bedeutung |
| --- | --- |
| Provider-Kennung | Kennung der Leitung beim Provider, z.B. Auftrags- oder Leitungsnummer |
| TK-bevorrechtigt | Leitung ist bevorrechtigt (TK-Vorrang) |
| Feste IP | Tabelle mit beliebig vielen Zeilen, je `Einzel-IP` oder `IP-Netz` in CIDR-Schreibweise (`203.0.113.10/32`, `203.0.113.8/29`) und Bemerkung |
| NAT | mit LAN-Netz in CIDR-Schreibweise (`192.168.10.0/24`) |
| TK-Anteil | blendet Sprachkanaele und Rufnummern ein; unabhaengig von der Art (WAN/TK) |
| Rufnummern | Tabelle, je Zeile `Einzelrufnummer` (Vorwahl, Rufnummer) oder `Rufnummernblock` (Vorwahl, Stammnummer, Durchwahl von/bis), jeweils mit Bemerkung |
| Uebergabe | Geraet, Port und Medium (Kupfer, LWL Single-/Multimode, Koax, Funk, Sonstige) am Uebergabepunkt des Providers |

Eine Einzel-IP ohne Praefix wird als `/32` (IPv6 `/128`) gespeichert; ein IP-Netz mit
gesetzten Hostbits (z.B. `203.0.113.9/29`) wird mit Hinweis auf das gemeinte Netz abgelehnt.
Rufnummern werden ohne Leerzeichen gespeichert und bestehen nur aus Ziffern (die Vorwahl darf
mit `+` beginnen); bei einem Block muss *Durchwahl von* hoechstens *Durchwahl bis* sein.
Leere Tabellenzeilen werden ignoriert. Wird *Feste IP*, *NAT* bzw. *TK-Anteil* abgewaehlt,
entfallen die zugehoerigen Angaben. Die Suche in der Leitungsliste findet auch IP-Adressen und
Rufnummern (mit oder ohne Leerzeichen, ueber Vorwahl und Rufnummer hinweg).

Beim Start werden Bestandsdatenbanken angepasst: Bezeichnung, Circuit-ID, Anschlusskennung,
Transfernetz und der bisherige Rufnummernblock (Freitext) entfallen samt Inhalt, bisherige
LAN-Netze werden verworfen. Eine bisherige einzelne feste IP wird als erste Zeile der
IP-Tabelle uebernommen. Der TK-Anteil wird bei TK-Leitungen und Leitungen mit Sprachkanaelen
gesetzt. Gleichnamige Provider verschiedener Mandanten (ohne Beachtung der
Gross-/Kleinschreibung) werden zum aeltesten Eintrag zusammengefuehrt; leere Stammdaten werden
aus den Dubletten ergaenzt, Leitungen und Angebote umgehaengt.

**Durchsetzung:** Die Einschraenkung erfolgt serverseitig in jeder Abfrage, nicht in der
Oberflaeche. Zugriffe auf fremde Datensaetze liefern bewusst `404` statt `403`, damit die
Existenz fremder Daten nicht erkennbar wird. Auch Verknuepfungen werden geprueft: eine
Leitung kann keinen Standort eines anderen Mandanten referenzieren.

### Rollen

| Rolle | Rechte |
| --- | --- |
| `Leser` | nur lesen |
| `Bearbeiter` | Fachdaten im eigenen Mandanten pflegen |
| `Mandant-Administrator` | zusaetzlich Konten des eigenen Mandanten, Protokolleinsicht |
| `Administrator` | global: alle Mandanten, Mandanten anlegen und bearbeiten, alle Konten, Provider |

Administratorkonten gehoeren keinem Mandanten an. Ihre Anmeldungen erscheinen nur im
globalen Protokoll, und das Sperren eines Mandanten sperrt dessen Konten, nicht aber die
Administratoren. Bestandsdatenbanken werden beim Start automatisch umgestellt
(`benutzer.mandant_id` wird optional, bestehende Administratoren verlieren ihren Mandanten).

Zusaetzlich gibt es pro Konto die Option **untergeordnete Mandanten sehen**. Ein Kreis-Konto
sieht damit die Leitungen seiner Gemeinden, darf sie aber nicht aendern &ndash; geschrieben
wird ausschliesslich im eigenen Mandanten (Ausnahme: `Administrator`).

---

## Sicherheitsmerkmale

| Bereich | Umsetzung |
| --- | --- |
| Anmeldung | Lokale Konten, Argon2id (`t=3, m=64 MiB, p=4`) |
| Brute-Force | Kontosperre nach 5 Fehlversuchen fuer 15 Minuten, einheitliche Fehlermeldung |
| Sitzung | Signiertes Cookie, `HttpOnly`, `SameSite=Strict`, `Secure`; Leerlauf 20 min, Maximaldauer 8 h |
| Session Fixation | Sitzung wird nach erfolgreicher Anmeldung verworfen und neu aufgebaut |
| Sperrung | Deaktivierte Konten verlieren ihre Sitzung beim naechsten Zugriff, nicht erst beim Ablauf |
| CSRF | Token in jedem schreibenden Formular, Pruefung zentral in der Middleware |
| Passwoerter | Mindestens 12 Zeichen, Gross/Klein, Ziffer, Sonderzeichen; Wechsel beim Erstzugang erzwungen |
| Header | Strikte CSP (`default-src 'none'`), HSTS, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, `Cache-Control: no-store` |
| Assets | Bootstrap liegt lokal im Repository, Pruefsumme in `app/static/vendor/SHA256SUMS`; kein CDN, kein Inline-JavaScript |
| Host-Header | `TrustedHostMiddleware`, konfigurierbar ueber `ERLAUBTE_HOSTS` |
| Protokollierung | Revisionsfestes Audit-Log: Anmeldungen, Fehlversuche, Aenderungen, Exporte |
| Container | Nicht-Root (UID 10001), `read_only`, `cap_drop: ALL`, `no-new-privileges`, kein pip im Laufzeit-Image, Healthcheck |
| Geheimnisse | DB-Passwoerter als Docker-Secrets, `.env` nicht im Git |
| API-Doku | Swagger im Produktionsbetrieb abgeschaltet (`DOCS_AKTIV=false`) |

Nicht enthalten und bewusst dem Betrieb ueberlassen: TLS-Terminierung, zentrale
Protokollausleitung (SIEM) und Datensicherung.

> **TLS ist Pflicht.** Die Anwendung bindet sich per Compose nur an `127.0.0.1`. Davor
> gehoert ein Reverse Proxy mit TLS. Ohne TLS greift `COOKIE_SECURE=true` nicht und die
> Anmeldung funktioniert nicht.

---

## Inbetriebnahme (Docker auf Linux)

```bash
git clone https://github.com/BartelLuis/WAN-Tool.git
cd WAN-Tool

# Datenbank-Geheimnisse anlegen
mkdir -p secrets && chmod 700 secrets
openssl rand -base64 24 > secrets/mysql_root_password
openssl rand -base64 24 > secrets/mysql_password
chmod 600 secrets/*

# Konfiguration
cp .env.example .env
chmod 600 .env
# in .env eintragen:
#   MYSQL_PASSWORD  = Inhalt von secrets/mysql_password
#   SESSION_SECRET  = openssl rand -base64 48
#   ADMIN_PASSWORT  = Erstpasswort des Administrators
#   BEHOERDE, ERLAUBTE_HOSTS, START_MANDANT_*

docker compose up -d --build
```

Oberflaeche: `http://127.0.0.1:8000` (hinter dem Reverse Proxy die dienstliche URL).

Beim ersten Start entstehen der in `.env` beschriebene Mandant und das globale
Administratorkonto. Das Passwort muss bei der ersten Anmeldung geaendert werden.
`ADMIN_PASSWORT` danach aus der `.env` entfernen &ndash; es wird nur einmalig ausgewertet.

### Ersteinrichtung in der Oberflaeche

1. Anmelden, Passwort aendern.
2. **Mandanten** anlegen (Aemter, Gemeinden, Staedte; bei Bedarf einem Kreis unterstellen)
   und ihre Nummern festlegen, bevor Standorte erfasst werden.
   Bestehende Mandanten und Konten lassen sich jeweils ueber **Bearbeiten** aendern.
3. **Benutzer** anlegen. Das Startpasswort wird genau einmal angezeigt.
4. **Provider** anlegen (nur Administratoren, gelten fuer alle Mandanten).
5. Je Mandant Standorte pflegen, danach Leitungen und Angebotsanfragen.

---

## Angebotsanfrage

1. Bedarf erfassen (Standorte, Technologie, Bandbreite, Laufzeit, Abgabefrist).
2. Provider aus der globalen Providerliste zuordnen.
3. Generiertes Anschreiben kopieren und versenden, Anfrage als versendet markieren.
4. Eingehende Angebote je Provider erfassen.
5. Vergleich ueber die Gesamtkosten der Laufzeit; das guenstigste Angebot wird markiert.
6. **Beauftragen** setzt die uebrigen Angebote auf abgelehnt und legt die dokumentierte
   Leitung im selben Mandanten an.

---

## Entwicklung und Tests

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt

pytest                       # gegen SQLite
ruff check . && ruff format --check .
bandit -r app -ll
```

Gegen MySQL testen:

```bash
export TEST_DATABASE_URL='mysql+pymysql://wantool:test@127.0.0.1:3306/wantool?charset=utf8mb4'
pytest
```

Anwendung ohne Container starten (nur fuer Entwicklung):

```bash
export UMGEBUNG=entwicklung COOKIE_SECURE=false DOCS_AKTIV=true
export SESSION_SECRET="$(openssl rand -base64 48)"
export DATABASE_URL_OVERRIDE="sqlite:///./entwicklung.db"
uvicorn app.main:app --reload
```

Ohne gesetztes `ADMIN_PASSWORT` erzeugt die Anwendung ausserhalb des Produktionsbetriebs
ein zufaelliges Erstpasswort und schreibt es ins Log.

### Fremd-Assets aktualisieren

```bash
tools/hole-assets.sh        # laedt Bootstrap und prueft die Pruefsumme
```

### Werkzeuge

| Skript | Zweck |
| --- | --- |
| `tools/hole-assets.sh` / `.ps1` | Bootstrap laden und Pruefsumme schreiben |
| `tools/testkonfiguration.ps1` | lokale `.env` und `secrets/` mit Zufallswerten erzeugen |
| `tools/abnahme.ps1` | Abnahmetest gegen einen laufenden Stack (Header, Login, Mandantentrennung, Sperre) |

---

## CI

`.github/workflows/ci.yml`:

| Job | Inhalt |
| --- | --- |
| `lint` | `ruff check`, `ruff format --check` |
| `test` | pytest gegen SQLite **und** MySQL 8.4 (Service-Container) |
| `sicherheit` | `bandit`, `pip-audit` |
| `container` | Hadolint, Pruefsummen der Assets, Image-Build, Nicht-Root-Nachweis, kein pip im Image, Trivy (HIGH/CRITICAL brechen ab) |
| `integration` | `docker compose up` auf Linux, prueft Health, Login, Security-Header und Anmeldezwang |

`.github/workflows/codeql.yml` ergaenzt die statische Analyse, `dependabot.yml` haelt
Python-, Docker- und Action-Abhaengigkeiten aktuell.

---

## Projektstruktur

| Pfad | Inhalt |
| --- | --- |
| `app/models.py` | Mandant, Benutzer, Audit-Log, Standort, Provider, Leitung, Anfrage, Angebot |
| `app/deps.py` | Rollenpruefung und Mandantenfilter fuer jede Abfrage |
| `app/middleware.py` | Sicherheits-Header, Sitzungspruefung, CSRF |
| `app/security.py` | Argon2, Passwortregeln, Audit-Protokoll |
| `app/routers/` | Anmeldung, Fachmodule, Verwaltung, REST-API |
| `app/services.py` | Anschreiben, Beauftragung, CSV-Export |
| `app/templates/` | Oberflaeche (ohne Inline-JavaScript) |
| `tests/` | Sicherheits-, Rollen- und Mandantentests |

---

## Betriebshinweise

- Sicherung: Volume `db_data` bzw. `mysqldump`; das Audit-Log ist Teil der Datenbank.
- Das Audit-Log ist ueber die Oberflaeche nur lesbar und wird nicht automatisch geloescht;
  Aufbewahrungsfristen sind organisatorisch festzulegen.
- `docker compose down -v` loescht alle Daten einschliesslich des Protokolls.
- `SESSION_SECRET` ist der Schluessel aller Sitzungscookies; eine Aenderung meldet alle
  Benutzer ab.
- Setze `VERTRAUE_PROXY_HEADER=true` nur, wenn ein vertrauenswuerdiger Reverse Proxy
  `X-Forwarded-For` setzt &ndash; sonst sind die protokollierten IP-Adressen faelschbar.
