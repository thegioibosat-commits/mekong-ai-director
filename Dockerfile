# DUY NGUYỄN – VIDEO & AUDIO STUDIO
# Triển khai lên service Mekong AI Director hiện có trên Railway (không mua thêm).
# App chỉ dùng Python stdlib + FFmpeg; Demucs/torch CPU chỉ nạp vào RAM khi
# người dùng bấm tách giọng (tiến trình con riêng, thoát ngay sau xử lý).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    DATA_DIR=/data \
    HOME=/app \
    STUDIO_FFMPEG_THREADS=2 \
    STUDIO_DEMUCS_THREADS=2 \
    STUDIO_DEMUCS_MODEL=htdemucs \
    STUDIO_DEMUCS_SEGMENT=7 \
    STUDIO_DEMUCS_OVERLAP=0.1 \
    STUDIO_MAX_UPLOAD_MB=500 \
    STUDIO_MAX_QUEUE=20 \
    STUDIO_RETENTION_DAYS=14 \
    STUDIO_MAX_DATA_MB=4096 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    CUDA_VISIBLE_DEVICES=""

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-demucs.txt ./
# Cài torch CPU + demucs vào venv riêng để app nhận diện .venv-demucs/bin/demucs
RUN python3 -m venv /app/.venv-demucs \
 && /app/.venv-demucs/bin/pip install --no-cache-dir --upgrade pip \
 && /app/.venv-demucs/bin/pip install --no-cache-dir -r requirements-demucs.txt \
 && /app/.venv-demucs/bin/python -c "from demucs.pretrained import get_model; get_model('htdemucs'); print('htdemucs cached')" \
 && rm -rf /root/.cache/pip

COPY app.py studio_core.py run.sh ./
COPY static ./static
RUN mkdir -p /data/uploads /data/outputs /data/tmp && chmod +x run.sh

# Railway cấp PORT; app tự nghe 0.0.0.0:$PORT (xem app.py main()).
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
  CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8765')+'/api/health', timeout=5)" || exit 1

CMD ["python3", "app.py"]
