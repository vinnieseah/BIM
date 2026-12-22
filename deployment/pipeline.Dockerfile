FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application files
COPY . .

# Default entrypoint runs the unified BIM pipeline CLI
ENTRYPOINT ["python", "-m", "pipeline.main"]
CMD ["--mode", "all"]
