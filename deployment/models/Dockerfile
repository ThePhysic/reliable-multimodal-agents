FROM pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 HF_HOME=/tmp/hf
RUN pip install --no-cache-dir transformers==4.51.3 fastapi==0.165.0 starlette==1.10.0 uvicorn==0.34.2 httpx==0.28.1 pydantic==2.12.5
COPY p8/model/ /srv/p8/model/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "p8.model.server:app", "--host", "0.0.0.0", "--port", "8000"]
