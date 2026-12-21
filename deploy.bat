@echo off
echo ========================================================
echo   Deploying BIM Dashboard to Google Cloud Run
echo ========================================================
echo Step 1: Setting active account to vinnie.seah@asiaone.com...
call gcloud.cmd config set account vinnie.seah@asiaone.com
echo.
echo Step 2: Logging in to Google Cloud...
call gcloud.cmd auth login
echo.
echo Step 3: Deploying container to Cloud Run...
call gcloud.cmd run deploy bim-dashboard --source bim-dashboard --region asia-southeast1 --project asiaone-generative-ai --allow-unauthenticated
echo.
if %ERRORLEVEL% EQU 0 (
    echo ========================================================
    echo   Deployment Complete!
    echo ========================================================
    call gcloud.cmd run services describe bim-dashboard --region asia-southeast1 --project asiaone-generative-ai --format="value(status.url)"
) else (
    echo ========================================================
    echo   Deployment Encountered an Error (Code: %ERRORLEVEL%)
    echo ========================================================
)
