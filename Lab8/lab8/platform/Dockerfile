FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=docker/compose-bin:v5.8.1 /docker-compose /usr/local/bin/docker-compose
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home agent && install -d -o agent /keys
USER agent
EXPOSE 8000
