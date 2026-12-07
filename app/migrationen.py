"""Schemaanpassungen fuer Bestandsdatenbanken.

``create_all`` legt nur fehlende Tabellen an und aendert bestehende nicht. Die Funktionen
hier ziehen Aenderungen an Spalten und Indizes beim Start nach; jede ist idempotent.
"""

from __future__ import annotations

import logging

from sqlalchemy import MetaData, column, func, insert, inspect, select, table, text, update
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateColumn, CreateTable

from app.database import SessionLocal, engine
from app.models import Angebot, Leitung, Provider

logger = logging.getLogger("wantool")

ENTFALLENE_LEITUNGSSPALTEN = ("bezeichnung", "circuit_id", "anschlusskennung", "ip_transfernetz")
PROVIDER_STAMMDATEN = (
    "kundennummer",
    "ansprechpartner",
    "email",
    "telefon",
    "webseite",
    "stoerungshotline",
    "notizen",
)


def _bezeichner(name: str) -> str:
    return engine.dialect.identifier_preparer.quote(name)


def leitungen_umstellen() -> None:
    """Ergaenzt die neuen Leitungsfelder und entfernt die entfallenen samt ihrer Werte.

    Das LAN-Netz wird nur noch bei NAT gepflegt; bisherige Eintraege werden deshalb beim
    Einfuehren des NAT-Kennzeichens verworfen.
    """
    tabelle = Leitung.__table__
    vorhanden = {s["name"] for s in inspect(engine).get_columns(tabelle.name)}
    neu = [s for s in tabelle.columns if s.name not in vorhanden]
    entfallen = [n for n in ENTFALLENE_LEITUNGSSPALTEN if n in vorhanden]
    if not neu and not entfallen:
        return
    with engine.begin() as verbindung:
        for spalte in neu:
            ddl = CreateColumn(spalte).compile(dialect=engine.dialect)
            verbindung.execute(text(f"ALTER TABLE {tabelle.name} ADD COLUMN {ddl}"))
        if any(s.name == "nat" for s in neu):
            verbindung.execute(update(tabelle).values(ip_lan_netz=None))
        for name in entfallen:
            verbindung.execute(text(f"ALTER TABLE {tabelle.name} DROP COLUMN {_bezeichner(name)}"))
    logger.info(
        "Leitungen umgestellt: Felder %s ergaenzt, %s entfernt.",
        ", ".join(s.name for s in neu) or "-",
        ", ".join(entfallen) or "-",
    )


def provider_global_machen() -> None:
    """Loest Provider von den Mandanten; der Name ist danach global eindeutig."""
    if any(s["name"] == "mandant_id" for s in inspect(engine).get_columns("provider")):
        _provider_zusammenfuehren()
        if engine.dialect.name == "mysql":
            _mandantenspalte_entfernen()
        else:
            _provider_neu_aufbauen()
        logger.info("Provider sind jetzt mandantenuebergreifend.")
    if all(i["name"] != "uq_provider_name" for i in inspect(engine).get_indexes("provider")):
        next(i for i in Provider.__table__.indexes if i.name == "uq_provider_name").create(engine)
        logger.info("Eindeutiger Index uq_provider_name angelegt.")


def _provider_zusammenfuehren() -> None:
    """Fuehrt gleichnamige Provider zum aeltesten Eintrag zusammen.

    Leere Stammdaten werden aus den Dubletten ergaenzt, Leitungen und Angebote umgehaengt.
    """
    with SessionLocal() as db:
        entfernt: set[int] = set()
        for provider in db.scalars(select(Provider).order_by(Provider.id)).all():
            if provider.id in entfernt:
                continue
            doppelte = db.scalars(
                select(Provider)
                .where(
                    func.lower(Provider.name) == func.lower(provider.name),
                    Provider.id > provider.id,
                )
                .order_by(Provider.id)
            ).all()
            for doppelt in doppelte:
                for feld in PROVIDER_STAMMDATEN:
                    if not getattr(provider, feld):
                        setattr(provider, feld, getattr(doppelt, feld))
                _verweise_umhaengen(db, doppelt.id, provider.id)
                db.delete(doppelt)
                entfernt.add(doppelt.id)
            if doppelte:
                db.flush()
                logger.info(
                    "Provider '%s': %s gleichnamige(r) Eintrag/Eintraege zusammengefuehrt.",
                    provider.name,
                    len(doppelte),
                )
        db.commit()


def _verweise_umhaengen(db: Session, von_id: int, nach_id: int) -> None:
    # Je Anfrage ist ein Provider nur einmal erlaubt; doppelte Angebote entfallen.
    belegt = select(Angebot.anfrage_id).where(Angebot.provider_id == nach_id)
    for angebot in db.scalars(
        select(Angebot).where(Angebot.provider_id == von_id, Angebot.anfrage_id.in_(belegt))
    ).all():
        logger.warning(
            "Angebot %s entfaellt: Anfrage %s enthaelt den Provider bereits.",
            angebot.id,
            angebot.anfrage_id,
        )
        db.delete(angebot)
    db.flush()
    db.execute(update(Angebot).where(Angebot.provider_id == von_id).values(provider_id=nach_id))
    db.execute(update(Leitung).where(Leitung.provider_id == von_id).values(provider_id=nach_id))


def _mandantenspalte_entfernen() -> None:
    pruefer = inspect(engine)
    indizes = {
        i["name"] for i in pruefer.get_indexes("provider") if "mandant_id" in i["column_names"]
    }
    indizes |= {
        u["name"]
        for u in pruefer.get_unique_constraints("provider")
        if "mandant_id" in u["column_names"]
    }
    with engine.begin() as verbindung:
        for fk in pruefer.get_foreign_keys("provider"):
            if "mandant_id" in fk["constrained_columns"]:
                verbindung.execute(
                    text(f"ALTER TABLE provider DROP FOREIGN KEY {_bezeichner(fk['name'])}")
                )
        for name in sorted(indizes):
            verbindung.execute(text(f"ALTER TABLE provider DROP INDEX {_bezeichner(name)}"))
        verbindung.execute(text("ALTER TABLE provider DROP COLUMN mandant_id"))


def _provider_neu_aufbauen() -> None:
    """SQLite kann indizierte Spalten nicht entfernen; die Tabelle wird neu aufgebaut.

    Vorgehen nach https://www.sqlite.org/lang_altertable.html#otheralter: Die alte Tabelle
    wird erst nach dem Kopieren entfernt, damit Fremdschluessel anderer Tabellen weiter
    auf "provider" verweisen.
    """
    vorhanden = {s["name"] for s in inspect(engine).get_columns("provider")}
    neu = Provider.__table__.to_metadata(MetaData(), name="provider_neu")
    namen = [s.name for s in neu.columns if s.name in vorhanden]
    alt = table("provider", *(column(n) for n in namen))
    with engine.begin() as verbindung:
        verbindung.execute(CreateTable(neu))
        verbindung.execute(insert(neu).from_select(namen, select(*alt.c)))
        verbindung.execute(text("DROP TABLE provider"))
        verbindung.execute(text("ALTER TABLE provider_neu RENAME TO provider"))
