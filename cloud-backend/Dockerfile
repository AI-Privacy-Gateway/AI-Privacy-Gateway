FROM python:3.12-slim
WORKDIR /app

# Build from the repository root: docker build -f cloud-backend/Dockerfile .
# The service requirements install packages/dlp_core editable from ../packages, so copy the
# shared package before running pip and copy the service itself afterwards.
COPY packages/ /packages/
COPY cloud-backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY cloud-backend/ /app/
EXPOSE 8000
# SQLite (default) needs no setup. With PostgreSQL, run `alembic upgrade head` once per release before starting.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
