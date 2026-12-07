"""Leitungsformular und globale Provider."""

from __future__ import annotations

from html.parser import HTMLParser

import pytest
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    insert,
    inspect,
    text,
)

from app.database import engine
from app.migrationen import ENTFALLENE_LEITUNGSSPALTEN, leitungen_umstellen, provider_global_machen
from app.models import (
    Angebot,
    Angebotsanfrage,
    IpAdresse,
    IpArt,
    Leitung,
    Leitungsart,
    MandantArt,
    Provider,
    Rolle,
    Rufnummer,
    RufnummernArt,
    Standort,
    UebergabeMedium,
)
from tests.conftest import absenden, anmelden, benutzer_anlegen, mandant_anlegen

_LEERE_ELEMENTE = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta"}


class _Formular(HTMLParser):
    """Eingabefelder samt dem Schalter, von dem sie abhaengen (data-abhaengig-von).

    Felder in Zeilenvorlagen (<template>) werden nicht erfasst.
    """

    def __init__(self, html: str):
        super().__init__()
        self.felder: dict[str, list[dict[str, str | None]]] = {}
        self.optionen: list[dict[str, str | None]] = []
        self._offen: list[tuple[str, str | None]] = []
        self._auswahl: str | None = None
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attribute = dict(attrs)
        if tag not in _LEERE_ELEMENTE:
            self._offen.append((tag, attribute.get("data-abhaengig-von")))
        if any(t == "template" for t, _ in self._offen):
            return
        if tag == "option":
            self.optionen.append({**attribute, "auswahl": self._auswahl})
            return
        if tag == "select":
            self._auswahl = attribute.get("name")
        if tag in {"input", "select"} and (name := attribute.get("name")):
            schalter = next((s for _, s in reversed(self._offen) if s), None)
            self.felder.setdefault(name, []).append({**attribute, "abhaengig_von": schalter})

    def handle_endtag(self, tag: str) -> None:
        if any(t == tag for t, _ in self._offen):
            while self._offen.pop()[0] != tag:
                pass

    def feld(self, name: str) -> dict[str, str | None]:
        (eintrag,) = self.felder[name]
        return eintrag

    def werte(self, name: str) -> list[str | None]:
        return [f.get("value") for f in self.felder.get(name, [])]

    def auswahl(self, name: str, nur_ausgewaehlt: bool = True) -> list[str | None]:
        return [
            o.get("value")
            for o in self.optionen
            if o["auswahl"] == name and ("selected" in o or not nur_ausgewaehlt)
        ]


@pytest.fixture
def stadt(db):
    return mandant_anlegen(db, "Musterstadt", "ST-MS", MandantArt.STADT, nummer=110)


@pytest.fixture
def rathaus(db, stadt):
    standort = Standort(mandant_id=stadt.id, name="Rathaus", kurzzeichen="110MUSHAU012")
    db.add(standort)
    db.commit()
    return standort


@pytest.fixture
def telekom(db):
    provider = Provider(name="Telekom")
    db.add(provider)
    db.commit()
    return provider


def _leitung_speichern(client, stadt, rathaus, telekom, **felder):
    daten = {
        "mandant_id": str(stadt.id),
        "standort_a_id": str(rathaus.id),
        "provider_id": str(telekom.id),
        **felder,
    }
    return absenden(client, "/leitungen/speichern", daten, referenz="/leitungen/neu")


def test_provider_sind_global_und_nur_von_administratoren_pflegbar(client, db, stadt):
    gemeinde = mandant_anlegen(db, "Musterhausen", "GEM-MH", nummer=2)
    benutzer_anlegen(db, "zentral-admin", None, rolle=Rolle.ADMIN)
    benutzer_anlegen(db, "stadt-ma", stadt)
    benutzer_anlegen(db, "gemeinde-ma", gemeinde)

    anmelden(client, "zentral-admin")
    antwort = absenden(client, "/provider/speichern", {"name": "Telekom", "kundennummer": "K-1"})
    assert antwort.status_code == 303
    assert absenden(client, "/provider/speichern", {"name": " telekom "}).status_code == 409
    assert db.query(Provider).count() == 1

    for benutzername in ("stadt-ma", "gemeinde-ma"):
        client.cookies.clear()
        anmelden(client, benutzername)
        assert "Telekom" in client.get("/leitungen/neu").text
        liste = client.get("/provider").text
        assert "Telekom" in liste
        assert "/provider/neu" not in liste
        assert client.get("/provider/neu").status_code == 403
        assert absenden(client, "/provider/speichern", {"name": "Eigener"}).status_code == 403
    assert db.query(Provider).count() == 1


def test_leitungsformular_enthaelt_neue_statt_entfallener_felder(
    client, db, stadt, rathaus, telekom
):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")

    antwort = client.get("/leitungen/neu")
    assert antwort.status_code == 200
    formular = _Formular(antwort.text)
    for name in ("tk_bevorrechtigt", "feste_ip", "nat", "tk"):
        schalter = formular.feld(name)
        assert schalter["type"] == "checkbox"
        assert "checked" not in schalter
        assert f'for="{schalter["id"]}"' in antwort.text
    for name, schalter in (
        ("ip_art", "feste_ip"),
        ("ip_adresse", "feste_ip"),
        ("ip_bemerkung", "feste_ip"),
        ("ip_lan_netz", "nat"),
        ("sprachkanaele", "tk"),
        ("rn_art", "tk"),
        ("rn_vorwahl", "tk"),
        ("rn_nummer", "tk"),
        ("rn_von", "tk"),
        ("rn_bis", "tk"),
        ("rn_bemerkung", "tk"),
    ):
        assert formular.feld(name)["abhaengig_von"] == formular.feld(schalter)["id"]
    for name in ("provider_kennung", "uebergabe_geraet", "uebergabe_port", "uebergabe_medium"):
        assert formular.feld(name)["abhaengig_von"] is None
    for name in ("bezeichnung", "circuit_id", "anschlusskennung", "ip_transfernetz"):
        assert name not in formular.felder
    assert "rufnummernblock" not in formular.felder

    # Je Tabelle eine leere Zeile; weitere kommen aus der Vorlage hinzu.
    assert formular.werte("ip_adresse") == [""]
    assert formular.auswahl("ip_art", nur_ausgewaehlt=False) == [a.value for a in IpArt]
    assert formular.auswahl("rn_art", nur_ausgewaehlt=False) == [a.value for a in RufnummernArt]
    assert formular.feld("rn_art")["data-zeilentyp"] == RufnummernArt.BLOCK.value
    for name in ("rn_von", "rn_bis"):
        assert "hidden" in formular.feld(name)
    assert formular.auswahl("uebergabe_medium", nur_ausgewaehlt=False) == [
        "",
        *(m.value for m in UebergabeMedium),
    ]
    for name in ("ip", "rufnummern"):
        assert f'<template id="vorlage-{name}">' in antwort.text
        assert f'id="tabelle-{name}"' in antwort.text
        assert f'data-zeile-hinzufuegen="{name}"' in antwort.text
    assert '<script src="/static/app.js" defer>' in antwort.text


@pytest.mark.parametrize("art", ["WAN", "TK"])
def test_leitung_mit_festen_ips_nat_und_uebergabe(client, db, stadt, rathaus, telekom, art):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")

    formular = client.get("/leitungen/neu").text
    assert "110 - Stadt Musterstadt" in formular
    assert "110MUSHAU012 - Rathaus" in formular

    antwort = _leitung_speichern(
        client,
        stadt,
        rathaus,
        telekom,
        art=art,
        provider_kennung="DSL-4711",
        tk_bevorrechtigt="1",
        feste_ip="1",
        ip_art=[IpArt.EINZEL.value, IpArt.NETZ.value, IpArt.EINZEL.value],
        ip_adresse=["203.0.113.10", " 198.51.100.0/29 ", ""],
        ip_bemerkung=["Router", "", ""],
        nat="1",
        ip_lan_netz="192.168.10.0/24",
        uebergabe_geraet="Provider-Router",
        uebergabe_port="LAN 1",
        uebergabe_medium=UebergabeMedium.LWL_SINGLEMODE.value,
    )
    assert antwort.status_code == 303
    leitung = db.query(Leitung).one()
    assert leitung.anzeigename == "110MUSHAU012 - Telekom"
    assert (leitung.provider_kennung, leitung.tk_bevorrechtigt) == ("DSL-4711", True)
    assert leitung.feste_ip
    assert [(e.reihenfolge, e.art, e.adresse, e.bemerkung) for e in leitung.ip_adressen] == [
        (0, IpArt.EINZEL, "203.0.113.10/32", "Router"),
        (1, IpArt.NETZ, "198.51.100.0/29", None),
    ]
    assert (leitung.nat, leitung.ip_lan_netz) == (True, "192.168.10.0/24")
    assert (leitung.uebergabe_geraet, leitung.uebergabe_port, leitung.uebergabe_medium) == (
        "Provider-Router",
        "LAN 1",
        UebergabeMedium.LWL_SINGLEMODE,
    )
    # Der TK-Anteil wird unabhaengig von der Art der Leitung gesetzt.
    assert not leitung.tk
    detail = client.get(f"/leitungen/{leitung.id}").text
    assert "110MUSHAU012 - Telekom" in detail
    assert "Einzel-IP 203.0.113.10/32" in detail
    assert "IP-Netz 198.51.100.0/29" in detail
    assert "Provider-Router" in detail
    assert "LWL Singlemode" in detail
    assert '<div class="card-header">TK</div>' not in detail
    assert "110MUSHAU012" in client.get("/leitungen", params={"suche": "198.51.100"}).text

    bearbeiten = client.get(f"/leitungen/{leitung.id}/bearbeiten")
    assert bearbeiten.status_code == 200
    formular = _Formular(bearbeiten.text)
    for name in ("tk_bevorrechtigt", "feste_ip", "nat"):
        assert "checked" in formular.feld(name)
    assert "checked" not in formular.feld("tk")
    assert formular.werte("ip_adresse") == ["203.0.113.10/32", "198.51.100.0/29"]
    assert formular.werte("ip_bemerkung") == ["Router", ""]
    assert formular.auswahl("ip_art") == [IpArt.EINZEL.value, IpArt.NETZ.value]
    for name, wert in (
        ("provider_kennung", "DSL-4711"),
        ("ip_lan_netz", "192.168.10.0/24"),
        ("uebergabe_geraet", "Provider-Router"),
        ("uebergabe_port", "LAN 1"),
    ):
        assert formular.feld(name)["value"] == wert
    assert formular.auswahl("art") == [art]
    assert formular.auswahl("uebergabe_medium") == [UebergabeMedium.LWL_SINGLEMODE.value]

    # Abgewaehlte Kennzeichen verwerfen die abhaengigen Angaben ohne Pruefung.
    antwort = _leitung_speichern(
        client,
        stadt,
        rathaus,
        telekom,
        leitung_id=str(leitung.id),
        art=art,
        ip_art=IpArt.NETZ.value,
        ip_adresse="ungueltig",
        ip_lan_netz="192.168.10.0/24",
    )
    assert antwort.status_code == 303
    db.expire_all()
    leitung = db.get(Leitung, leitung.id)
    assert (leitung.tk_bevorrechtigt, leitung.feste_ip, leitung.nat) == (False, False, False)
    assert (leitung.ip_adressen, leitung.ip_lan_netz) == ([], None)
    assert db.query(IpAdresse).count() == 0
    assert (leitung.uebergabe_geraet, leitung.uebergabe_medium) == (None, None)

    formular = _Formular(client.get(f"/leitungen/{leitung.id}/bearbeiten").text)
    for name in ("tk_bevorrechtigt", "feste_ip", "nat"):
        assert "checked" not in formular.feld(name)
    assert formular.werte("ip_adresse") == [""]
    assert formular.feld("ip_lan_netz")["value"] == ""


@pytest.mark.parametrize(
    ("felder", "gespeichert"),
    [
        ({"ip_art": IpArt.EINZEL.value, "ip_adresse": "2001:db8::1"}, "2001:db8::1/128"),
        ({"ip_art": IpArt.NETZ.value, "ip_adresse": "203.0.113.8/29"}, "203.0.113.8/29"),
    ],
)
def test_feste_ip_wird_in_cidr_gespeichert(
    client, db, stadt, rathaus, telekom, felder, gespeichert
):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")
    antwort = _leitung_speichern(client, stadt, rathaus, telekom, feste_ip="1", **felder)
    assert antwort.status_code == 303
    assert [e.adresse for e in db.query(IpAdresse)] == [gespeichert]


@pytest.mark.parametrize(
    ("felder", "hinweis"),
    [
        (
            {"feste_ip": "1", "ip_art": IpArt.NETZ.value, "ip_adresse": "203.0.113.9/29"},
            "Gemeint ist vermutlich 203.0.113.8/29",
        ),
        ({"feste_ip": "1", "ip_art": IpArt.NETZ.value, "ip_adresse": "203.0.113.8"}, "CIDR"),
        (
            {"feste_ip": "1", "ip_art": IpArt.EINZEL.value, "ip_adresse": "203.0.113.8/29"},
            "keine einzelne IP-Adresse",
        ),
        (
            {
                "feste_ip": "1",
                "ip_art": [IpArt.EINZEL.value, IpArt.NETZ.value],
                "ip_adresse": ["203.0.113.10", "203.0.113.10"],
            },
            "Feste IP, Zeile 2: 203.0.113.10 ist kein IP-Netz",
        ),
        (
            {"feste_ip": "1", "ip_art": IpArt.EINZEL.value, "ip_bemerkung": "Router"},
            "Feste IP, Zeile 1: Adresse fehlt.",
        ),
        (
            {"nat": "1", "ip_lan_netz": "192.168.10.1/24"},
            "Gemeint ist vermutlich 192.168.10.0/24",
        ),
    ],
)
def test_ungueltige_ip_angaben_werden_abgelehnt(
    client, db, stadt, rathaus, telekom, felder, hinweis
):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")
    antwort = _leitung_speichern(client, stadt, rathaus, telekom, **felder)
    assert antwort.status_code == 400
    assert hinweis in antwort.text
    assert db.query(Leitung).count() == 0


def test_tk_anteil_mit_einzelrufnummern_und_bloecken(client, db, stadt, rathaus, telekom):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")
    einzel, block = RufnummernArt.EINZEL.value, RufnummernArt.BLOCK.value

    antwort = _leitung_speichern(
        client,
        stadt,
        rathaus,
        telekom,
        art="WAN",
        tk="1",
        sprachkanaele="30",
        # Zeile 2 ist leer: Durchwahlen zaehlen bei Einzelrufnummern nicht.
        rn_art=[block, einzel, einzel],
        rn_vorwahl=["04101", "", "+49 4101"],
        rn_nummer=["795", "", "12 345"],
        rn_von=["0", "5", "1"],
        rn_bis=["99", "7", "9"],
        rn_bemerkung=["Zentrale", "", "Fax"],
        feste_ip="1",
        ip_art=IpArt.EINZEL.value,
        ip_adresse="203.0.113.10",
    )
    assert antwort.status_code == 303
    leitung = db.query(Leitung).one()
    assert (leitung.tk, leitung.sprachkanaele) == (True, 30)
    assert [
        (
            r.reihenfolge,
            r.art,
            r.vorwahl,
            r.rufnummer,
            r.durchwahl_von,
            r.durchwahl_bis,
            r.bemerkung,
        )
        for r in leitung.rufnummern
    ] == [
        (0, RufnummernArt.BLOCK, "04101", "795", "0", "99", "Zentrale"),
        (1, RufnummernArt.EINZEL, "+494101", "12345", None, None, "Fax"),
    ]
    assert leitung.rufnummern_text == "04101 795-0 bis -99, +494101 12345"

    detail = client.get(f"/leitungen/{leitung.id}").text
    assert '<div class="card-header">TK</div>' in detail
    assert "04101 795-0 bis -99" in detail
    assert "+494101 12345" in detail
    for suche in ("04101 795", "4101 12345"):
        assert "110MUSHAU012" in client.get("/leitungen", params={"suche": suche}).text
    assert "110MUSHAU012" not in client.get("/leitungen", params={"suche": "0815"}).text

    formular = _Formular(client.get(f"/leitungen/{leitung.id}/bearbeiten").text)
    assert "checked" in formular.feld("tk")
    assert formular.feld("sprachkanaele")["value"] == "30"
    assert formular.auswahl("rn_art") == [block, einzel]
    assert formular.werte("rn_vorwahl") == ["04101", "+494101"]
    assert formular.werte("rn_nummer") == ["795", "12345"]
    assert formular.werte("rn_von") == ["0", ""]
    assert formular.werte("rn_bemerkung") == ["Zentrale", "Fax"]
    assert ["hidden" in f for f in formular.felder["rn_von"]] == [False, True]

    # Ohne TK-Anteil entfallen Sprachkanaele und Rufnummern ohne Pruefung.
    antwort = _leitung_speichern(
        client,
        stadt,
        rathaus,
        telekom,
        leitung_id=str(leitung.id),
        art="TK",
        sprachkanaele="30",
        rn_art=einzel,
        rn_nummer="ungueltig",
        feste_ip="1",
        ip_art=IpArt.EINZEL.value,
        ip_adresse="203.0.113.10",
    )
    assert antwort.status_code == 303
    db.expire_all()
    leitung = db.get(Leitung, leitung.id)
    assert (leitung.tk, leitung.sprachkanaele, leitung.rufnummern) == (False, None, [])
    assert db.query(Rufnummer).count() == 0
    assert '<div class="card-header">TK</div>' not in client.get(f"/leitungen/{leitung.id}").text

    antwort = absenden(
        client,
        f"/leitungen/{leitung.id}/loeschen",
        {},
        referenz=f"/leitungen/{leitung.id}/bearbeiten",
    )
    assert antwort.status_code == 303
    assert (db.query(Leitung).count(), db.query(IpAdresse).count()) == (0, 0)


@pytest.mark.parametrize(
    ("felder", "hinweis"),
    [
        (
            {"rn_art": RufnummernArt.EINZEL.value, "rn_nummer": "12a45"},
            "Rufnummern, Zeile 1, Rufnummer: 12a45 ist ungueltig",
        ),
        (
            {"rn_art": RufnummernArt.EINZEL.value, "rn_vorwahl": "04-101", "rn_nummer": "4711"},
            "Rufnummern, Zeile 1, Vorwahl: 04-101 ist ungueltig",
        ),
        (
            {"rn_art": RufnummernArt.BLOCK.value, "rn_nummer": "795", "rn_von": "0"},
            "Ein Rufnummernblock braucht Durchwahl von und bis.",
        ),
        (
            {
                "rn_art": RufnummernArt.BLOCK.value,
                "rn_nummer": "795",
                "rn_von": "100",
                "rn_bis": "99",
            },
            "Durchwahl von (100) ist groesser als bis (99).",
        ),
        (
            {
                "rn_art": [RufnummernArt.EINZEL.value, RufnummernArt.BLOCK.value],
                "rn_nummer": ["4711", ""],
                "rn_bemerkung": ["", "Zentrale"],
            },
            "Rufnummern, Zeile 2: Stammnummer fehlt.",
        ),
    ],
)
def test_ungueltige_rufnummern_werden_abgelehnt(
    client, db, stadt, rathaus, telekom, felder, hinweis
):
    benutzer_anlegen(db, "stadt-ma", stadt)
    anmelden(client, "stadt-ma")
    antwort = _leitung_speichern(client, stadt, rathaus, telekom, tk="1", **felder)
    assert antwort.status_code == 400
    assert hinweis in antwort.text
    assert db.query(Leitung).count() == 0


def _alte_providertabelle() -> Table:
    """Providertabelle frueherer Versionen: je Mandant gepflegt."""
    metadaten = MetaData()
    Table("mandanten", metadaten, Column("id", Integer, primary_key=True))
    return Table(
        "provider",
        metadaten,
        Column("id", Integer, primary_key=True),
        Column(
            "mandant_id",
            ForeignKey("mandanten.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        Column("name", String(120), nullable=False),
        Column("kundennummer", String(60)),
        Column("ansprechpartner", String(120)),
        Column("email", String(160)),
        Column("telefon", String(60)),
        Column("webseite", String(200)),
        Column("stoerungshotline", String(60)),
        Column("notizen", Text),
        Column("erstellt_am", DateTime, server_default=func.now()),
        Column("geaendert_am", DateTime, server_default=func.now()),
        UniqueConstraint("mandant_id", "name", name="uq_provider_mandant_name"),
    )


def test_bestandsdatenbank_wird_umgestellt(db):
    gemeinde_id = mandant_anlegen(db, "Musterhausen", "GEM-MH", nummer=2).id
    stadt_id = mandant_anlegen(db, "Musterstadt", "ST-MS", MandantArt.STADT, nummer=110).id
    db.commit()  # Lesetransaktion beenden, sonst wartet DDL unter MySQL auf Metadatensperren.
    alt = _alte_providertabelle()
    kinder = (Angebot.__table__, IpAdresse.__table__, Rufnummer.__table__)
    with engine.begin() as verbindung:
        for tabelle in (*kinder, Leitung.__table__, Provider.__table__):
            tabelle.drop(verbindung)
        alt.create(verbindung)
        Leitung.__table__.create(verbindung)
        for tabelle in kinder:
            tabelle.create(verbindung)
        for zeile in (
            {"id": 1, "mandant_id": gemeinde_id, "name": "Telekom"},
            {
                "id": 2,
                "mandant_id": stadt_id,
                "name": "telekom",
                "kundennummer": "K-4711",
                "ansprechpartner": "Frau Muster",
            },
            {"id": 3, "mandant_id": stadt_id, "name": "Vodafone"},
        ):
            verbindung.execute(insert(alt).values(**zeile))

    leitungen = [
        Leitung(mandant_id=stadt_id, provider_id=2, ip_lan_netz="10.0.0.0/24"),
        Leitung(mandant_id=stadt_id, provider_id=3, sprachkanaele=30),
        Leitung(mandant_id=stadt_id, provider_id=3, art=Leitungsart.TK),
    ]
    nur_dublette = Angebotsanfrage(mandant_id=stadt_id, titel="Nur Dublette")
    beide = Angebotsanfrage(mandant_id=stadt_id, titel="Beide")
    db.add_all([*leitungen, nur_dublette, beide])
    db.flush()
    # Vor dem Commit merken: ein spaeteres Nachladen oeffnete eine Lesetransaktion.
    wan_id, kanaele_id, tk_id = (eintrag.id for eintrag in leitungen)
    dublette_id, beide_id = nur_dublette.id, beide.id
    db.add_all(
        [
            Angebot(anfrage_id=dublette_id, provider_id=2),
            Angebot(anfrage_id=beide_id, provider_id=1),
            Angebot(anfrage_id=beide_id, provider_id=2),
        ]
    )
    db.commit()

    # Leitungen frueherer Versionen: Bezeichnung, Circuit-ID, eine einzelne feste IP und der
    # Rufnummernblock als Freitext, aber ohne die neuen Felder.
    neue_spalten = (
        "provider_kennung",
        "tk_bevorrechtigt",
        "feste_ip",
        "nat",
        "tk",
        "uebergabe_geraet",
        "uebergabe_port",
        "uebergabe_medium",
    )
    with engine.begin() as verbindung:
        for spalte in neue_spalten:
            verbindung.execute(text(f"ALTER TABLE leitungen DROP COLUMN {spalte}"))
        for spalte in ENTFALLENE_LEITUNGSSPALTEN:
            verbindung.execute(text(f"ALTER TABLE leitungen ADD COLUMN {spalte} VARCHAR(100)"))
        verbindung.execute(
            text(
                "UPDATE leitungen SET bezeichnung = 'WAN Rathaus', "
                "rufnummernblock = '04101 795-0 bis -99'"
            )
        )
        for leitung_id, ip_art, ip_adresse in (
            (kanaele_id, "NETZ", "203.0.113.8/29"),
            (tk_id, None, "198.51.100.7/32"),
        ):
            verbindung.execute(
                text("UPDATE leitungen SET ip_art = :art, ip_adresse = :adresse WHERE id = :id"),
                {"art": ip_art, "adresse": ip_adresse, "id": leitung_id},
            )

    for _ in range(2):  # Der zweite Lauf darf nichts mehr aendern.
        leitungen_umstellen()
        provider_global_machen()

        pruefer = inspect(engine)
        assert "mandant_id" not in {s["name"] for s in pruefer.get_columns("provider")}
        assert any(
            i["name"] == "uq_provider_name" and i["unique"] for i in pruefer.get_indexes("provider")
        )
        spalten = {s["name"] for s in pruefer.get_columns("leitungen")}
        assert set(neue_spalten) <= spalten
        assert not spalten & set(ENTFALLENE_LEITUNGSSPALTEN)
        assert any(
            fk["referred_table"] == "provider" for fk in pruefer.get_foreign_keys("angebote")
        )

        db.expire_all()
        provider = db.query(Provider).order_by(Provider.id).all()
        assert [(p.id, p.name) for p in provider] == [(1, "Telekom"), (3, "Vodafone")]
        assert (provider[0].kundennummer, provider[0].ansprechpartner) == ("K-4711", "Frau Muster")
        wan = db.get(Leitung, wan_id)
        assert wan.provider_id == 1
        assert (wan.nat, wan.feste_ip, wan.tk_bevorrechtigt) == (False, False, False)
        assert wan.ip_lan_netz is None
        # Der TK-Anteil bleibt bei TK-Leitungen und Leitungen mit Sprachkanaelen sichtbar.
        assert {
            eintrag.id: (eintrag.tk, eintrag.feste_ip, eintrag.rufnummern)
            for eintrag in db.query(Leitung)
        } == {
            wan_id: (False, False, []),
            kanaele_id: (True, True, []),
            tk_id: (True, True, []),
        }
        assert [
            (e.leitung_id, e.reihenfolge, e.art, e.adresse)
            for e in db.query(IpAdresse).order_by(IpAdresse.leitung_id)
        ] == [
            (kanaele_id, 0, IpArt.NETZ, "203.0.113.8/29"),
            (tk_id, 0, IpArt.EINZEL, "198.51.100.7/32"),
        ]
        assert sorted((a.anfrage_id, a.provider_id) for a in db.query(Angebot)) == [
            (dublette_id, 1),
            (beide_id, 1),
        ]
