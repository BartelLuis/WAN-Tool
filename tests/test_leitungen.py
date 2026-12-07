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
    IpArt,
    Leitung,
    MandantArt,
    Provider,
    Rolle,
    Standort,
)
from tests.conftest import absenden, anmelden, benutzer_anlegen, mandant_anlegen


class _Formular(HTMLParser):
    def __init__(self, html: str):
        super().__init__()
        self.felder: dict[str, dict[str, str | None]] = {}
        self.optionen: list[dict[str, str | None]] = []
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attribute = dict(attrs)
        if tag in {"input", "select"} and (name := attribute.get("name")):
            self.felder[name] = attribute
        elif tag == "option":
            self.optionen.append(attribute)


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
    for name in ("tk_bevorrechtigt", "feste_ip", "nat"):
        assert formular.felder[name]["type"] == "checkbox"
        assert "checked" not in formular.felder[name]
        assert f'for="{formular.felder[name]["id"]}"' in antwort.text
    assert {"provider_kennung", "ip_art", "ip_adresse", "ip_lan_netz"} <= formular.felder.keys()
    assert not set(ENTFALLENE_LEITUNGSSPALTEN) & formular.felder.keys()
    assert {"Einzel-IP", "IP-Netz"} <= {o.get("value") for o in formular.optionen}
    for name in ("feste_ip", "nat"):
        assert f'data-abhaengig-von="{formular.felder[name]["id"]}"' in antwort.text
    assert '<script src="/static/app.js" defer>' in antwort.text


@pytest.mark.parametrize("art", ["WAN", "TK"])
def test_leitung_mit_fester_ip_und_nat(client, db, stadt, rathaus, telekom, art):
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
        ip_art=IpArt.EINZEL.value,
        ip_adresse="203.0.113.10",
        nat="1",
        ip_lan_netz="192.168.10.0/24",
    )
    assert antwort.status_code == 303
    leitung = db.query(Leitung).one()
    assert leitung.anzeigename == "110MUSHAU012 - Telekom"
    assert (leitung.provider_kennung, leitung.tk_bevorrechtigt) == ("DSL-4711", True)
    assert (leitung.feste_ip, leitung.ip_art, leitung.ip_adresse) == (
        True,
        IpArt.EINZEL,
        "203.0.113.10/32",
    )
    assert (leitung.nat, leitung.ip_lan_netz) == (True, "192.168.10.0/24")
    detail = client.get(f"/leitungen/{leitung.id}").text
    assert "110MUSHAU012 - Telekom" in detail
    assert "Einzel-IP 203.0.113.10/32" in detail

    bearbeiten = client.get(f"/leitungen/{leitung.id}/bearbeiten")
    assert bearbeiten.status_code == 200
    formular = _Formular(bearbeiten.text)
    for name in ("tk_bevorrechtigt", "feste_ip", "nat"):
        assert "checked" in formular.felder[name]
    for name, wert in (
        ("provider_kennung", "DSL-4711"),
        ("ip_adresse", "203.0.113.10/32"),
        ("ip_lan_netz", "192.168.10.0/24"),
    ):
        assert formular.felder[name]["value"] == wert
    ausgewaehlt = {o.get("value") for o in formular.optionen if "selected" in o}
    assert {art, "Einzel-IP"} <= ausgewaehlt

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
    assert (leitung.ip_art, leitung.ip_adresse, leitung.ip_lan_netz) == (None, None, None)

    formular = _Formular(client.get(f"/leitungen/{leitung.id}/bearbeiten").text)
    for name in ("tk_bevorrechtigt", "feste_ip", "nat"):
        assert "checked" not in formular.felder[name]
    for name in ("ip_adresse", "ip_lan_netz"):
        assert formular.felder[name]["value"] == ""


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
    assert db.query(Leitung).one().ip_adresse == gespeichert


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
    with engine.begin() as verbindung:
        for tabelle in (Angebot.__table__, Leitung.__table__, Provider.__table__):
            tabelle.drop(verbindung)
        alt.create(verbindung)
        Leitung.__table__.create(verbindung)
        Angebot.__table__.create(verbindung)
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

    leitung = Leitung(mandant_id=stadt_id, provider_id=2, ip_lan_netz="10.0.0.0/24")
    nur_dublette = Angebotsanfrage(mandant_id=stadt_id, titel="Nur Dublette")
    beide = Angebotsanfrage(mandant_id=stadt_id, titel="Beide")
    db.add_all([leitung, nur_dublette, beide])
    db.flush()
    db.add_all(
        [
            Angebot(anfrage_id=nur_dublette.id, provider_id=2),
            Angebot(anfrage_id=beide.id, provider_id=1),
            Angebot(anfrage_id=beide.id, provider_id=2),
        ]
    )
    db.commit()

    # Leitungen frueherer Versionen: Bezeichnung, Circuit-ID usw., aber ohne die neuen Felder.
    with engine.begin() as verbindung:
        for spalte in ("provider_kennung", "tk_bevorrechtigt", "feste_ip", "ip_art", "nat"):
            verbindung.execute(text(f"ALTER TABLE leitungen DROP COLUMN {spalte}"))
        verbindung.execute(text("ALTER TABLE leitungen DROP COLUMN ip_adresse"))
        for spalte in ENTFALLENE_LEITUNGSSPALTEN:
            verbindung.execute(text(f"ALTER TABLE leitungen ADD COLUMN {spalte} VARCHAR(100)"))
        verbindung.execute(text("UPDATE leitungen SET bezeichnung = 'WAN Rathaus'"))

    for _ in range(2):  # Der zweite Lauf darf nichts mehr aendern.
        leitungen_umstellen()
        provider_global_machen()

        pruefer = inspect(engine)
        assert "mandant_id" not in {s["name"] for s in pruefer.get_columns("provider")}
        assert any(
            i["name"] == "uq_provider_name" and i["unique"] for i in pruefer.get_indexes("provider")
        )
        spalten = {s["name"] for s in pruefer.get_columns("leitungen")}
        assert {"provider_kennung", "tk_bevorrechtigt", "feste_ip", "ip_art", "nat"} <= spalten
        assert not spalten & set(ENTFALLENE_LEITUNGSSPALTEN)
        assert any(
            fk["referred_table"] == "provider" for fk in pruefer.get_foreign_keys("angebote")
        )

        db.expire_all()
        provider = db.query(Provider).order_by(Provider.id).all()
        assert [(p.id, p.name) for p in provider] == [(1, "Telekom"), (3, "Vodafone")]
        assert (provider[0].kundennummer, provider[0].ansprechpartner) == ("K-4711", "Frau Muster")
        leitung = db.query(Leitung).one()
        assert leitung.provider_id == 1
        assert (leitung.nat, leitung.feste_ip, leitung.tk_bevorrechtigt) == (False, False, False)
        assert leitung.ip_lan_netz is None
        assert sorted((a.anfrage_id, a.provider_id) for a in db.query(Angebot)) == [
            (nur_dublette.id, 1),
            (beide.id, 1),
        ]
