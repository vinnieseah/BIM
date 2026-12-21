@echo off
echo ========================================================
echo   Deploying BIM Ingestion Job to Google Cloud Run
echo ========================================================
echo Step 1: Setting active account to vinnie.seah@asiaone.com...
call gcloud.cmd config set account vinnie.seah@asiaone.com
echo.
echo Step 2: Logging in to Google Cloud...
call gcloud.cmd auth login
echo.
echo Step 3: Submitting container build...
call gcloud.cmd builds submit --tag=asia-southeast1-docker.pkg.dev/asiaone-generative-ai/bim-repository/bim-weekly-ingestion:latest --project=asiaone-generative-ai .
echo.
echo Step 4: Deploying Cloud Run Job...
call gcloud.cmd run jobs deploy bim-weekly-ingestion --image=asia-southeast1-docker.pkg.dev/asiaone-generative-ai/bim-repository/bim-weekly-ingestion:latest --region=asia-southeast1 --service-account=bim-ingestion-sa@asiaone-generative-ai.iam.gserviceaccount.com --update-env-vars="GCP_PROJECT=asiaone-generative-ai,BQ_DATASET=branded_content,TIMEZONE=Asia/Singapore" --args="--mode,weekly" --tasks=1 --max-retries=1 --task-timeout=3600s --project=asiaone-generative-ai
echo.
if %ERRORLEVEL% EQU 0 (
    echo ========================================================
    echo   Ingestion Job Deployment Complete!
    echo ========================================================
) else (
    echo ========================================================
    echo   Deployment Encountered an Error (Code: %ERRORLEVEL%)
    echo ========================================================
)
pause
