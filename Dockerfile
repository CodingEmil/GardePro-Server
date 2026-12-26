FROM node:24-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
# nmcli controls the host's NetworkManager over D-Bus
RUN apt-get update && apt-get install -y --no-install-recommends network-manager && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY gardepro/ ./gardepro/
COPY --from=frontend /dist ./dist
ENV DATA_DIR=/data ARCHIVE_DIR=/data/archive PYTHONUNBUFFERED=1
EXPOSE 5000
HEALTHCHECK --interval=1m --start-period=1m CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://localhost:5000/api/status', timeout=5)"]
CMD ["python", "-m", "gardepro"]
