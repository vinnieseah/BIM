#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT:-asiaone-generative-ai}"
REGION="${GCP_REGION:-asia-southeast1}"
SA_EMAIL="634775329543-compute@developer.gserviceaccount.com"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

gcloud workflows deploy bim-weekly-orchestration \
  --project="${PROJECT_ID}" \
  --location="${REGION}" \
  --source="${SCRIPT_DIR}/workflow/bim_weekly_orchestration.yaml" \
  --service-account="${SA_EMAIL}"
