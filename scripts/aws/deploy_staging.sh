#!/usr/bin/env bash
set -euo pipefail

# Repeatable, non-destructive TechRoom AWS staging deployment script.
# Never uses `docker compose down -v`, never prints secret values.

DEPLOY_DIR="${DEPLOY_DIR:-/opt/techroom}"
APP_DIR="${APP_DIR:-${DEPLOY_DIR}/app}"
ENV_FILE="${ENV_FILE:-/etc/techroom/staging.env}"
SECRET_ID="${SECRET_ID:-techroom/staging/env}"
AWS_REGION="${AWS_REGION:-ap-south-1}"
EXPECTED_BRANCH="${EXPECTED_BRANCH:-main}"
EXPECTED_COMMIT="${EXPECTED_COMMIT:-}"
COMPOSE_FILES="-f docker-compose.prod.yml -f docker-compose.staging.yml"

echo "[1/10] Checking prerequisites..."
for bin in git docker aws curl jq; do
  command -v "${bin}" >/dev/null 2>&1 || { echo "Missing required tool: ${bin}" >&2; exit 1; }
done
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 plugin required" >&2; exit 1; }

cd "${APP_DIR}"

echo "[2/10] Verifying git branch and commit..."
git fetch origin "${EXPECTED_BRANCH}"
if [ -n "${EXPECTED_COMMIT}" ]; then
  if ! git merge-base --is-ancestor "${EXPECTED_COMMIT}" "origin/${EXPECTED_BRANCH}"; then
    echo "Commit ${EXPECTED_COMMIT} is not on origin/${EXPECTED_BRANCH}." >&2
    exit 1
  fi
  git checkout -B "${EXPECTED_BRANCH}" "${EXPECTED_COMMIT}"
else
  git checkout -B "${EXPECTED_BRANCH}" "origin/${EXPECTED_BRANCH}"
fi
echo "Deploying commit: $(git rev-parse --short HEAD)"

echo "[3/10] Fetching runtime secrets from AWS Secrets Manager (${SECRET_ID})..."
umask 077
tmp_env="$(mktemp)"
trap 'rm -f "${tmp_env}"' EXIT
aws secretsmanager get-secret-value \
  --region "${AWS_REGION}" \
  --secret-id "${SECRET_ID}" \
  --query SecretString \
  --output text | jq -r 'to_entries | .[] | "\(.key)=\(.value)"' > "${tmp_env}"
sudo install -m 0600 -o root -g root "${tmp_env}" "${ENV_FILE}"
rm -f "${tmp_env}"

echo "[4/10] Validating required environment keys (values redacted)..."
required_keys=(
  TECHROOM_DOMAIN
  POSTGRES_PASSWORD
  SECRET_KEY
  SANDBOX_INTERNAL_TOKEN
)
for key in "${required_keys[@]}"; do
  if ! sudo grep -qE "^${key}=.+" "${ENV_FILE}"; then
    echo "Missing or empty required key in ${ENV_FILE}: ${key}" >&2
    exit 1
  fi
done

TECHROOM_DOMAIN_VAL="$(sudo awk -F= '$1=="TECHROOM_DOMAIN"{print $2}' "${ENV_FILE}")"
if [ -z "${TECHROOM_DOMAIN_VAL}" ] || [[ "${TECHROOM_DOMAIN_VAL}" == *"YOUR_DOMAIN"* ]]; then
  echo "TECHROOM_DOMAIN is not set to a real DNS domain." >&2
  exit 1
fi

echo "[5/10] Verifying DNS resolution for ${TECHROOM_DOMAIN_VAL}..."
if command -v getent >/dev/null 2>&1; then
  getent ahosts "${TECHROOM_DOMAIN_VAL}" >/dev/null || {
    echo "DNS lookup failed for ${TECHROOM_DOMAIN_VAL}. Configure Route 53 A record before HTTPS provisioning." >&2
    exit 1
  }
fi

echo "[6/10] Checking gVisor (runsc) runtime and validating Docker Compose..."
if docker info --format '{{.Runtimes}}' 2>/dev/null | grep -qw runsc; then
  echo "gVisor runtime (runsc) detected: enabling docker-compose.gvisor.yml."
  COMPOSE_FILES="${COMPOSE_FILES} -f docker-compose.gvisor.yml"
else
  echo "WARNING: gVisor (runsc) not detected. Disabling public sandbox execution (SANDBOX_MODE=disabled) rather than exposing unrestricted Docker socket."
  export SANDBOX_MODE="disabled"
fi
docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} config >/dev/null

echo "[7/10] Building frontend static bundle..."
if [ -d "${APP_DIR}/frontend" ]; then
  if command -v npm >/dev/null 2>&1; then
    (cd "${APP_DIR}/frontend" && npm ci && npx tsc --noEmit && npm run build)
  else
    docker run --rm -v "${APP_DIR}/frontend:/app" -w /app node:20-alpine sh -c "npm ci && npx tsc --noEmit && npm run build"
  fi
fi

echo "[8/10] Pulling base images, building services, and starting stack..."
docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} pull --ignore-buildable
docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} up -d --build --remove-orphans

echo "[9/10] Running non-destructive Alembic database migrations..."
docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} exec -T api alembic upgrade head

echo "[10/10] Waiting for readiness endpoint..."
for i in $(seq 1 30); do
  if curl -fsS "https://${TECHROOM_DOMAIN_VAL}/api/v1/health/ready" >/dev/null 2>&1; then
    echo "Staging deployment healthy: https://${TECHROOM_DOMAIN_VAL}"
    docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} ps
    exit 0
  fi
  sleep 5
done

echo "Readiness check timed out for https://${TECHROOM_DOMAIN_VAL}/api/v1/health/ready" >&2
docker compose --env-file "${ENV_FILE}" ${COMPOSE_FILES} ps
exit 1
