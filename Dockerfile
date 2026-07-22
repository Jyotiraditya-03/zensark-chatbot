# ============================================================
# Stage 1 — Build the React/Vite frontend
# ============================================================
FROM node:20-slim AS frontend-build

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
# Using `npm install` rather than `npm ci`: the committed package-lock.json
# is missing some optional esbuild platform entries, which makes `ci` fail.
# Regenerate the lock file locally with `npm install` and commit it to
# switch back to `npm ci` for reproducible builds.
RUN npm install

COPY frontend/ ./

# Same-origin deployment: leave API base URL empty so the app
# calls relative paths like /chat, /status, etc.
ENV VITE_API_BASE_URL=""

RUN npm run build

# ============================================================
# Stage 2 — Python backend, serving the built frontend too
# ============================================================
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc g++ curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# sentence-transformers pulls in PyTorch; installing the CPU-only build
# first (instead of the ~2GB default GPU build) keeps the image small
# and the build fast enough to not time out on free-tier hardware.
RUN pip install --no-cache-dir torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./backend/
COPY --from=frontend-build /frontend/dist ./frontend_dist

RUN mkdir -p /app/data/documents

# Hugging Face Spaces build/run as a non-root user (UID 1000).
# Give that user ownership so writes (HF model cache, uploads) succeed.
RUN useradd -m -u 1000 appuser \
    && mkdir -p /home/appuser/.cache \
    && chown -R appuser:appuser /app /home/appuser

ENV HF_HOME=/home/appuser/.cache/huggingface \
    TRANSFORMERS_CACHE=/home/appuser/.cache/huggingface

USER appuser

# Hugging Face Spaces expects the app on port 7860 by default; Render (and
# similar platforms) inject their own PORT env var at runtime instead.
EXPOSE 7860

CMD uvicorn backend.api:app --host 0.0.0.0 --port ${PORT:-7860}
