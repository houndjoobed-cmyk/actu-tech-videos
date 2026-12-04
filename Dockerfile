FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    HOME=/home/user

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg bzip2 curl ca-certificates libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user
WORKDIR /app

COPY requirements-cloud.txt /app/requirements-cloud.txt
RUN pip install --no-cache-dir -r /app/requirements-cloud.txt

# Pre-bake Piper French fallback TTS model and Montserrat variable font
RUN mkdir -p /app/tts /app/fonts /app/output /app/data \
    && curl -sSL -o /tmp/piper-fr.tar.bz2 "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-fr_FR-siwis-medium.tar.bz2" \
    && tar xjf /tmp/piper-fr.tar.bz2 -C /app/tts \
    && rm -f /tmp/piper-fr.tar.bz2 \
    && curl -sSL -o "/app/fonts/Montserrat[wght].ttf" "https://github.com/google/fonts/raw/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf"

COPY automation /app/automation
COPY config /app/config
COPY data /app/data
COPY scripts /app/scripts

RUN chown -R user:user /app
USER user

EXPOSE 7860
CMD ["python", "-m", "automation.server"]
