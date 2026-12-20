FROM python:3.12-slim
ENV PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    PRAMAAN_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY pramaan ./pramaan
COPY config ./config
COPY web ./web
COPY samples ./samples
COPY tests ./tests
RUN useradd -m pramaan && mkdir -p /data && chown pramaan /data
USER pramaan
VOLUME ["/data"]
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "pramaan.api:app", "--host", "0.0.0.0", "--port", "8000"]
