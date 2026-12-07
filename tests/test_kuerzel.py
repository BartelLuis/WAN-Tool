"""Mandantennummern und Standortkuerzel (Schema NNNOOOSSSHHH)."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text

from app.database import engine
from app.kuerzel import anschrift_teilen, standort_kuerzel
from app.main import kuerzel_einfuehren
from app.models import Mandant, MandantArt, Rolle, Standort
from tests.conftest import absenden, anmelden, benutzer_anlegen, mandant_anlegen


@pytest.mark.parametrize(
    ("teile", "kuerzel"),
    [
        ((110, "Musterstadt", "Hauptstraße", "12"), "110MUSHAU012"),
        ((110, "Musterstadt", "Hauptstraße", "12a"), "110MUSHAU12A"),
        ((7, "Übersee", "Ährenweg", "1"), "007UEBAEH001"),
        ((7, "Öhringen", "Straße des 17. Juni", "123"), "007OEHSTR123"),
        ((1, "Au", None, None), "001AUXXXX000"),
    ],
)
def test_standortkuerzel_schema(teile, kuerzel):
    assert standort_kuerzel(*teile) == kuerzel


@pytest.mark.parametrize(
    ("eingabe", "erwartet"),
    [
        ("Hauptstr. 12a", ("Hauptstr.", "12a")),
        ("Hauptstraße 12-14", ("Hauptstraße", "12-14")),
        ("Straße des 17. Juni 5", ("Straße des 17. Juni", "5")),
        ("Am Markt", ("Am Markt", None)),
    ],
)
def test_anschrift_teilen(eingabe, erwartet):
    assert anschrift_teilen(eingabe) == erwartet


def _standort(client, mandant: Mandant, name: str, **felder):
    daten = {"mandant_id": str(mandant.id), "name": name, "ort": mandant.name, **felder}
    return absenden(client, "/standorte/speichern", daten)


def test_standort_erhaelt_eindeutiges_kuerzel(client, db):
    stadt = mandant_anlegen(db, "Musterstadt", "ST-MS", MandantArt.STADT, nummer=110)
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")

    # Ein mitgesendetes Kuerzel wird ignoriert; es entsteht immer aus der Anschrift.
    antwort = _standort(
        client, stadt, "Rathaus", strasse="Hauptstraße", hausnummer="12", kurzzeichen="EIGEN"
    )
    assert antwort.status_code == 303
    rathaus = db.query(Standort).filter_by(name="Rathaus").one()
    assert rathaus.kurzzeichen == "110MUSHAU012"

    doppelt = _standort(client, stadt, "Buergerbuero", strasse="Hauptweg", hausnummer="12")
    assert doppelt.status_code == 409
    assert "110MUSHAU012" in doppelt.text
    assert "Rathaus" in doppelt.text
    assert db.query(Standort).filter_by(name="Buergerbuero").count() == 0

    assert (
        _standort(client, stadt, "Buergerbuero", strasse="Hauptweg", hausnummer="12a").status_code
        == 303
    )
    assert db.query(Standort).filter_by(name="Buergerbuero").one().kurzzeichen == "110MUSHAU12A"

    umzug = _standort(
        client, stadt, "Rathaus", standort_id=str(rathaus.id), strasse="Markt", hausnummer="1"
    )
    assert umzug.status_code == 303
    db.expire_all()
    assert db.get(Standort, rathaus.id).kurzzeichen == "110MUSMAR001"


def test_neue_mandantennummer_aendert_standortkuerzel(client, db):
    stadt = mandant_anlegen(db, "Musterstadt", "ST-MS", MandantArt.STADT, nummer=3)
    mandant_anlegen(db, "Musterkreis", "KR-MK", MandantArt.KREIS, nummer=100)
    benutzer_anlegen(db, "zentral-admin", None, rolle=Rolle.ADMIN)
    anmelden(client, "zentral-admin")
    # 001 belegt der Mandant aus der Ersteinrichtung, 003 die Stadt.
    assert 'value="002"' in client.get("/verwaltung/mandanten/neu").text
    assert _standort(client, stadt, "Rathaus", strasse="Markt", hausnummer="1").status_code == 303

    def speichern(nummer: str):
        daten = {
            "mandant_id": str(stadt.id),
            "name": "Musterstadt",
            "kennzeichen": "ST-MS",
            "art": MandantArt.STADT.value,
            "nummer": nummer,
            "aktiv": "1",
        }
        return absenden(client, "/verwaltung/mandanten/speichern", daten, "/verwaltung/mandanten")

    assert speichern("100").status_code == 409
    assert speichern("1000").status_code == 400
    assert speichern("110").status_code == 303
    db.expire_all()
    assert db.get(Mandant, stadt.id).nummer == 110
    assert db.query(Standort).one().kurzzeichen == "110MUSMAR001"


def test_bestandsdatenbank_erhaelt_nummern_und_kuerzel(db):
    gemeinde = mandant_anlegen(db, "Musterhausen", "GEM-MH")
    stadt = mandant_anlegen(db, "Musterstadt", "ST-MS", MandantArt.STADT)
    for name, mandant, strasse, alt in (
        ("Rathaus", gemeinde, "Hauptstraße 12a", "RH"),
        ("Bauhof", gemeinde, "Hauptstraße 12 a", "BH"),
        ("Schule", stadt, "Am Markt", None),
    ):
        db.add(
            Standort(
                mandant_id=mandant.id,
                name=name,
                ort=mandant.name,
                strasse=strasse,
                kurzzeichen=alt,
            )
        )
    db.commit()

    # Schema frueherer Versionen nachstellen: ohne Nummer, Hausnummer und eindeutige Indizes.
    with engine.begin() as verbindung:
        for tabelle, index in (
            (Mandant.__table__, "uq_mandanten_nummer"),
            (Standort.__table__, "uq_standorte_kurzzeichen"),
        ):
            next(i for i in tabelle.indexes if i.name == index).drop(verbindung)
        verbindung.execute(text("ALTER TABLE mandanten DROP COLUMN nummer"))
        verbindung.execute(text("ALTER TABLE standorte DROP COLUMN hausnummer"))

    kuerzel_einfuehren()

    db.expire_all()
    assert [m.nummer for m in db.query(Mandant).order_by(Mandant.id)] == [1, 2]
    standorte = {s.name: s for s in db.query(Standort)}
    rathaus = standorte["Rathaus"]
    assert (rathaus.strasse, rathaus.hausnummer, rathaus.kurzzeichen) == (
        "Hauptstraße",
        "12a",
        "001MUSHAU12A",
    )
    # Gleiche Anschrift: der aeltere Standort erhaelt das Kuerzel, der juengere keines.
    assert standorte["Bauhof"].kurzzeichen is None
    assert standorte["Schule"].kurzzeichen == "002MUSAMM000"
    indizes = {
        i["name"] for t in ("mandanten", "standorte") for i in inspect(engine).get_indexes(t)
    }
    assert {"uq_mandanten_nummer", "uq_standorte_kurzzeichen"} <= indizes
    spalte = next(s for s in inspect(engine).get_columns("mandanten") if s["name"] == "nummer")
    assert spalte["nullable"] is (engine.dialect.name != "mysql")

    # Ein zweiter Lauf aendert nichts mehr.
    kuerzel_einfuehren()
    db.expire_all()
    assert db.get(Standort, rathaus.id).hausnummer == "12a"
