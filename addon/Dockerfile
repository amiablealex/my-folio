# Home Assistant builds this on its own device, from this folder alone, so the
# code comes from the release on GitHub with the same version number.
FROM python:3.13-slim

ARG BUILD_VERSION
ARG BUILD_ARCH
ARG SOURCE=https://github.com/amiablealex/my-folio/archive/refs/tags/v${BUILD_VERSION}.tar.gz

LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 FLASK_APP=wsgi:app \
    FOLIO_HOME_ASSISTANT=1 PORT=8330

WORKDIR /app
RUN python -c "import sys, urllib.request as u; u.urlretrieve(sys.argv[1], '/tmp/code.tar.gz')" "$SOURCE" \
    && tar -xzf /tmp/code.tar.gz --strip-components=1 --no-same-owner --wildcards --no-wildcards-match-slash \
        '*/requirements.txt' '*/gunicorn.conf.py' '*/wsgi.py' '*/my_folio' \
    && rm /tmp/code.tar.gz \
    && pip install --only-binary=:all: -r requirements.txt

COPY run.sh /run.sh
CMD ["sh", "/run.sh"]
