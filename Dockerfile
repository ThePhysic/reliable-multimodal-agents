FROM node:24-slim AS ui
WORKDIR /workspace
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
COPY deployment/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY p8/ ./p8/
COPY --from=ui /workspace/dist ./frontend/dist
USER 10001:10001
EXPOSE 8080
CMD ["python","-m","uvicorn","p8.service.api:api","--factory","--host","0.0.0.0","--port","8080"]
