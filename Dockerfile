FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY backend/blfand.py /app/blfand.py
EXPOSE 8765
ENTRYPOINT ["python", "/app/blfand.py"]
CMD ["--bind", "0.0.0.0", "--sysfs", "/host-sys", "--state-dir", "/data", "--token-file", "/data/api.token"]
