# DUY NGUYỄN – VIDEO & AUDIO STUDIO (bản deploy nhẹ v2)
# Image chỉ gồm Python stdlib + FFmpeg để build/đưa lên Railway thật nhanh.
# Demucs/torch KHÔNG cài lúc build: lần đầu người dùng bấm tách giọng, app tự
# cài vào volume bền DATA_DIR/.venv-demucs (tiến trình con, có tiến độ/hủy),
# các lần sau dùng lại. Hậu kỳ FFmpeg hoạt động ngay, không chờ Demucs.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    DATA_DIR=/data \
    HOME=/data \
    TORCH_HOME=/data/.cache/torch \
    STUDIO_FFMPEG_THREADS=2 \
    STUDIO_DEMUCS_THREADS=2 \
    STUDIO_DEMUCS_MODEL=htdemucs \
    STUDIO_DEMUCS_SEGMENT=7 \
    STUDIO_DEMUCS_OVERLAP=0.1 \
    STUDIO_DEMUCS_INSTALL_TIMEOUT=1800 \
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
COPY app.py studio_core.py downloader.py publisher.py run.sh requirements-demucs.txt requirements-downloader.txt ./
# yt-dlp nhẹ (~vài MB) cho module tải video công khai; cập nhật định kỳ vì
# nền tảng thay đổi thường xuyên. Demucs vẫn cài lười, không vào image.
RUN pip install --no-cache-dir -r requirements-downloader.txt
COPY static ./static
RUN mkdir -p /data/uploads /data/outputs /data/tmp && chmod +x run.sh

# Railway cấp PORT; app tự nghe 0.0.0.0:$PORT (xem app.py main()).
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD python3 -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8765')+'/api/health', timeout=5)" || exit 1

CMD ["python3", "app.py"]
