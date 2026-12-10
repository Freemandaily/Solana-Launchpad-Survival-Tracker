FROM python:3.11-slim

WORKDIR /app/src

# Install system deps for psycopg2-binary (PostgreSQL driver)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (copy requirements first for layer caching)
COPY src/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src/ . .

# Expose API port
EXPOSE 8000

# Run the API server
#   python -m app.server   -> FastAPI + uvicorn
#   python -m app.main pipeline -> run the ingest pipeline
CMD ["python", "-m", "app.server"]
