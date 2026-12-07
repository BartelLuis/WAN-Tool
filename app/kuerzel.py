"""Nummern der Mandanten und Kuerzel der Standorte.

Standortkuerzel folgen dem Schema ``NNNOOOSSSHHH``: dreistellige Mandantennummer, je drei
Zeichen aus Ort und Strasse sowie die dreistellige Hausnummer, z.B. ``110MUSHAU012``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models import Standort

NUMMER_MAX = 999

_UMLAUTE = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ẞ": "SS"})
_HAUSNUMMER = re.compile(r"(\d+)\s*([A-Z]?)")
_ANSCHRIFT = re.compile(
    r"^(?P<strasse>.*\S)[\s,]+(?P<nummer>\d+\s*[a-zA-Z]?(?:\s*[-/]\s*\d+\s*[a-zA-Z]?)?)$"
)


def zeichen_kuerzel(text: str | None) -> str:
    """Die ersten drei Buchstaben oder Ziffern, Umlaute ausgeschrieben: Uebersee -> UEB."""
    text = (text or "").upper().translate(_UMLAUTE)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", text)[:3].ljust(3, "X")


def hausnummer_kuerzel(hausnummer: str | None) -> str:
    """Dreistellige Hausnummer mit Zusatzbuchstabe: 1 -> 001, 12 -> 012, 12a -> 12A."""
    treffer = _HAUSNUMMER.search((hausnummer or "").upper())
    if treffer is None:
        return "000"
    ziffern, zusatz = treffer.groups()
    return f"{int(ziffern)}{zusatz}".zfill(3)


def standort_kuerzel(
    mandant_nummer: int, ort: str | None, strasse: str | None, hausnummer: str | None
) -> str:
    return (
        f"{mandant_nummer:03d}{zeichen_kuerzel(ort)}{zeichen_kuerzel(strasse)}"
        f"{hausnummer_kuerzel(hausnummer)}"
    )


def anschrift_teilen(strasse: str) -> tuple[str, str | None]:
    """Trennt die Hausnummer vom Ende einer Strassenangabe: Hauptstr. 12a -> Hauptstr., 12a."""
    strasse = strasse.strip()
    treffer = _ANSCHRIFT.match(strasse)
    if treffer is None:
        return strasse, None
    return treffer["strasse"].rstrip(","), treffer["nummer"]


def naechste_nummer(vergeben: Iterable[int | None]) -> int | None:
    belegt = set(vergeben)
    return next((n for n in range(1, NUMMER_MAX + 1) if n not in belegt), None)


def kuerzel_neu_vergeben(db: Session, standorte: Iterable[Standort]) -> tuple[int, list[Standort]]:
    """Bildet die Kuerzel neu; liefert die Zahl der Aenderungen und Standorte ohne Kuerzel.

    ``standorte`` muss alle Standorte der betroffenen Mandanten enthalten. Bei gleicher
    Anschrift behaelt ein Standort sein bisheriges Kuerzel, sonst erhaelt es der aeltere.
    """
    standorte = sorted(standorte, key=lambda s: s.id)
    neu = {s.id: s.kuerzel_berechnen() for s in standorte}
    vergeben = {s.kurzzeichen for s in standorte if s.kurzzeichen == neu[s.id]}
    aenderungen: list[tuple[Standort, str | None]] = []
    ohne: list[Standort] = []
    for standort in standorte:
        kuerzel = neu[standort.id]
        if standort.kurzzeichen == kuerzel:
            continue
        if kuerzel in vergeben:
            ohne.append(standort)
            kuerzel = None
        else:
            vergeben.add(kuerzel)
        if standort.kurzzeichen != kuerzel:
            aenderungen.append((standort, kuerzel))

    # Erst freigeben, dann vergeben: kein Zwischenstand verletzt den eindeutigen Index.
    for standort, _ in aenderungen:
        standort.kurzzeichen = None
    db.flush()
    for standort, kuerzel in aenderungen:
        standort.kurzzeichen = kuerzel
    db.flush()
    return len(aenderungen), ohne
