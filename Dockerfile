FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# System deps: ffmpeg for audio, libopus for discord voice, build tools for PyNaCl if wheel is unavailable
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ffmpeg \
        libopus0 \
        gcc g++ make \
        libffi-dev \
        libsodium-dev && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

# Copy source (exclude via .dockerignore)
COPY . .

CMD ["python", "-u", "main.py"]

