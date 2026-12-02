# PowerTree web: the Python engine/API serving the built React UI, in one image.
#   docker build -t powertree .
#   docker run -p 8080:8080 -v powertree-data:/data -e ANTHROPIC_API_KEY=... powertree
# Then open http://localhost:8080. Set POWERTREE_LOOKUP=0 to turn the paid online part lookup off.

# -- 1. build the UI with Vite+ (pnpm and versions pinned by web/package.json + pnpm-lock.yaml)
FROM node:26-slim AS web
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN npx --yes pnpm@12.25.1 install --frozen-lockfile
COPY web/ ./
RUN npx --yes pnpm@12.25.1 exec vp build

# -- 2. the API server (no Qt/matplotlib: those are only for the desktop app)
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/
RUN uv pip install --system --no-cache --no-deps . \
 && uv pip install --system --no-cache "fastapi>=0.120" "uvicorn[standard]>=0.30" "python-multipart>=0.0.9" "anthropic>=1.7"
COPY --from=web /src/web/dist /app/web/dist
ENV POWERTREE_WEB_DIST=/app/web/dist \
    POWERTREE_LIBRARY_DIR=/data/library \
    PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8080
RUN useradd --create-home powertree && mkdir -p /data && chown powertree /data
USER powertree
CMD ["uvicorn", "powertree.server.app:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
