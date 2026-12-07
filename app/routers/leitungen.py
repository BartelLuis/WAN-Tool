import ipaddress

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app import forms
from app.database import get_db
from app.deps import (
    Angemeldet,
    Bearbeiter,
    auswahl_mandanten,
    beschraenke,
    darf_bearbeiten,
    hole_bearbeitbar,
    hole_im_mandanten,
)
from app.models import (
    IpArt,
    Leitung,
    Leitungsart,
    LeitungStatus,
    Provider,
    Standort,
    Technologie,
)
from app.security import protokolliere
from app.services import leitungen_csv
from app.templating import templates

router = APIRouter(prefix="/leitungen", tags=["Leitungen"])


def _auswahllisten(db: Session, benutzer: Angemeldet) -> dict:
    """Sichtbare Standorte, alle (globalen) Provider und die waehlbaren Mandanten."""
    standorte = db.scalars(
        beschraenke(
            select(Standort).order_by(Standort.kurzzeichen, Standort.name),
            Standort,
            db,
            benutzer,
        )
    )
    providerliste = db.scalars(select(Provider).order_by(Provider.name))
    return {
        "standorte": list(standorte),
        "providerliste": list(providerliste),
        "mandanten": auswahl_mandanten(db, benutzer),
    }


def _gefiltert(
    db: Session,
    benutzer: Angemeldet,
    art: str,
    status: str,
    provider_id: str,
    suche: str,
) -> list[Leitung]:
    standort_a = aliased(Standort)
    standort_b = aliased(Standort)
    stmt = (
        select(Leitung)
        .outerjoin(standort_a, Leitung.standort_a_id == standort_a.id)
        .outerjoin(standort_b, Leitung.standort_b_id == standort_b.id)
        .outerjoin(Provider, Leitung.provider_id == Provider.id)
        # Sortiert wie der Anzeigename "Standortkuerzel - Provider".
        .order_by(
            standort_a.id.is_(None),
            standort_a.kurzzeichen,
            standort_a.name,
            Provider.name,
            Leitung.id,
        )
    )
    stmt = beschraenke(stmt, Leitung, db, benutzer)
    if art_enum := forms.to_enum(Leitungsart, art):
        stmt = stmt.where(Leitung.art == art_enum)
    if status_enum := forms.to_enum(LeitungStatus, status):
        stmt = stmt.where(Leitung.status == status_enum)
    if pid := forms.to_int(provider_id):
        stmt = stmt.where(Leitung.provider_id == pid)
    if begriff := forms.to_str(suche):
        muster = f"%{begriff}%"
        stmt = stmt.where(
            or_(
                Leitung.provider_kennung.like(muster),
                Leitung.vertragsnummer.like(muster),
                Leitung.rufnummernblock.like(muster),
                Leitung.ip_adresse.like(muster),
                Leitung.ip_lan_netz.like(muster),
                Provider.name.like(muster),
                standort_a.kurzzeichen.like(muster),
                standort_a.name.like(muster),
                standort_b.kurzzeichen.like(muster),
                standort_b.name.like(muster),
            )
        )
    return list(db.scalars(stmt))


@router.get("", response_class=HTMLResponse)
def liste(
    request: Request,
    benutzer: Angemeldet,
    db: Session = Depends(get_db),
    art: str = "",
    status: str = "",
    provider_id: str = "",
    suche: str = "",
):
    return templates.TemplateResponse(
        request,
        "leitungen/liste.html",
        {
            "leitungen": _gefiltert(db, benutzer, art, status, provider_id, suche),
            "filter": {"art": art, "status": status, "provider_id": provider_id, "suche": suche},
            **_auswahllisten(db, benutzer),
        },
    )


@router.get("/export.csv")
def export(
    request: Request,
    benutzer: Angemeldet,
    db: Session = Depends(get_db),
    art: str = "",
    status: str = "",
    provider_id: str = "",
    suche: str = "",
):
    leitungen = _gefiltert(db, benutzer, art, status, provider_id, suche)
    protokolliere(db, request, benutzer, "export", "Leitung", None, f"{len(leitungen)} Datensaetze")
    db.commit()
    return Response(
        # BOM, damit Excel die Umlaute korrekt erkennt
        content=("\ufeff" + leitungen_csv(leitungen)).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leitungen.csv"'},
    )


@router.get("/neu", response_class=HTMLResponse)
def neu(request: Request, bearbeiter: Bearbeiter, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request, "leitungen/formular.html", {"leitung": None, **_auswahllisten(db, bearbeiter)}
    )


@router.get("/{leitung_id}", response_class=HTMLResponse)
def detail(
    leitung_id: int,
    request: Request,
    benutzer: Angemeldet,
    db: Session = Depends(get_db),
):
    leitung = hole_im_mandanten(db, Leitung, leitung_id, benutzer)
    return templates.TemplateResponse(request, "leitungen/detail.html", {"leitung": leitung})


@router.get("/{leitung_id}/bearbeiten", response_class=HTMLResponse)
def bearbeiten(
    leitung_id: int,
    request: Request,
    bearbeiter: Bearbeiter,
    db: Session = Depends(get_db),
):
    leitung = hole_bearbeitbar(db, Leitung, leitung_id, bearbeiter)
    return templates.TemplateResponse(
        request, "leitungen/formular.html", {"leitung": leitung, **_auswahllisten(db, bearbeiter)}
    )


def _pruefe_zuordnung(
    db: Session,
    benutzer: Angemeldet,
    mandant_id: int,
    standort_a: int | None,
    standort_b: int | None,
    provider: int | None,
) -> None:
    """Standorte muessen zum Mandanten der Leitung gehoeren; Provider sind global."""
    for standort_id in (standort_a, standort_b):
        if standort_id is None:
            continue
        standort = hole_im_mandanten(db, Standort, standort_id, benutzer)
        if standort.mandant_id != mandant_id:
            raise HTTPException(
                status_code=400,
                detail="Standorte muessen zum gewaehlten Mandanten gehoeren.",
            )
    if provider is not None and db.get(Provider, provider) is None:
        raise HTTPException(status_code=404, detail="Provider nicht gefunden.")


def _cidr(wert: str, art: IpArt, feld: str) -> str | None:
    """Prueft eine Adresse bzw. ein Netz in CIDR-Schreibweise und gibt sie einheitlich zurueck.

    Eine Einzel-IP wird immer mit vollem Praefix gespeichert (/32 bzw. /128).
    """
    text = forms.to_str(wert)
    if text is None:
        return None
    if art == IpArt.EINZEL:
        try:
            adresse = ipaddress.ip_interface(text)
        except ValueError:
            adresse = None
        if adresse is None or adresse.network.prefixlen != adresse.max_prefixlen:
            raise HTTPException(
                status_code=400,
                detail=f"{feld}: {text} ist keine einzelne IP-Adresse "
                "(z.B. 203.0.113.10 oder 203.0.113.10/32).",
            )
        return str(adresse)
    try:
        if "/" not in text:
            raise ValueError
        return str(ipaddress.ip_network(text))
    except ValueError:
        try:
            gemeint = ipaddress.ip_network(text, strict=False) if "/" in text else None
        except ValueError:
            gemeint = None
        hinweis = f" Gemeint ist vermutlich {gemeint}." if gemeint else ""
        raise HTTPException(
            status_code=400,
            detail=f"{feld}: {text} ist kein IP-Netz in CIDR-Schreibweise "
            f"(z.B. 203.0.113.8/29).{hinweis}",
        ) from None


@router.post("/speichern")
def speichern(
    request: Request,
    bearbeiter: Bearbeiter,
    db: Session = Depends(get_db),
    leitung_id: str = Form(""),
    mandant_id: str = Form(...),
    art: str = Form(Leitungsart.WAN.value),
    technologie: str = Form(Technologie.SONSTIGE.value),
    status: str = Form(LeitungStatus.GEPLANT.value),
    provider_id: str = Form(""),
    provider_kennung: str = Form(""),
    tk_bevorrechtigt: str = Form(""),
    standort_a_id: str = Form(""),
    standort_b_id: str = Form(""),
    bandbreite_down_mbit: str = Form(""),
    bandbreite_up_mbit: str = Form(""),
    sprachkanaele: str = Form(""),
    rufnummernblock: str = Form(""),
    feste_ip: str = Form(""),
    ip_art: str = Form(""),
    ip_adresse: str = Form(""),
    nat: str = Form(""),
    ip_lan_netz: str = Form(""),
    router_typ: str = Form(""),
    sla: str = Form(""),
    vertragsnummer: str = Form(""),
    kosten_monatlich: str = Form(""),
    kosten_einmalig: str = Form(""),
    vertragsbeginn: str = Form(""),
    vertragsende: str = Form(""),
    kuendigungsfrist_monate: str = Form(""),
    verlaengerung_monate: str = Form(""),
    notizen: str = Form(""),
):
    ziel_mandant = forms.to_int(mandant_id)
    if ziel_mandant is None or not darf_bearbeiten(db, bearbeiter, ziel_mandant):
        raise HTTPException(status_code=403, detail="Unzulaessiger Mandant.")

    a_id, b_id, p_id = (
        forms.to_int(standort_a_id),
        forms.to_int(standort_b_id),
        forms.to_int(provider_id),
    )
    _pruefe_zuordnung(db, bearbeiter, ziel_mandant, a_id, b_id, p_id)

    mit_fester_ip = forms.to_str(feste_ip) is not None
    mit_nat = forms.to_str(nat) is not None
    ip_art_enum = forms.to_enum(IpArt, ip_art, IpArt.EINZEL) if mit_fester_ip else None
    adresse = _cidr(ip_adresse, ip_art_enum, "Feste IP") if ip_art_enum else None
    lan_netz = _cidr(ip_lan_netz, IpArt.NETZ, "LAN-Netz") if mit_nat else None

    lid = forms.to_int(leitung_id)
    leitung = hole_bearbeitbar(db, Leitung, lid, bearbeiter) if lid else Leitung()

    leitung.mandant_id = ziel_mandant
    leitung.art = forms.to_enum(Leitungsart, art, Leitungsart.WAN)
    leitung.technologie = forms.to_enum(Technologie, technologie, Technologie.SONSTIGE)
    leitung.status = forms.to_enum(LeitungStatus, status, LeitungStatus.GEPLANT)
    leitung.provider_id = p_id
    leitung.provider_kennung = forms.to_str(provider_kennung)
    leitung.tk_bevorrechtigt = forms.to_str(tk_bevorrechtigt) is not None
    leitung.standort_a_id = a_id
    leitung.standort_b_id = b_id
    leitung.bandbreite_down_mbit = forms.to_int(bandbreite_down_mbit)
    leitung.bandbreite_up_mbit = forms.to_int(bandbreite_up_mbit)
    leitung.sprachkanaele = forms.to_int(sprachkanaele)
    leitung.rufnummernblock = forms.to_str(rufnummernblock)
    leitung.feste_ip = mit_fester_ip
    leitung.ip_art = ip_art_enum
    leitung.ip_adresse = adresse
    leitung.nat = mit_nat
    leitung.ip_lan_netz = lan_netz
    leitung.router_typ = forms.to_str(router_typ)
    leitung.sla = forms.to_str(sla)
    leitung.vertragsnummer = forms.to_str(vertragsnummer)
    leitung.kosten_monatlich = forms.to_decimal(kosten_monatlich)
    leitung.kosten_einmalig = forms.to_decimal(kosten_einmalig)
    leitung.vertragsbeginn = forms.to_date(vertragsbeginn)
    leitung.vertragsende = forms.to_date(vertragsende)
    leitung.kuendigungsfrist_monate = forms.to_int(kuendigungsfrist_monate)
    leitung.verlaengerung_monate = forms.to_int(verlaengerung_monate)
    leitung.notizen = forms.to_str(notizen)

    db.add(leitung)
    db.flush()
    # Standort und Provider fuer den Anzeigenamen neu laden.
    db.expire(leitung, ["standort_a", "standort_b", "provider"])
    protokolliere(
        db,
        request,
        bearbeiter,
        "gespeichert",
        "Leitung",
        leitung.id,
        leitung.anzeigename,
        mandant_id=ziel_mandant,
    )
    db.commit()
    return RedirectResponse(f"/leitungen/{leitung.id}", status_code=303)


@router.post("/{leitung_id}/loeschen")
def loeschen(
    leitung_id: int,
    request: Request,
    bearbeiter: Bearbeiter,
    db: Session = Depends(get_db),
):
    leitung = hole_bearbeitbar(db, Leitung, leitung_id, bearbeiter)
    protokolliere(
        db,
        request,
        bearbeiter,
        "geloescht",
        "Leitung",
        leitung.id,
        leitung.anzeigename,
        mandant_id=leitung.mandant_id,
    )
    db.delete(leitung)
    db.commit()
    return RedirectResponse("/leitungen", status_code=303)
