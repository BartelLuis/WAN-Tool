from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import forms
from app.database import get_db
from app.deps import Administrator, Angemeldet
from app.models import Provider
from app.security import protokolliere
from app.templating import templates

router = APIRouter(prefix="/provider", tags=["Provider"])


def _hole(db: Session, provider_id: int) -> Provider:
    eintrag = db.get(Provider, provider_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="Datensatz nicht gefunden.")
    return eintrag


@router.get("", response_class=HTMLResponse)
def liste(request: Request, benutzer: Angemeldet, db: Session = Depends(get_db)):
    # Provider sind global und fuer alle Mandanten sichtbar.
    stmt = select(Provider).order_by(Provider.name)
    return templates.TemplateResponse(
        request, "provider/liste.html", {"provider": list(db.scalars(stmt))}
    )


@router.get("/neu", response_class=HTMLResponse)
def neu(request: Request, admin: Administrator):
    return templates.TemplateResponse(request, "provider/formular.html", {"eintrag": None})


@router.get("/{provider_id}/bearbeiten", response_class=HTMLResponse)
def bearbeiten(
    provider_id: int,
    request: Request,
    admin: Administrator,
    db: Session = Depends(get_db),
):
    return templates.TemplateResponse(
        request, "provider/formular.html", {"eintrag": _hole(db, provider_id)}
    )


@router.post("/speichern")
def speichern(
    request: Request,
    admin: Administrator,
    db: Session = Depends(get_db),
    provider_id: str = Form(""),
    name: str = Form(...),
    kundennummer: str = Form(""),
    ansprechpartner: str = Form(""),
    email: str = Form(""),
    telefon: str = Form(""),
    webseite: str = Form(""),
    stoerungshotline: str = Form(""),
    notizen: str = Form(""),
):
    pid = forms.to_int(provider_id)
    eintrag = _hole(db, pid) if pid else Provider()

    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Bitte einen Namen angeben.")
    doppelt = db.scalar(
        select(Provider.id).where(
            func.lower(Provider.name) == func.lower(name), Provider.id != (pid or 0)
        )
    )
    if doppelt is not None:
        raise HTTPException(
            status_code=409, detail=f"Ein Provider mit dem Namen {name} existiert bereits."
        )

    eintrag.name = name
    eintrag.kundennummer = forms.to_str(kundennummer)
    eintrag.ansprechpartner = forms.to_str(ansprechpartner)
    eintrag.email = forms.to_str(email)
    eintrag.telefon = forms.to_str(telefon)
    eintrag.webseite = forms.to_str(webseite)
    eintrag.stoerungshotline = forms.to_str(stoerungshotline)
    eintrag.notizen = forms.to_str(notizen)

    db.add(eintrag)
    db.flush()
    protokolliere(db, request, admin, "gespeichert", "Provider", eintrag.id, eintrag.name)
    db.commit()
    return RedirectResponse("/provider", status_code=303)


@router.post("/{provider_id}/loeschen")
def loeschen(
    provider_id: int,
    request: Request,
    admin: Administrator,
    db: Session = Depends(get_db),
):
    eintrag = _hole(db, provider_id)
    protokolliere(db, request, admin, "geloescht", "Provider", eintrag.id, eintrag.name)
    db.delete(eintrag)
    db.commit()
    return RedirectResponse("/provider", status_code=303)
