#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="asiaone-generative-ai"
REGION="asia-southeast1"
JOB_NAME="bim-weekly-ingestion"
SCHEDULE_NAME="bim-weekly-schedule"
# Default schedule: Every Monday at 00:00 AM Singapore Time (SGT)
CRON_SCHEDULE="${1:-0 0 * * 1}"
TIMEZONE="Asia/Singapore"
SA_NAME="bim-scheduler-sa"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "=================================================="
echo "CONFIGURING CLOUD SCHEDULER FOR BIM INGESTION"
echo "Project:  ${PROJECT_ID}"
echo "Region:   ${REGION}"
echo "Schedule: ${CRON_SCHEDULE} (${TIMEZONE})"
echo "Job:      ${JOB_NAME}"
echo "=================================================="

# 1. Create Scheduler Service Account if needed
if ! gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Creating Scheduler Service Account ${SA_EMAIL}..."
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="BIM Cloud Scheduler Service Account" \
    --project="${PROJECT_ID}"
fi

# 2. Grant Cloud Run Invoker role to Scheduler Service Account
gcloud run jobs add-iam-policy-binding "${JOB_NAME}" \
  --region="${REGION}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/run.invoker" \
  --project="${PROJECT_ID}"

# 3. Create or update Cloud Scheduler HTTP Job
if gcloud scheduler jobs describe "${SCHEDULE_NAME}" --location="${REGION}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Updating existing Cloud Scheduler job '${SCHEDULE_NAME}'..."
  gcloud scheduler jobs update http "${SCHEDULE_NAME}" \
    --location="${REGION}" \
    --schedule="${CRON_SCHEDULE}" \
    --time-zone="${TIMEZONE}" \
    --uri="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/${JOB_NAME}:run" \
    --http-method="POST" \
    --oauth-service-account-email="${SA_EMAIL}" \
    --project="${PROJECT_ID}"
else
  echo "Creating Cloud Scheduler job '${SCHEDULE_NAME}'..."
  gcloud scheduler jobs create http "${SCHEDULE_NAME}" \
    --location="${REGION}" \
    --schedule="${CRON_SCHEDULE}" \
    --time-zone="${TIMEZONE}" \
    --uri="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT_ID}/jobs/${JOB_NAME}:run" \
    --http-method="POST" \
    --oauth-service-account-email="${SA_EMAIL}" \
    --project="${PROJECT_ID}"
fi

echo "=================================================="
echo "CLOUD SCHEDULER CONFIGURED SUCCESSFULLY!"
echo "Schedule Name: ${SCHEDULE_NAME}"
echo "Cron Expression: ${CRON_SCHEDULE} (${TIMEZONE})"
echo "=================================================="
