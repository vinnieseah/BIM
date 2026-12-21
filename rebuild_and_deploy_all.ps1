# Rebuild and redeploy all BIM production containers
$ErrorActionPreference = "Stop"
$PROJECT = "asiaone-generative-ai"
$REGION = "asia-southeast1"
$GCLOUD = "gcloud.cmd"
$PSScriptRoot = Split-Path -Parent -Path $MyInvocation.MyCommand.Definition

Write-Host "=================================================================="
Write-Host "REBUILDING & REDEPLOYING BIM PRODUCTION SERVICES"
Write-Host "=================================================================="

# 1. bim-dashboard
Write-Host "`n[1/3] Building and Deploying bim-dashboard..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/cloud-run-source-deploy/bim-dashboard:latest" "$PSScriptRoot/bim-dashboard"
& $GCLOUD run deploy bim-dashboard --image="asia-southeast1-docker.pkg.dev/$PROJECT/cloud-run-source-deploy/bim-dashboard:latest" --region=$REGION --project=$PROJECT --quiet

# 2. bim-weekly-ingestion
Write-Host "`n[2/3] Building and Deploying bim-weekly-ingestion (Cloud Run Job)..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-weekly-ingestion:latest" "$PSScriptRoot/bim-weekly-ingestion"
& $GCLOUD run jobs deploy bim-weekly-ingestion --image="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-weekly-ingestion:latest" --region=$REGION --project=$PROJECT --quiet

# 3. bim-industry-classifier
Write-Host "`n[3/3] Building and Deploying bim-industry-classifier (Cloud Run Job)..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-industry-classifier:latest" "$PSScriptRoot/bim-industry-classifier"
& $GCLOUD run jobs deploy bim-industry-classifier --image="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-industry-classifier:latest" --region=$REGION --project=$PROJECT --quiet

Write-Host "`n=================================================================="
Write-Host "ALL BIM PRODUCTION SERVICES SUCCESSFULLY BUILT AND DEPLOYED!"
Write-Host "=================================================================="
