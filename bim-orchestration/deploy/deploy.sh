#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="asiaone-generative-ai"
REGION="asia-southeast1"
WORKFLOW_NAME="bim-weekly-orchestration"
SCHEDULE_NAME="bim-weekly-pipeline-trigger"
CRON_SCHEDULE="0 2 * * 1" # Every Monday at 02:00 AM SGT
TIMEZONE="Asia/Singapore"
SA_NAME="bim-workflow-sa"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "=================================================="
echo "DEPLOYING BIM WEEKLY ORCHESTRATION WORKFLOW"
echo "Project:  ${PROJECT_ID}"
echo "Region:   ${REGION}"
echo "Workflow: ${WORKFLOW_NAME}"
echo "Schedule: ${CRON_SCHEDULE} (${TIMEZONE})"
echo "=================================================="

# 1. Enable Cloud Workflows and Cloud Scheduler APIs
gcloud services enable \
  workflows.googleapis.com \
  workflowexecutions.googleapis.com \
  cloudscheduler.googleapis.com \
  --project="${PROJECT_ID}"

# 2. Create Service Account if it does not exist
if ! gcloud iam service-accounts describe "${SA_EMAIL}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Creating Workflow Service Account ${SA_EMAIL}..."
  gcloud iam service-accounts create "${SA_NAME}" \
    --display-name="BIM Workflow Orchestrator Service Account" \
    --project="${PROJECT_ID}"
fi

# 3. Grant IAM roles (Cloud Run Admin / Invoker + Workflows Invoker)
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/run.admin" \
  --condition=None

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/workflows.invoker" \
  --condition=None

# 4. Deploy Cloud Workflow
echo "Deploying Cloud Workflow '${WORKFLOW_NAME}'..."
gcloud workflows deploy "${WORKFLOW_NAME}" \
  --source="workflow.yaml" \
  --location="${REGION}" \
  --service-account="${SA_EMAIL}" \
  --project="${PROJECT_ID}"

# 5. Configure Cloud Scheduler trigger
if gcloud scheduler jobs describe "${SCHEDULE_NAME}" --location="${REGION}" --project="${PROJECT_ID}" &>/dev/null; then
  echo "Updating existing Cloud Scheduler trigger '${SCHEDULE_NAME}'..."
  gcloud scheduler jobs update http "${SCHEDULE_NAME}" \
    --location="${REGION}" \
    --schedule="${CRON_SCHEDULE}" \
    --time-zone="${TIMEZONE}" \
    --uri="https://workflowexecutions.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/workflows/${WORKFLOW_NAME}/executions" \
    --http-method="POST" \
    --oauth-service-account-email="${SA_EMAIL}" \
    --project="${PROJECT_ID}"
else
  echo "Creating Cloud Scheduler trigger '${SCHEDULE_NAME}'..."
  gcloud scheduler jobs create http "${SCHEDULE_NAME}" \
    --location="${REGION}" \
    --schedule="${CRON_SCHEDULE}" \
    --time-zone="${TIMEZONE}" \
    --uri="https://workflowexecutions.googleapis.com/v1/projects/${PROJECT_ID}/locations/${REGION}/workflows/${WORKFLOW_NAME}/executions" \
    --http-method="POST" \
    --oauth-service-account-email="${SA_EMAIL}" \
    --project="${PROJECT_ID}"
fi

echo "=================================================="
echo "ORCHESTRATION WORKFLOW & SCHEDULER DEPLOYED!"
echo "Workflow: ${WORKFLOW_NAME}"
echo "Trigger:  ${SCHEDULE_NAME} (${CRON_SCHEDULE})"
echo "=================================================="
