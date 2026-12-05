FROM python:3.12-slim
WORKDIR /app

# Build from the repository root: docker build -f local-backend/Dockerfile .
# The service requirements install packages/dlp_core editable from ../packages, so copy the
# shared package before running pip and copy the service itself afterwards.
COPY packages/ /packages/
COPY local-backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY local-backend/ /app/
EXPOSE 8765
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765"]
