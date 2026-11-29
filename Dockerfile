FROM node:20-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg zip unzip fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY package.json server.js index.html README.md ./
ENV PORT=8080
EXPOSE 8080
CMD ["node","server.js"]
