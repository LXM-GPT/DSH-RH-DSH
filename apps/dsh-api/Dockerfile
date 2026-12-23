FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DSH_ASSET_DIR=/data/assets

WORKDIR /app

RUN groupadd --system --gid 10001 dsh \
    && useradd --system --uid 10001 --gid dsh --no-create-home --home-dir /app --shell /usr/sbin/nologin dsh

COPY pyproject.toml ./
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./

RUN pip install --upgrade pip \
    && pip install . \
    && mkdir -p /data/assets \
    && chown -R dsh:dsh /data/assets

COPY --chown=dsh:dsh docker-entrypoint.sh ./
RUN chmod 0555 docker-entrypoint.sh

USER dsh
EXPOSE 8001

ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
