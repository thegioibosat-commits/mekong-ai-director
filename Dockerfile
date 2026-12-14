FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 HOST=0.0.0.0 DATA_DIR=/data HOME=/data
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY app.py publisher.py ./
COPY static ./static
RUN mkdir -p /data/uploads /data/thumbs
EXPOSE 8766
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 CMD python3 -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8766')+'/api/health',timeout=5)" || exit 1
CMD ["python3","app.py"]
