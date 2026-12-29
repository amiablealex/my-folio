FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 FLASK_APP=wsgi:app

WORKDIR /app
COPY requirements.txt .
RUN pip install --only-binary=:all: -r requirements.txt

COPY gunicorn.conf.py wsgi.py ./
COPY my_folio ./my_folio

# Overridden by compose.yaml to match the owner of the data folder.
USER 1000:1000
EXPOSE 8330

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8330')+'/healthz', timeout=4)"]

CMD ["gunicorn", "wsgi:app"]
