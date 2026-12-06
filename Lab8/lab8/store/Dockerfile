FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

FROM base AS test
RUN pip install --no-cache-dir "pytest>=9,<10" "httpx2>=2.17,<3" && python -m pytest -q tests && touch /tests-passed

FROM base AS release
COPY --from=test /tests-passed /tests-passed
RUN useradd --create-home fleet && mkdir /data && chown fleet /data
USER fleet
EXPOSE 8000
CMD ["uvicorn", "services.orders:app", "--host", "0.0.0.0", "--port", "8000"]
