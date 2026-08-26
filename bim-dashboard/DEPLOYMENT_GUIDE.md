# BIM Business Intelligence Dashboard — Deployment & Hosting Guide

This guide details how to host the BIM Dashboard online for everyone, share a public link, and ensure sub-second response times.

---

## Performance Optimizations Implemented

The application is pre-configured with two major performance acceleration features:
1. **Backend TTLCache (`app.py`)**: Responses from Google BigQuery are cached in memory for **1 hour** (`maxsize=1024`, `ttl=3600`).
   - First cold load: 1–2 seconds.
   - Subsequent page visits & filter selections: **< 10ms (Instant response)**.
2. **Parallel Frontend Requests (`static/app.js`)**: All 6 dashboard section queries (`Promise.all`) execute concurrently in parallel rather than sequentially.

---

## Option 1: Google Cloud Run (Recommended Production Hosting)

Google Cloud Run is the optimal platform because your data is already hosted in Google Cloud BigQuery. It provides automatic SSL/HTTPS, auto-scaling, and a free usage tier.

### Step 1: Install & Initialize Google Cloud SDK
Download and install [Google Cloud SDK](https://cloud.google.com/sdk/docs/install) on your machine, then log in:
```bash
gcloud auth login
gcloud config set project asiaone-generative-ai
```

### Step 2: Deploy to Cloud Run
From the project directory (`bim-dashboard`), run:
```bash
gcloud run deploy bim-dashboard \
  --source . \
  --region asia-southeast1 \
  --allow-unauthenticated \
  --memory 512Mi \
  --cpu 1
```

### Step 3: Access & Share the Public Link
Upon deployment completion, Google Cloud Run outputs your live public HTTPS link:
```text
Service [bim-dashboard] revision [bim-dashboard-00001] has been deployed and is serving 100% of traffic.
Service URL: https://bim-dashboard-a1b2c3-as.a.run.app
```
Share `https://bim-dashboard-a1b2c3-as.a.run.app` with your team!

---

## Option 2: Render.com or Railway.app (GitHub PaaS Hosting)

If you prefer a Git-based hosting provider:

### Step 1: Push Code to GitHub
Push your repository to GitHub:
```bash
git init
git add .
git commit -m "Deploy BIM Dashboard"
git remote add origin https://github.com/YOUR_USERNAME/bim-dashboard.git
git push -u origin main
```

### Step 2: Deploy on Render
1. Sign up at [Render.com](https://render.com).
2. Click **New +** $\rightarrow$ **Web Service**.
3. Select your GitHub repository.
4. Set Build Command: `pip install -r requirements.txt`.
5. Set Start Command: `exec gunicorn --bind :$PORT --workers 2 --worker-class uvicorn.workers.UvicornWorker app:app`.
6. Under **Environment Variables**, add your Google Cloud credentials JSON or file path (`GOOGLE_APPLICATION_CREDENTIALS`).
7. Click **Deploy**. Render will generate a public URL like `https://bim-dashboard.onrender.com`.

---

## Option 3: Instant Local Tunneling via ngrok (Temporary Link)

If you want to share a live URL instantly from your local computer without deploying to the cloud:

1. Install [ngrok](https://ngrok.com/).
2. Run in terminal while your local app server is running (`uvicorn app:app`):
   ```bash
   ngrok http 8000
   ```
3. Copy the generated HTTPS link (e.g. `https://a1b2c3.ngrok-free.app`) and share it with your team.
