# Memento as one container for laptops, home servers and the Raspberry Pi (amd64 and arm64).

# The websites are the same for every processor, so they are built only once.
FROM --platform=$BUILDPLATFORM node:24-trixie-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
COPY packages/ui/package.json packages/ui/
COPY apps/portal/package.json apps/portal/
COPY apps/desktop/package.json apps/desktop/
# Install scripts would only download Electron, which the container does not need.
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY scripts scripts
COPY packages packages
COPY apps apps
RUN npm run build:web && node scripts/notices.mjs > /notices.txt

# Only its two programs are used, for the fixed public address. docs/networking.md explains how to update it.
FROM docker.io/tailscale/tailscale:v1.104.7@sha256:72c1e19e0aedca96b8533bbb0b4368564410ff20b17e53b804eb6c1f04a31be4 AS tailscale

FROM python:3.13-slim-trixie
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.lock ./
# Memento only looks up places with 15,000 or more people; the larger lists would add 160 MB.
RUN pip install --no-cache-dir --no-compile --only-binary :all: --require-hashes -r requirements.lock \
    && rm -f /usr/local/lib/python3.13/site-packages/geonamescache/data/cities500.json \
             /usr/local/lib/python3.13/site-packages/geonamescache/data/cities1000.json \
             /usr/local/lib/python3.13/site-packages/geonamescache/data/cities5000.json
COPY --from=tailscale /usr/local/bin/tailscale /usr/local/bin/tailscaled /opt/tailscale/
COPY backend/memento memento
COPY --from=web /src/apps/desktop/dist/renderer web
COPY --from=web /src/apps/portal/dist portal
COPY THIRD-PARTY-NOTICES.md scripts/notices.py ./
COPY --from=web /notices.txt ./
RUN python notices.py | cat THIRD-PARTY-NOTICES.md notices.txt - > NOTICES.txt \
    && rm notices.txt notices.py \
    && python -m compileall -q memento \
    && useradd --uid 1000 --no-create-home memento \
    && install -d -o memento -m 700 /data \
    && install -d -o memento /photos /backups
USER memento
ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    MEMENTO_DATA=/data \
    MEMENTO_WEB=/app/web \
    MEMENTO_PORTAL=/app/portal \
    MEMENTO_NOTICES=/app/NOTICES.txt \
    MEMENTO_TAILSCALE=/opt/tailscale \
    MEMENTO_FOLDERS=/photos:/backups
VOLUME /data
# 8480: your own pages. 8420: the pages of your guests, open only while you share.
EXPOSE 8480 8420
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8480), 4).close()"]
CMD ["python", "-m", "memento.server"]
