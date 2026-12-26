# syntax=mirror.gcr.io/docker/dockerfile:1.29@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
FROM mirror.gcr.io/library/python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS requirements
COPY pyproject.toml /
RUN python3 -c "import tomllib; print('\n'.join(tomllib.load(open('/pyproject.toml', 'rb'))['project']['dependencies']))" \
  > /requirements.txt

FROM mirror.gcr.io/library/python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS build
WORKDIR /build
COPY scripts/fetch_ocr_assets.py ./scripts/
RUN python3 scripts/fetch_ocr_assets.py
COPY constraints.txt ./
COPY --from=requirements /requirements.txt ./
RUN pip install --no-cache-dir pip==26.3.1 wheel==0.48.0 \
 && pip wheel --no-cache-dir --wheel-dir /wheels -c constraints.txt -r requirements.txt
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN find src/mtg_gateway/scan/static -maxdepth 1 \( -name '*.js' -o -name '*.css' \) -exec gzip -9 -k -n {} + \
 && pip wheel --no-cache-dir --no-deps --wheel-dir /wheels -c constraints.txt .

FROM mirror.gcr.io/library/python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
LABEL org.opencontainers.image.source="https://github.com/TheUncleBen/MTG-Assistant-Gateway" \
      org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MTG_DATA_DIR=/data MTG_BACKUP_DIR=/backups
RUN apt-get update && apt-get install -y --no-install-recommends util-linux ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd -g 1000 mtg && useradd -u 1000 -g 1000 -M -d /data -s /usr/sbin/nologin mtg \
 && mkdir -p /data /backups && chown mtg:mtg /data /backups
RUN --mount=type=bind,from=build,source=/wheels,target=/wheels pip install --no-cache-dir --no-index /wheels/*.whl
COPY plugin /usr/share/mtg-gateway/plugin
COPY docker/app-dist /usr/share/mtg-gateway/app
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/entrypoint.sh
EXPOSE 8080
VOLUME ["/data", "/backups"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status==200 else 1)"
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["mtg-gateway", "serve"]
