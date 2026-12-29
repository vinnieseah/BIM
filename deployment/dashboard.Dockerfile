FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files (selective to keep image minimal)
COPY pipeline/ ./pipeline/
COPY dashboard/ ./dashboard/

# Environment configuration
ENV PORT=8080
EXPOSE 8080

# Command for Cloud Run
CMD exec gunicorn --bind :$PORT --workers 2 --worker-class uvicorn.workers.UvicornWorker --timeout 120 dashboard.app:app
