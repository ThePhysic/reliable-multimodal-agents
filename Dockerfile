FROM node:24-slim@sha256:55fb5f5a527ea2c5c4a95f963e48ef90aa38c7b346054fdc8ee9957a2b55d205 AS ui
WORKDIR /workspace
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
COPY deployment/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY p8/ ./p8/
COPY --from=ui /workspace/dist ./frontend/dist
USER 10001:10001
EXPOSE 8080
CMD ["python","-m","uvicorn","p8.service.api:api","--factory","--host","0.0.0.0","--port","8080"]
