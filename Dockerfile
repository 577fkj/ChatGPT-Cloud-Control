FROM node:22-bookworm-slim AS admin-build

WORKDIR /build/admin
RUN npm install --global pnpm@10.28.0
COPY admin/package.json admin/.npmrc ./
RUN pnpm install --lockfile=false --verify-store-integrity=false
COPY admin/ ./
RUN pnpm exec vue-tsc --noEmit --skipLibCheck
RUN pnpm build

FROM python:3.14-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN groupadd --gid 10001 ab \
    && useradd --uid 10001 --gid ab --create-home ab \
    && mkdir /data \
    && chown ab:ab /data
COPY server/ ./server/
COPY rules/catalog.json ./rules/catalog.json
COPY rules/client-analysis.json ./rules/client-analysis.json
COPY rules/versions/ ./rules/versions/
COPY --from=admin-build /build/admin/dist/ ./admin/dist/

USER ab
VOLUME ["/data"]
EXPOSE 8080 443
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).close()"]
CMD ["python", "-m", "server", "--host", "0.0.0.0", "--port", "8080", "--tls-port", "443", "--data-dir", "/data"]
