# Step 1: build the React interface.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Step 2: the Django server, which also serves the interface.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/server
COPY server/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server/ ./
COPY --from=web /web/dist /app/web/dist
# These values are used only while building. The real ones come from the host.
RUN python -m whitenoise.compress -q /app/web/dist \
    && SECRET_KEY=build DATABASE_URL=postgres://build ADMIN_ENABLED=true python manage.py collectstatic --noinput
RUN useradd --system --no-create-home app
USER app
EXPOSE 10000
# One process, so the rate limits held in memory apply to everyone. Threads handle parallel visitors.
CMD ["sh", "-c", "python manage.py prepare_live && exec gunicorn config.wsgi --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 8 --worker-tmp-dir /dev/shm --access-logfile -"]
