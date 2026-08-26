$ErrorActionPreference = "Stop"
$PROJECT = "asiaone-generative-ai"
$REGION = "asia-southeast1"
$GCLOUD = "C:\Users\VinnieSEAH(ASIAONE)\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
$BASE = "C:\Users\VinnieSEAH(ASIAONE)\.gemini\antigravity\scratch"

Write-Host "=================================================================="
Write-Host "REBUILDING & REDEPLOYING ALL 4 BIM PRODUCTION CONTAINERS"
Write-Host "=================================================================="

# 1. bim-dashboard
Write-Host "`n[1/4] Building and Deploying bim-dashboard..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/cloud-run-source-deploy/bim-dashboard:latest" "$BASE\bim-dashboard"
& $GCLOUD run deploy bim-dashboard --image="asia-southeast1-docker.pkg.dev/$PROJECT/cloud-run-source-deploy/bim-dashboard:latest" --region=$REGION --project=$PROJECT --quiet

# 2. bim-weekly-ingestion
Write-Host "`n[2/4] Building and Deploying bim-weekly-ingestion (Job only, no execution)..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-weekly-ingestion:latest" "$BASE\bim-weekly-ingestion"
& $GCLOUD run jobs deploy bim-weekly-ingestion --image="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-weekly-ingestion:latest" --region=$REGION --project=$PROJECT --quiet

# 3. bim-industry-classifier
Write-Host "`n[3/4] Building and Deploying bim-industry-classifier..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-industry-classifier:latest" "$BASE\bim-industry-classifier"
& $GCLOUD run jobs deploy bim-industry-classifier --image="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-industry-classifier:latest" --region=$REGION --project=$PROJECT --quiet

# 4. bim-serving-sync
Write-Host "`n[4/4] Building and Deploying bim-serving-sync..."
& $GCLOUD builds submit --project=$PROJECT --region=$REGION --tag="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-serving-sync:latest" "$BASE\bim-serving-sync"
& $GCLOUD run jobs deploy bim-serving-sync --image="asia-southeast1-docker.pkg.dev/$PROJECT/bim-repository/bim-serving-sync:latest" --region=$REGION --project=$PROJECT --quiet

Write-Host "`n=================================================================="
Write-Host "ALL 4 CONTAINERS SUCCESSFULLY BUILT AND DEPLOYED!"
Write-Host "=================================================================="
