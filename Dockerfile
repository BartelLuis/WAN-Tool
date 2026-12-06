# syntax=docker/dockerfile:1
FROM python:3.15-slim-bookworm AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN apt-get update \
    && apt-get install --no-install-recommends -y build-essential=12.9 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# pip wird nur zum Bauen gebraucht und deshalb nicht ins Laufzeit-Image uebernommen.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/python -m pip uninstall -y pip


FROM python:3.15-slim-bookworm AS laufzeit

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Debian-Sicherheitsupdates einspielen, die das Basis-Image noch nicht enthaelt,
# das pip des Basis-Images entfernen (zur Laufzeit unnoetig, bringt eigene
# Bibliotheken wie urllib3 und msgpack mit) und ein unprivilegiertes Konto mit
# fester UID fuer nachvollziehbare Dateirechte anlegen.
# hadolint ignore=DL3005
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && rm -f /usr/local/bin/pip* \
    && groupadd --gid 10001 wantool \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin wantool

COPY --from=build /opt/venv /opt/venv

WORKDIR /app
COPY --chown=root:root --chmod=444 requirements.txt ./
COPY --chown=root:root app ./app

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status==200 else 1)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
