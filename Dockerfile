FROM node:20-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg zip python3 fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY package.json server.js restore.py index.html README.md ./
ENV PORT=8080
EXPOSE 8080
CMD ["node","server.js"]
