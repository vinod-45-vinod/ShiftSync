FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
WORKDIR /opt/shiftsync/backend
COPY backend/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY backend/alembic.ini ./
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY --from=frontend /build/dist /opt/shiftsync/frontend/dist
USER 10001
EXPOSE 10000
CMD ["sh", "-c", "python -m app.bootstrap_host && exec python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port \"${PORT:-10000}\""]
