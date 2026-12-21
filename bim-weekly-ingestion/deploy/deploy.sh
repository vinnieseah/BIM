#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="asiaone-generative-ai"
REGION="asia-southeast1"
JOB_NAME="bim-weekly-ingestion"
IMAGE_REPO="asia-southeast1-docker.pkg.dev/${PROJECT_ID}/bim-repository/${JOB_NAME}"
IMAGE_NAME="${IMAGE_REPO}:latest"
SA_NAME="bim-ingestion-sa"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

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

# 5. Build and submit container image via Cloud Build and resolve immutable digest
echo "Building and pushing container image..."
gcloud builds submit --tag="${IMAGE_NAME}" --project="${PROJECT_ID}" .
DIGEST="$(gcloud artifacts docker images describe "${IMAGE_NAME}" --project="${PROJECT_ID}" --format='value(image_summary.digest)')"
if [[ -z "${DIGEST}" ]]; then
  echo "ERROR: Failed to resolve immutable image digest for ${IMAGE_NAME}" >&2
  exit 1
fi
IMMUTABLE_IMAGE="${IMAGE_REPO}@${DIGEST}"

# 6. Deploy Cloud Run Job retaining the direct APIFY_API_TOKEN runtime env var configuration
APIFY_ENV_VALUE="$(gcloud run jobs describe "${JOB_NAME}" --region="${REGION}" --project="${PROJECT_ID}" --format='value(spec.template.spec.template.spec.containers[0].env[?name=="APIFY_API_TOKEN"].value)' 2>/dev/null || true)"
if [[ -z "${APIFY_ENV_VALUE}" ]]; then
  APIFY_ENV_VALUE="${APIFY_API_TOKEN:-}"
fi
if [[ -z "${APIFY_ENV_VALUE}" ]]; then
  echo "ERROR: APIFY_API_TOKEN must be present on Cloud Run Job ${JOB_NAME} or in local environment (without printing)." >&2
  exit 1
fi

echo "Deploying Cloud Run Job ${JOB_NAME} with immutable image ${IMMUTABLE_IMAGE}..."
gcloud run jobs deploy "${JOB_NAME}" \
  --image="${IMMUTABLE_IMAGE}" \
  --region="${REGION}" \
  --service-account="${SA_EMAIL}" \
  --update-env-vars="GCP_PROJECT=${PROJECT_ID},BQ_DATASET=branded_content,TIMEZONE=Asia/Singapore,BIM_IMAGE_DIGEST=${DIGEST}" \
  --args="--mode,weekly" \
  --tasks=1 \
  --max-retries=1 \
  --task-timeout=3600s \
  --project="${PROJECT_ID}"

echo "=================================================="
echo "DEPLOYMENT COMPLETED SUCCESSFULLY!"
echo "Cloud Run Job: ${JOB_NAME}"
echo "=================================================="
