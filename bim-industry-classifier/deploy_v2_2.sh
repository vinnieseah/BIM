#!/bin/bash
# Canonical Cloud Build & Cloud Run deploy script for BIM V2.2 Industry Classifier.
# Verifies clean V2.2 container build and deploys using the immutable @sha256 digest.
set -euo pipefail

PROJECT_ID="${GCP_PROJECT:-asiaone-generative-ai}"
REGION="${GCP_REGION:-asia-southeast1}"
IMAGE_REPO="${REGION}-docker.pkg.dev/${PROJECT_ID}/bim-repository/bim-industry-classifier"

echo "Building BIM V2.2 Industry Classifier image: ${IMAGE_REPO}:latest"
gcloud builds submit . \
  --project="${PROJECT_ID}" \
  --tag="${IMAGE_REPO}:latest"

DIGEST="$(gcloud artifacts docker images describe "${IMAGE_REPO}:latest" --project="${PROJECT_ID}" --format='value(image_summary.digest)')"
if [[ -z "${DIGEST}" ]]; then
  echo "ERROR: Could not resolve immutable image digest for ${IMAGE_REPO}:latest" >&2
  exit 1
fi
IMMUTABLE_IMAGE="${IMAGE_REPO}@${DIGEST}"
echo "Deploying Cloud Run Job bim-industry-classifier with immutable image: ${IMMUTABLE_IMAGE}"

gcloud run jobs deploy bim-industry-classifier \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --image="${IMMUTABLE_IMAGE}" \
  --memory=2Gi \
  --cpu=1 \
  --task-timeout=3600s \
  --max-retries=1 \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},BQ_DATASET=branded_content,BQ_DICTIONARY_TABLE=dictionary,BQ_INDUSTRY_OUTPUT_TABLE=industry_output,ONLY_UNCLASSIFIED=true,GEMINI_MODEL=gemini-2.5-flash,VERTEX_LOCATION=asia-southeast1,BIM_IMAGE_DIGEST=${DIGEST}"
