@echo off
echo ========================================================
echo   Deploying BIM Industry Classifier to Google Cloud Run
echo ========================================================
echo Step 1: Setting active account to vinnie.seah@asiaone.com...
call gcloud.cmd config set account vinnie.seah@asiaone.com
echo.
echo Step 2: Logging in to Google Cloud...
call gcloud.cmd auth login
echo.
echo Step 3: Submitting container build...
call gcloud.cmd builds submit --tag=asia-southeast1-docker.pkg.dev/asiaone-generative-ai/bim-repository/bim-industry-classifier:latest --project=asiaone-generative-ai .
echo.
echo Step 4: Deploying Cloud Run Job...
call gcloud.cmd run jobs deploy bim-industry-classifier --image=asia-southeast1-docker.pkg.dev/asiaone-generative-ai/bim-repository/bim-industry-classifier:latest --region=asia-southeast1 --project=asiaone-generative-ai --memory=2Gi --cpu=1 --task-timeout=3600s --max-retries=1 --set-env-vars="GCP_PROJECT=asiaone-generative-ai,BQ_DATASET=branded_content,BQ_DICTIONARY_TABLE=dictionary,BQ_INDUSTRY_OUTPUT_TABLE=industry_output,ONLY_UNCLASSIFIED=true,GEMINI_MODEL=gemini-2.5-flash,VERTEX_LOCATION=asia-southeast1"
echo.
if %ERRORLEVEL% EQU 0 (
    echo ========================================================
    echo   Classifier Job Deployment Complete!
    echo ========================================================
) else (
    echo ========================================================
    echo   Deployment Encountered an Error (Code: %ERRORLEVEL%)
    echo ========================================================
)
pause
