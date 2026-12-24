FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# WeasyPrint richiede le librerie di rendering. LibreOffice converte in PDF i
# verbali e le convocazioni compilati in Word (circa 390 MB in più); Open Sans
# sostituisce Tahoma, il carattere dei modelli, che non è libero.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
        libffi-dev shared-mime-info \
        libreoffice-writer-nogui fonts-open-sans \
    && rm -rf /var/lib/apt/lists/*

COPY docker/fontconfig-tahoma.conf /etc/fonts/conf.d/60-tahoma.conf

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Extra opzionale per il provider email scelto: "gmail", "microsoft" o vuoto
# (solo smtp/console/locmem, default). Mai obbligatorio: un deploy SMTP non
# deve installare google-auth/msal (vedi CLAUDE.md § Email).
ARG EMAIL_EXTRA=""
# Extra opzionale "drive" per la replica su Google Drive (D-59, F9): vuoto
# di default, chi non configura DRIVE_SHARED_DRIVE_ID/DRIVE_FOLDER_ID non
# deve installare google-auth. Indipendente da EMAIL_EXTRA: un deploy smtp
# con la replica attiva imposta solo DRIVE_EXTRA=drive.
ARG DRIVE_EXTRA=""
# Extra opzionale "calendar" per la copia su Google Calendar (D-72).
ARG CALENDAR_EXTRA=""

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project \
    ${EMAIL_EXTRA:+--extra "$EMAIL_EXTRA"} ${DRIVE_EXTRA:+--extra "$DRIVE_EXTRA"} \
    ${CALENDAR_EXTRA:+--extra "$CALENDAR_EXTRA"}

COPY . .
RUN uv sync --frozen --no-dev \
    ${EMAIL_EXTRA:+--extra "$EMAIL_EXTRA"} ${DRIVE_EXTRA:+--extra "$DRIVE_EXTRA"} \
    ${CALENDAR_EXTRA:+--extra "$CALENDAR_EXTRA"}

RUN chmod +x docker/entrypoint.sh
ENTRYPOINT ["docker/entrypoint.sh"]
