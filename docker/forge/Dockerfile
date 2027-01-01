# syntax=mirror.gcr.io/docker/dockerfile:1.29@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
ARG FORGE_VERSION=2.0.16
ARG FORGE_ASSET=forge-installer-2.0.16.tar.bz2
ARG FORGE_SHA256=feb1338c2f4a8c62e9289b6270caa7fcc38f2441d5ec4d7cff237c2c1a3b15d0
ARG FORGE_LOCAL=mag2

FROM mirror.gcr.io/library/eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b AS source
ARG FORGE_URL
ARG FORGE_ASSET
ARG FORGE_SHA256
RUN apt-get update && apt-get install -y --no-install-recommends bzip2 ca-certificates curl python3 \
 && rm -rf /var/lib/apt/lists/*
RUN test -n "$FORGE_URL" \
 && curl -fsSL --retry 3 -o "/tmp/$FORGE_ASSET" "$FORGE_URL" \
 && echo "$FORGE_SHA256  /tmp/$FORGE_ASSET" | sha256sum -c - \
 && mkdir -p /opt/forge && tar -xjf "/tmp/$FORGE_ASSET" -C /opt/forge && rm "/tmp/$FORGE_ASSET" \
 && ls /opt/forge/forge-gui-desktop-*jar-with-dependencies.jar
COPY docker/forge/build_names.py docker/forge/filter_precons.py docker/forge/forge_service.py \
     docker/forge/scryfall-names.json docker/forge/precons.json /tmp/fb/
RUN cd /tmp/fb && python3 build_names.py /opt/forge /opt/forge-index/names.txt scryfall-names.json \
 && python3 filter_precons.py precons.json /opt/forge-index/precons.json

FROM mirror.gcr.io/library/eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b
ARG FORGE_VERSION
ARG FORGE_LOCAL
ARG FORGE_URL
LABEL org.opencontainers.image.source="https://github.com/TheUncleBen/MTG-Assistant-Gateway" \
      org.opencontainers.image.title="mtg-assistant-forge" \
      org.opencontainers.image.description="Forge ${FORGE_VERSION} (unmodified, ${FORGE_URL}; source https://github.com/Card-Forge/forge) with the gateway's simulation job service" \
      org.opencontainers.image.version="${FORGE_VERSION}-${FORGE_LOCAL}" \
      org.opencontainers.image.licenses="GPL-3.0-only AND LicenseRef-PolyForm-Noncommercial-1.0.0"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/data \
    FORGE_HOME=/opt/forge FORGE_VERSION=${FORGE_VERSION} FORGE_PORT=8000
RUN apt-get update && apt-get install -y --no-install-recommends python3 util-linux \
 && rm -rf /var/lib/apt/lists/* \
 && (userdel -r ubuntu 2>/dev/null || true) \
 && groupadd -g 1000 forge && useradd -u 1000 -g 1000 -M -d /data -s /usr/sbin/nologin forge \
 && mkdir -p /data && chown forge:forge /data
COPY --from=source /opt/forge /opt/forge
COPY --from=source /opt/forge-index /opt/forge-index
COPY docker/forge/forge_service.py docker/forge/coverage.py /app/
COPY docker/forge/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY docker/forge/NOTICE.md /opt/forge/NOTICE-mtg-assistant.md
WORKDIR /opt/forge
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=5 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=8).status==200 else 1)"
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python3", "/app/forge_service.py"]
