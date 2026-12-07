"""Schemaanpassungen fuer Bestandsdatenbanken.

``create_all`` legt nur fehlende Tabellen an und aendert bestehende nicht. Die Funktionen
hier ziehen Aenderungen an Spalten und Indizes beim Start nach; jede ist idempotent.
"""

from __future__ import annotations

import logging

from sqlalchemy import (
    Connection,
    MetaData,
    column,
    func,
    insert,
    inspect,
    or_,
    select,
    table,
    text,
    update,
)
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateColumn, CreateTable

from app.database import SessionLocal, engine
from app.models import Angebot, IpAdresse, IpArt, Leitung, Leitungsart, Provider

logger = logging.getLogger("wantool")

ENTFALLENE_LEITUNGSSPALTEN = (
    "bezeichnung",
    "circuit_id",
    "anschlusskennung",
    "ip_transfernetz",
    "rufnummernblock",
    "ip_art",
    "ip_adresse",
)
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
    Einfuehren des NAT-Kennzeichens verworfen. Der TK-Anteil wird bei TK-Leitungen und
    Leitungen mit Sprachkanaelen gesetzt, damit diese Angaben sichtbar bleiben. Eine
    bisherige feste IP wird in die Tabelle der IP-Adressen uebernommen, der bisherige
    Rufnummernblock (Freitext) entfaellt.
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
        namen = {s.name for s in neu}
        if "nat" in namen:
            verbindung.execute(update(tabelle).values(ip_lan_netz=None))
        if "tk" in namen:
            verbindung.execute(
                update(tabelle)
                .where(or_(tabelle.c.art == Leitungsart.TK, tabelle.c.sprachkanaele.is_not(None)))
                .values(tk=True)
            )
        if "ip_adresse" in entfallen:
            _feste_ip_uebernehmen(verbindung)
        for name in entfallen:
            verbindung.execute(text(f"ALTER TABLE {tabelle.name} DROP COLUMN {_bezeichner(name)}"))
    logger.info(
        "Leitungen umgestellt: Felder %s ergaenzt, %s entfernt.",
        ", ".join(s.name for s in neu) or "-",
        ", ".join(entfallen) or "-",
    )


def _feste_ip_uebernehmen(verbindung: Connection) -> None:
    """Uebernimmt die bisherige einzelne feste IP als erste Zeile der Adresstabelle."""
    alt = table("leitungen", column("id"), column("ip_art"), column("ip_adresse"))
    zeilen = verbindung.execute(select(*alt.c).where(alt.c.ip_adresse.is_not(None))).all()
    if not zeilen:
        return
    adressen = []
    for zeile in zeilen:
        # Enum-Spalten enthalten den Namen des Eintrags (EINZEL bzw. NETZ).
        art = IpArt.__members__.get(zeile.ip_art or "")
        if art is None:
            einzeln = zeile.ip_adresse.endswith(("/32", "/128"))
            art = IpArt.EINZEL if einzeln else IpArt.NETZ
        adressen.append(
            {"leitung_id": zeile.id, "reihenfolge": 0, "art": art, "adresse": zeile.ip_adresse}
        )
    verbindung.execute(insert(IpAdresse.__table__), adressen)
    leitungen = Leitung.__table__
    verbindung.execute(
        update(leitungen).where(leitungen.c.id.in_([z.id for z in zeilen])).values(feste_ip=True)
    )
    logger.info("%s feste IP-Adresse(n) in die Adresstabelle uebernommen.", len(zeilen))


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
