from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.kuerzel import standort_kuerzel


class MandantArt(enum.StrEnum):
    __str__ = enum.Enum.__str__

    AMT = "Amt"
    GEMEINDE = "Gemeinde"
    STADT = "Stadt"
    KREIS = "Kreis"
    ZWECKVERBAND = "Zweckverband"
    SONSTIGE = "Sonstige"


class Rolle(enum.StrEnum):
    __str__ = enum.Enum.__str__

    LESER = "Leser"
    BEARBEITER = "Bearbeiter"
    MANDANT_ADMIN = "Mandant-Administrator"
    ADMIN = "Administrator"


class Leitungsart(enum.StrEnum):
    __str__ = enum.Enum.__str__

    WAN = "WAN"
    TK = "TK"


class Technologie(enum.StrEnum):
    __str__ = enum.Enum.__str__

    MPLS = "MPLS"
    SD_WAN = "SD-WAN"
    ETHERNET = "Ethernet / Standleitung"
    GLASFASER = "Glasfaser"
    DSL = "DSL / VDSL"
    SDSL = "SDSL"
    KABEL = "Kabel (DOCSIS)"
    MOBILFUNK = "Mobilfunk (LTE/5G)"
    RICHTFUNK = "Richtfunk"
    SATELLIT = "Satellit"
    SIP_TRUNK = "SIP-Trunk"
    ISDN_PMX = "ISDN Primaermultiplex"
    ISDN_S0 = "ISDN Basisanschluss"
    ANALOG = "Analoganschluss"
    SONSTIGE = "Sonstige"


class LeitungStatus(enum.StrEnum):
    __str__ = enum.Enum.__str__

    GEPLANT = "geplant"
    BESTELLT = "bestellt"
    IN_AUFBAU = "in Aufbau"
    AKTIV = "aktiv"
    GESTOERT = "gestoert"
    GEKUENDIGT = "gekuendigt"
    AUSSER_BETRIEB = "ausser Betrieb"


class IpArt(enum.StrEnum):
    __str__ = enum.Enum.__str__

    EINZEL = "Einzel-IP"
    NETZ = "IP-Netz"


class RufnummernArt(enum.StrEnum):
    __str__ = enum.Enum.__str__

    EINZEL = "Einzelrufnummer"
    BLOCK = "Rufnummernblock"


class UebergabeMedium(enum.StrEnum):
    __str__ = enum.Enum.__str__

    KUPFER = "Kupfer (RJ45)"
    LWL_SINGLEMODE = "LWL Singlemode"
    LWL_MULTIMODE = "LWL Multimode"
    KOAX = "Koax"
    FUNK = "Funk"
    SONSTIGE = "Sonstige"


class AnfrageStatus(enum.StrEnum):
    __str__ = enum.Enum.__str__

    ENTWURF = "Entwurf"
    VERSENDET = "versendet"
    ANGEBOTE_ERHALTEN = "Angebote erhalten"
    ENTSCHIEDEN = "entschieden"
    BEAUFTRAGT = "beauftragt"
    ABGEBROCHEN = "abgebrochen"


class AngebotStatus(enum.StrEnum):
    __str__ = enum.Enum.__str__

    ANGEFRAGT = "angefragt"
    ANGEBOTEN = "angeboten"
    ABGELEHNT = "abgelehnt"
    BEAUFTRAGT = "beauftragt"
    KEIN_ANGEBOT = "kein Angebot"


class TimestampMixin:
    erstellt_am: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    geaendert_am: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Mandant(TimestampMixin, Base):
    """Organisatorische Einheit, z.B. Amt, Gemeinde, Stadt oder Kreis."""

    __tablename__ = "mandanten"
    __table_args__ = (Index("uq_mandanten_nummer", "nummer", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    kennzeichen: Mapped[str] = mapped_column(String(20), unique=True)
    # Numerisches Kuerzel (1-999), Anfang aller Standortkuerzel des Mandanten.
    nummer: Mapped[int] = mapped_column(Integer)
    art: Mapped[MandantArt] = mapped_column(Enum(MandantArt), default=MandantArt.SONSTIGE)
    uebergeordnet_id: Mapped[int | None] = mapped_column(
        ForeignKey("mandanten.id", ondelete="RESTRICT")
    )
    uebergeordnet: Mapped[Mandant | None] = relationship(
        remote_side="Mandant.id", back_populates="untergeordnete"
    )
    untergeordnete: Mapped[list[Mandant]] = relationship(
        back_populates="uebergeordnet", order_by="Mandant.name"
    )
    aktiv: Mapped[bool] = mapped_column(Boolean, default=True)
    notizen: Mapped[str | None] = mapped_column(Text)

    @property
    def anzeigename(self) -> str:
        return f"{self.art.value} {self.name}"

    @property
    def nummer_text(self) -> str:
        return f"{self.nummer:03d}" if self.nummer is not None else ""

    @property
    def auswahlname(self) -> str:
        """Darstellung in Auswahlfeldern, z.B. "110 - Stadt Musterstadt"."""
        return f"{self.nummer_text} - {self.anzeigename}" if self.nummer_text else self.anzeigename

    def nachfahren_ids(self) -> set[int]:
        ids = {self.id}
        for kind in self.untergeordnete:
            ids |= kind.nachfahren_ids()
        return ids

    def __str__(self) -> str:
        return self.anzeigename


class Benutzer(TimestampMixin, Base):
    __tablename__ = "benutzer"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    benutzername: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str | None] = mapped_column(String(200))
    passwort_hash: Mapped[str] = mapped_column(String(255))
    rolle: Mapped[Rolle] = mapped_column(Enum(Rolle), default=Rolle.LESER)

    # Administratoren sind global und haben keinen Mandanten; alle anderen Rollen genau einen.
    mandant_id: Mapped[int | None] = mapped_column(ForeignKey("mandanten.id", ondelete="RESTRICT"))
    mandant: Mapped[Mandant | None] = relationship()
    sieht_untergeordnete: Mapped[bool] = mapped_column(Boolean, default=False)

    aktiv: Mapped[bool] = mapped_column(Boolean, default=True)
    passwort_aendern: Mapped[bool] = mapped_column(Boolean, default=True)
    fehlversuche: Mapped[int] = mapped_column(Integer, default=0)
    gesperrt_bis: Mapped[datetime | None] = mapped_column(DateTime)
    letzter_login: Mapped[datetime | None] = mapped_column(DateTime)
    passwort_geaendert_am: Mapped[datetime | None] = mapped_column(DateTime)

    @property
    def ist_admin(self) -> bool:
        return self.rolle == Rolle.ADMIN

    @property
    def darf_schreiben(self) -> bool:
        return self.rolle != Rolle.LESER

    @property
    def darf_verwalten(self) -> bool:
        return self.rolle in (Rolle.ADMIN, Rolle.MANDANT_ADMIN)

    @property
    def mandant_gesperrt(self) -> bool:
        """Die Sperre eines Mandanten betrifft dessen Konten, nicht die globalen Administratoren."""
        if self.ist_admin:
            return False
        return self.mandant is None or not self.mandant.aktiv

    @property
    def zuordnung(self) -> str:
        if self.ist_admin:
            return "Alle Mandanten (global)"
        return self.mandant.anzeigename if self.mandant else "-"

    def __str__(self) -> str:
        return self.name


class AuditEintrag(Base):
    """Protokoll aendernder Zugriffe; wird nie ueber die Oberflaeche geaendert."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_zeitpunkt_mandant", "zeitpunkt", "mandant_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    zeitpunkt: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    benutzername: Mapped[str] = mapped_column(String(80))
    mandant_id: Mapped[int | None] = mapped_column(Integer)
    mandant_name: Mapped[str | None] = mapped_column(String(160))
    aktion: Mapped[str] = mapped_column(String(40))
    objekt_typ: Mapped[str] = mapped_column(String(40))
    objekt_id: Mapped[int | None] = mapped_column(Integer)
    beschreibung: Mapped[str | None] = mapped_column(String(500))
    ip: Mapped[str | None] = mapped_column(String(64))


class Standort(TimestampMixin, Base):
    __tablename__ = "standorte"
    __table_args__ = (
        UniqueConstraint("mandant_id", "name", name="uq_standort_mandant_name"),
        Index("uq_standorte_kurzzeichen", "kurzzeichen", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mandant_id: Mapped[int] = mapped_column(
        ForeignKey("mandanten.id", ondelete="RESTRICT"), index=True
    )
    mandant: Mapped[Mandant] = relationship()

    name: Mapped[str] = mapped_column(String(120))
    # Wird immer aus Mandantennummer und Anschrift gebildet, siehe app.kuerzel.
    kurzzeichen: Mapped[str | None] = mapped_column(String(20))
    strasse: Mapped[str | None] = mapped_column(String(160))
    hausnummer: Mapped[str | None] = mapped_column(String(10))
    plz: Mapped[str | None] = mapped_column(String(10))
    ort: Mapped[str | None] = mapped_column(String(120))
    land: Mapped[str] = mapped_column(String(60), default="Deutschland")
    ansprechpartner: Mapped[str | None] = mapped_column(String(120))
    telefon: Mapped[str | None] = mapped_column(String(60))
    notizen: Mapped[str | None] = mapped_column(Text)

    @property
    def anschrift(self) -> str:
        teile = [
            " ".join(filter(None, [self.strasse, self.hausnummer])),
            " ".join(filter(None, [self.plz, self.ort])),
            self.land,
        ]
        return ", ".join(t for t in teile if t)

    def kuerzel_berechnen(self) -> str:
        return standort_kuerzel(self.mandant.nummer, self.ort, self.strasse, self.hausnummer)

    @property
    def auswahlname(self) -> str:
        """Darstellung in Auswahlfeldern, z.B. "110XXXXXX000 - Rathaus"."""
        return f"{self.kurzzeichen} - {self.name}" if self.kurzzeichen else self.name

    def __str__(self) -> str:
        return self.name


class Provider(TimestampMixin, Base):
    """Provider sind global und werden nur von Administratoren gepflegt."""

    __tablename__ = "provider"
    __table_args__ = (Index("uq_provider_name", "name", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kundennummer: Mapped[str | None] = mapped_column(String(60))
    ansprechpartner: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(160))
    telefon: Mapped[str | None] = mapped_column(String(60))
    webseite: Mapped[str | None] = mapped_column(String(200))
    stoerungshotline: Mapped[str | None] = mapped_column(String(60))
    notizen: Mapped[str | None] = mapped_column(Text)

    def __str__(self) -> str:
        return self.name


class Leitung(TimestampMixin, Base):
    __tablename__ = "leitungen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mandant_id: Mapped[int] = mapped_column(
        ForeignKey("mandanten.id", ondelete="RESTRICT"), index=True
    )
    mandant: Mapped[Mandant] = relationship()

    art: Mapped[Leitungsart] = mapped_column(Enum(Leitungsart), default=Leitungsart.WAN)
    technologie: Mapped[Technologie] = mapped_column(
        Enum(Technologie), default=Technologie.SONSTIGE
    )
    status: Mapped[LeitungStatus] = mapped_column(
        Enum(LeitungStatus), default=LeitungStatus.GEPLANT
    )

    provider_id: Mapped[int | None] = mapped_column(ForeignKey("provider.id", ondelete="SET NULL"))
    standort_a_id: Mapped[int | None] = mapped_column(
        ForeignKey("standorte.id", ondelete="SET NULL")
    )
    standort_b_id: Mapped[int | None] = mapped_column(
        ForeignKey("standorte.id", ondelete="SET NULL")
    )

    provider: Mapped[Provider | None] = relationship()
    standort_a: Mapped[Standort | None] = relationship(foreign_keys=[standort_a_id])
    standort_b: Mapped[Standort | None] = relationship(foreign_keys=[standort_b_id])
    # Kennung der Leitung beim Provider, z.B. Auftrags- oder Leitungsnummer.
    provider_kennung: Mapped[str | None] = mapped_column(String(120))
    tk_bevorrechtigt: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    # Technische Daten
    bandbreite_down_mbit: Mapped[int | None] = mapped_column(Integer)
    bandbreite_up_mbit: Mapped[int | None] = mapped_column(Integer)
    feste_ip: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ip_adressen: Mapped[list[IpAdresse]] = relationship(
        back_populates="leitung", cascade="all, delete-orphan", order_by="IpAdresse.reihenfolge"
    )
    nat: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Nur bei NAT gepflegt.
    ip_lan_netz: Mapped[str | None] = mapped_column(String(120))
    router_typ: Mapped[str | None] = mapped_column(String(120))
    sla: Mapped[str | None] = mapped_column(String(120))

    # TK-Anteil; Sprachkanaele und Rufnummern werden nur damit gepflegt.
    tk: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sprachkanaele: Mapped[int | None] = mapped_column(Integer)
    rufnummern: Mapped[list[Rufnummer]] = relationship(
        back_populates="leitung", cascade="all, delete-orphan", order_by="Rufnummer.reihenfolge"
    )

    # Uebergabepunkt des Providers
    uebergabe_geraet: Mapped[str | None] = mapped_column(String(120))
    uebergabe_port: Mapped[str | None] = mapped_column(String(60))
    uebergabe_medium: Mapped[UebergabeMedium | None] = mapped_column(Enum(UebergabeMedium))

    # Kaufmaennische Daten
    vertragsnummer: Mapped[str | None] = mapped_column(String(120))
    kosten_monatlich: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    kosten_einmalig: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    vertragsbeginn: Mapped[date | None] = mapped_column(Date)
    vertragsende: Mapped[date | None] = mapped_column(Date)
    kuendigungsfrist_monate: Mapped[int | None] = mapped_column(Integer)
    verlaengerung_monate: Mapped[int | None] = mapped_column(Integer)

    notizen: Mapped[str | None] = mapped_column(Text)

    anfrage_id: Mapped[int | None] = mapped_column(
        ForeignKey("angebotsanfragen.id", ondelete="SET NULL")
    )
    anfrage: Mapped[Angebotsanfrage | None] = relationship(back_populates="leitungen")

    @property
    def bandbreite_text(self) -> str:
        if self.bandbreite_down_mbit is None and self.bandbreite_up_mbit is None:
            return "-"
        down = self.bandbreite_down_mbit or 0
        up = self.bandbreite_up_mbit or 0
        return f"{down} / {up} Mbit/s"

    @property
    def anzeigename(self) -> str:
        """Leitungen haben keine eigene Bezeichnung: "Standortkuerzel - Provider"."""
        teile = []
        if self.standort_a:
            teile.append(self.standort_a.kurzzeichen or self.standort_a.name)
        if self.provider:
            teile.append(self.provider.name)
        return " - ".join(teile) if teile else f"Leitung #{self.id}"

    @property
    def feste_ip_text(self) -> str:
        if not self.feste_ip:
            return "nein"
        return ", ".join(e.anzeige for e in self.ip_adressen) or "ja"

    @property
    def rufnummern_text(self) -> str:
        return ", ".join(r.anzeige for r in self.rufnummern)

    def __str__(self) -> str:
        return self.anzeigename


class IpAdresse(Base):
    """Feste IP einer Leitung: Einzel-IP oder IP-Netz in CIDR-Schreibweise."""

    __tablename__ = "leitung_ip_adressen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    leitung_id: Mapped[int] = mapped_column(
        ForeignKey("leitungen.id", ondelete="CASCADE"), index=True
    )
    leitung: Mapped[Leitung] = relationship(back_populates="ip_adressen")
    reihenfolge: Mapped[int] = mapped_column(Integer, default=0)
    art: Mapped[IpArt] = mapped_column(Enum(IpArt))
    adresse: Mapped[str] = mapped_column(String(50))
    bemerkung: Mapped[str | None] = mapped_column(String(160))

    @property
    def anzeige(self) -> str:
        return f"{self.art.value} {self.adresse}"


class Rufnummer(Base):
    """Einzelrufnummer oder Rufnummernblock (Stammnummer mit Durchwahlbereich)."""

    __tablename__ = "leitung_rufnummern"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    leitung_id: Mapped[int] = mapped_column(
        ForeignKey("leitungen.id", ondelete="CASCADE"), index=True
    )
    leitung: Mapped[Leitung] = relationship(back_populates="rufnummern")
    reihenfolge: Mapped[int] = mapped_column(Integer, default=0)
    art: Mapped[RufnummernArt] = mapped_column(Enum(RufnummernArt))
    vorwahl: Mapped[str | None] = mapped_column(String(10))
    # Bei Bloecken die Stammnummer.
    rufnummer: Mapped[str] = mapped_column(String(20))
    durchwahl_von: Mapped[str | None] = mapped_column(String(6))
    durchwahl_bis: Mapped[str | None] = mapped_column(String(6))
    bemerkung: Mapped[str | None] = mapped_column(String(160))

    @property
    def anzeige(self) -> str:
        nummer = " ".join(filter(None, [self.vorwahl, self.rufnummer]))
        if self.art == RufnummernArt.BLOCK:
            return f"{nummer}-{self.durchwahl_von} bis -{self.durchwahl_bis}"
        return nummer


class Angebotsanfrage(TimestampMixin, Base):
    __tablename__ = "angebotsanfragen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mandant_id: Mapped[int] = mapped_column(
        ForeignKey("mandanten.id", ondelete="RESTRICT"), index=True
    )
    mandant: Mapped[Mandant] = relationship()

    titel: Mapped[str] = mapped_column(String(160))
    art: Mapped[Leitungsart] = mapped_column(Enum(Leitungsart), default=Leitungsart.WAN)
    status: Mapped[AnfrageStatus] = mapped_column(
        Enum(AnfrageStatus), default=AnfrageStatus.ENTWURF
    )

    standort_a_id: Mapped[int | None] = mapped_column(
        ForeignKey("standorte.id", ondelete="SET NULL")
    )
    standort_b_id: Mapped[int | None] = mapped_column(
        ForeignKey("standorte.id", ondelete="SET NULL")
    )
    standort_a: Mapped[Standort | None] = relationship(foreign_keys=[standort_a_id])
    standort_b: Mapped[Standort | None] = relationship(foreign_keys=[standort_b_id])

    wunsch_technologie: Mapped[Technologie | None] = mapped_column(Enum(Technologie))
    wunsch_down_mbit: Mapped[int | None] = mapped_column(Integer)
    wunsch_up_mbit: Mapped[int | None] = mapped_column(Integer)
    wunsch_sprachkanaele: Mapped[int | None] = mapped_column(Integer)
    wunsch_laufzeit_monate: Mapped[int | None] = mapped_column(Integer)
    wunsch_termin: Mapped[date | None] = mapped_column(Date)
    abgabefrist: Mapped[date | None] = mapped_column(Date)
    anforderungen: Mapped[str | None] = mapped_column(Text)
    notizen: Mapped[str | None] = mapped_column(Text)

    angebote: Mapped[list[Angebot]] = relationship(
        back_populates="anfrage", cascade="all, delete-orphan", order_by="Angebot.id"
    )
    leitungen: Mapped[list[Leitung]] = relationship(back_populates="anfrage")

    def __str__(self) -> str:
        return self.titel


class Angebot(TimestampMixin, Base):
    __tablename__ = "angebote"
    __table_args__ = (UniqueConstraint("anfrage_id", "provider_id", name="uq_anfrage_provider"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    anfrage_id: Mapped[int] = mapped_column(ForeignKey("angebotsanfragen.id", ondelete="CASCADE"))
    provider_id: Mapped[int] = mapped_column(ForeignKey("provider.id", ondelete="CASCADE"))

    anfrage: Mapped[Angebotsanfrage] = relationship(back_populates="angebote")
    provider: Mapped[Provider] = relationship()

    status: Mapped[AngebotStatus] = mapped_column(
        Enum(AngebotStatus), default=AngebotStatus.ANGEFRAGT
    )
    angebotsnummer: Mapped[str | None] = mapped_column(String(120))
    angefragt_am: Mapped[date | None] = mapped_column(Date)
    eingegangen_am: Mapped[date | None] = mapped_column(Date)
    gueltig_bis: Mapped[date | None] = mapped_column(Date)

    technologie: Mapped[Technologie | None] = mapped_column(Enum(Technologie))
    bandbreite_down_mbit: Mapped[int | None] = mapped_column(Integer)
    bandbreite_up_mbit: Mapped[int | None] = mapped_column(Integer)
    sprachkanaele: Mapped[int | None] = mapped_column(Integer)
    kosten_monatlich: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    kosten_einmalig: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    laufzeit_monate: Mapped[int | None] = mapped_column(Integer)
    bereitstellung_wochen: Mapped[int | None] = mapped_column(Integer)
    sla: Mapped[str | None] = mapped_column(String(120))
    dokument_link: Mapped[str | None] = mapped_column(String(300))
    notizen: Mapped[str | None] = mapped_column(Text)

    @property
    def tco(self) -> Decimal | None:
        """Gesamtkosten ueber die angebotene Laufzeit."""
        if self.kosten_monatlich is None:
            return None
        laufzeit = self.laufzeit_monate or 0
        return self.kosten_monatlich * laufzeit + (self.kosten_einmalig or Decimal(0))
