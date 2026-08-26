#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="asiaone-generative-ai"
REGION="asia-southeast1"
JOB_NAME="bim-serving-sync"
IMAGE_NAME="asia-southeast1-docker.pkg.dev/${PROJECT_ID}/bim-repository/${JOB_NAME}:latest"
SA_NAME="bim-backend-sa"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "=================================================="
echo "DEPLOYING BIM SERVING SYNC TO CLOUD RUN"
echo "Project: ${PROJECT_ID}"
echo "Region:  ${REGION}"
echo "Job:     ${JOB_NAME}"
echo "=================================================="

# 1. Build and submit container image
gcloud builds submit --tag="${IMAGE_NAME}" --project="${PROJECT_ID}" .

# 2. Deploy Cloud Run Job
gcloud run jobs deploy "${JOB_NAME}" \
  --image="${IMAGE_NAME}" \
  --region="${REGION}" \
  --service-account="${SA_EMAIL}" \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},BQ_DATASET=branded_content,SERVING_VIEW=v_dashboard_content" \
  --tasks=1 \
  --cpu=1 \
  --memory=512Mi \
  --max-retries=1 \
  --task-timeout=600s \
  --project="${PROJECT_ID}"

echo "=================================================="
echo "DEPLOYMENT COMPLETED SUCCESSFULLY!"
echo "Cloud Run Job: ${JOB_NAME}"
echo "=================================================="
