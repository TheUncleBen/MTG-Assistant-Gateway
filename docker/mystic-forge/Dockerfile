# syntax=mirror.gcr.io/docker/dockerfile:1.29@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

ARG MF_REPO=https://github.com/Kautiontape/mystic-forge.git
ARG MF_COMMIT=6567e05f8ee50ba650ac4d994402e5a71c2994ca
ARG MF_VERSION=1.4.1
ARG MF_LOCAL=mag1

FROM mirror.gcr.io/library/python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS source
ARG MF_REPO
ARG MF_COMMIT
ARG MF_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY docker/mystic-forge/patches/ /patches/
RUN git init -q . \
 && git remote add origin "$MF_REPO" \
 && git fetch -q --depth 1 origin "$MF_COMMIT" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "$MF_COMMIT" \
 && test "$(tr -d '[:space:]' < VERSION)" = "$MF_VERSION" \
 && for p in /patches/*.patch; do git apply --verbose "$p"; done \
 && rm -rf .git

FROM mirror.gcr.io/library/python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
ARG MF_REPO
ARG MF_COMMIT
ARG MF_VERSION
ARG MF_LOCAL
LABEL org.opencontainers.image.source="https://github.com/TheUncleBen/MTG-Assistant-Gateway" \
      org.opencontainers.image.title="mtg-assistant-mysticforge" \
      org.opencontainers.image.description="Mystic Forge ${MF_VERSION} (${MF_REPO}@${MF_COMMIT}) with local patches ${MF_LOCAL}" \
      org.opencontainers.image.version="${MF_VERSION}-${MF_LOCAL}" \
      org.opencontainers.image.licenses="MIT"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MYSTIC_FORGE_NO_INGEST=1 MYSTIC_FORGE_NTFY_OFF=1 \
    MYSTIC_FORGE_DB=/data/mystic_forge.db MYSTIC_FORGE_CR=/data/cr_cache.txt \
    MYSTIC_FORGE_PORT=8000
RUN apt-get update && apt-get install -y --no-install-recommends util-linux ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd -g 1000 mf && useradd -u 1000 -g 1000 -M -d /data -s /usr/sbin/nologin mf \
 && mkdir -p /data && chown mf:mf /data
WORKDIR /app
COPY docker/mystic-forge/constraints.txt /tmp/constraints.txt
COPY --from=source /src/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c /tmp/constraints.txt && rm /tmp/constraints.txt
COPY --from=source /src/VERSION /src/server.py /src/LICENSE ./
COPY --from=source /src/mystic_forge ./mystic_forge
COPY docker/mystic-forge/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=8).status==200 else 1)"
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python", "server.py"]
