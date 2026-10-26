# Deploying to Google Cloud Run

Workflow: [`.github/workflows/deploy-cloudrun.yml`](../.github/workflows/deploy-cloudrun.yml)
(manual `workflow_dispatch` only). Image: [`deploy/container/Dockerfile`](container/Dockerfile)
— models and Parquet tables are baked in, so the service needs no bucket or database.

The workflow has **not** been run against a real GCP project from this repo; the
values below are placeholders you fill in.

## Cost

Settings chosen to stay inside the Cloud Run and Artifact Registry always-free
quotas for a low-traffic demo: `--min-instances=0` (scale to zero),
`--max-instances=1`, 1 vCPU / 2 GiB. Check the current quotas at
<https://cloud.google.com/run/pricing> and set a billing budget alert — GCP needs a
billing account even for free-tier use. Delete old images in Artifact Registry so
storage stays under the free allowance. Cold starts take a while: the app loads the
Parquet tables into memory at boot.

## One-time setup (run locally with `gcloud`)

```bash
PROJECT_ID=your-project-id
REGION=us-central1
REPO=cricxai
GH_REPO=<github-user>/CricXAI
SA=cricxai-deployer

gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com artifactregistry.googleapis.com iamcredentials.googleapis.com

gcloud artifacts repositories create $REPO --repository-format=docker --location=$REGION

gcloud iam service-accounts create $SA
for role in roles/run.admin roles/artifactregistry.writer roles/iam.serviceAccountUser; do
  gcloud projects add-iam-policy-binding $PROJECT_ID \
    --member="serviceAccount:$SA@$PROJECT_ID.iam.gserviceaccount.com" --role=$role
done

# Workload Identity Federation (keyless GitHub -> GCP auth)
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc github \
  --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository=='$GH_REPO'"
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
gcloud iam service-accounts add-iam-policy-binding $SA@$PROJECT_ID.iam.gserviceaccount.com \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$GH_REPO"
```

## GitHub settings (Settings -> Secrets and variables -> Actions)

| Kind | Name | Value |
|---|---|---|
| secret | `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/<PROJECT_NUMBER>/locations/global/workloadIdentityPools/github/providers/github` |
| secret | `GCP_SERVICE_ACCOUNT` | `cricxai-deployer@<PROJECT_ID>.iam.gserviceaccount.com` |
| variable | `GCP_PROJECT_ID` | `<PROJECT_ID>` |
| variable | `GCP_REGION` | `us-central1` |
| variable | `GCP_AR_REPO` | `cricxai` |

Then Actions -> **Deploy to Cloud Run** -> Run workflow. The last step polls
`/readyz` on the new URL.

## Local container check

```bash
docker build -f deploy/container/Dockerfile -t cricxai .
docker run --rm -e PORT=8080 -p 8080:8080 cricxai
curl localhost:8080/readyz
```
