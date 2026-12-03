#!/usr/bin/env bash
set -euo pipefail

# Script de deploy com 1 comando para o Google Cloud Run (São Paulo)
# Pré-requisito: Google Cloud CLI (gcloud) autenticado (gcloud auth login)

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source ".env"
  set +a
fi

PROJECT_ID="${FIREBASE_PROJECT_ID:-${GOOGLE_CLOUD_PROJECT:-}}"
BUCKET="${FIREBASE_STORAGE_BUCKET:-}"
GEMINI_KEY="${GEMINI_API_KEY:-}"
SERVICE_NAME="${CLOUD_RUN_SERVICE:-panificadora-sao-pedro}"
REGION="${CLOUD_RUN_REGION:-southamerica-east1}"

if [ -z "$PROJECT_ID" ]; then
  echo "Erro: defina FIREBASE_PROJECT_ID no arquivo .env antes de publicar."
  exit 1
fi

if [ -z "$GEMINI_KEY" ]; then
  echo "Erro: defina GEMINI_API_KEY no arquivo .env antes de publicar."
  exit 1
fi

ENV_VARS="FIREBASE_PROJECT_ID=${PROJECT_ID},GEMINI_API_KEY=${GEMINI_KEY},USE_FIRESTORE=true"
if [ -n "$BUCKET" ]; then
  ENV_VARS="${ENV_VARS},FIREBASE_STORAGE_BUCKET=${BUCKET}"
fi

echo "Publicando '${SERVICE_NAME}' no Google Cloud Run (${REGION}) — projeto: ${PROJECT_ID}..."

gcloud run deploy "${SERVICE_NAME}" \
  --source . \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --platform managed \
  --allow-unauthenticated \
  --memory 512Mi \
  --max-instances 2 \
  --set-env-vars "${ENV_VARS}"
