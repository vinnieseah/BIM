#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="asiaone-generative-ai"
REGION="asia-southeast1"
JOB_NAME="bim-weekly-ingestion"
IMAGE_NAME="asia-southeast1-docker.pkg.dev/${PROJECT_ID}/bim-repository/${JOB_NAME}:latest"
SA_NAME="bim-ingestion-sa"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
SECRET_NAME="APIFY_TOKEN"

echo "=================================================="
echo "DEPLOYING BIM WEEKLY INGESTION PIPELINE TO CLOUD RUN"
echo "Project: ${PROJECT_ID}"
echo "Region:  ${REGION}"
echo "Job:     ${JOB_NAME}"
echo "=================================================="

# 1. Enable required GCP APIs
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  bigquery.googleapis.com \
  cloudscheduler.googleapis.com \
  --project="${PROJECT_ID}"

# 2. Create Artifact Registry repository if it does not exist
if ! gcloud artifacts repositories describe bim-repository --location="${REGION}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Creating Artifact Registry repository 'bim-repository'..."
  gcloud artifacts repositories create bim-repository \
    --repository-format=docker \
    --location="${REGION}" \
    --description="Docker repository for BIM pipeline" \
    --project="${PROJECT_ID}"
fi

# 3. Create Service Account if it does not exist
if ! gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Creating Service Account ${SA_EMAIL}..."
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="BIM Ingestion Pipeline Service Account" \
    --project="${PROJECT_ID}"
fi

# 4. Grant least-privilege IAM roles to Service Account
echo "Granting IAM roles to Service Account..."
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/bigquery.jobUser" \
  --condition=None

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/bigquery.dataEditor" \
  --condition=None

# Grant Secret Manager Secret Accessor on APIFY_API_TOKEN secret
if gcloud secrets describe "${SECRET_NAME}" --project="${PROJECT_ID}" &>/dev/null; then
  gcloud secrets add-iam-policy-binding "${SECRET_NAME}" \
    --member="serviceAccount:${SA_EMAIL}" \
    --role="roles/secretmanager.secretAccessor" \
    --project="${PROJECT_ID}"
fi

# 5. Build and submit container image via Cloud Build
echo "Building and pushing container image..."
gcloud builds submit --tag="${IMAGE_NAME}" --project="${PROJECT_ID}" .

# 6. Deploy Cloud Run Job with Secret Manager integration
echo "Deploying Cloud Run Job ${JOB_NAME}..."
gcloud run jobs deploy "${JOB_NAME}" \
  --image="${IMAGE_NAME}" \
  --region="${REGION}" \
  --service-account="${SA_EMAIL}" \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},BQ_DATASET=branded_content,TIMEZONE=Asia/Singapore" \
  --set-secrets="APIFY_API_TOKEN=${SECRET_NAME}:latest" \
  --args="--mode,weekly" \
  --tasks=1 \
  --max-retries=1 \
  --task-timeout=3600s \
  --project="${PROJECT_ID}"

echo "=================================================="
echo "DEPLOYMENT COMPLETED SUCCESSFULLY!"
echo "Cloud Run Job: ${JOB_NAME}"
echo "=================================================="
