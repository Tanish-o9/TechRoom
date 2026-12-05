#!/usr/bin/env bash
set -euo pipefail

# Idempotent Ubuntu 24.04 LTS bootstrap for TechRoom AWS staging host.
# Note: Adding any non-root user to the `docker` group grants root-equivalent
# control over the host. By default, this script keeps Docker root-owned and
# runs compose commands via sudo/SSM; pass ADD_USER_TO_DOCKER_GROUP=true only
# if an explicit operator account requires passwordless docker CLI access.

DEPLOY_DIR="${DEPLOY_DIR:-/opt/techroom}"
SECRETS_DIR="${SECRETS_DIR:-/etc/techroom}"
ADD_USER_TO_DOCKER_GROUP="${ADD_USER_TO_DOCKER_GROUP:-false}"

echo "[1/8] Updating Ubuntu apt metadata..."
sudo apt-get update -y
sudo apt-get install -y --no-install-recommends ca-certificates curl gnupg lsb-release jq unzip ufw

echo "[2/8] Installing Docker Engine & Compose plugin (official apt repo)..."
if ! command -v docker >/dev/null 2>&1; then
  sudo install -m 0755 -d /etc/apt/keyrings
  if [ ! -f /etc/apt/keyrings/docker.asc ]; then
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc >/dev/null
    sudo chmod a+r /etc/apt/keyrings/docker.asc
  fi
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "${VERSION_CODENAME}") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

echo "[3/8] Enabling Docker service..."
sudo systemctl enable --now docker

if [ "${ADD_USER_TO_DOCKER_GROUP}" = "true" ] && [ -n "${SUDO_USER:-}" ]; then
  echo "WARNING: Granting ${SUDO_USER} docker group membership (root-equivalent privileges)."
  sudo usermod -aG docker "${SUDO_USER}"
fi

echo "[4/8] Installing AWS CLI v2 if missing..."
if ! command -v aws >/dev/null 2>&1; then
  tmpdir="$(mktemp -d)"
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "${tmpdir}/awscliv2.zip"
  unzip -q "${tmpdir}/awscliv2.zip" -d "${tmpdir}"
  sudo "${tmpdir}/aws/install" --update
  rm -rf "${tmpdir}"
fi

echo "[5/8] Creating deployment & runtime secret directories..."
sudo mkdir -p "${DEPLOY_DIR}" "${SECRETS_DIR}" "${DEPLOY_DIR}/backups"
sudo chmod 0750 "${DEPLOY_DIR}"
sudo chmod 0700 "${SECRETS_DIR}"

echo "[6/8] Configuring UFW firewall (TCP 80 & 443 only)..."
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

echo "[7/8] Verifying Docker, Compose, and SSM Agent..."
docker --version
docker compose version
if systemctl is-active --quiet snap.amazon-ssm-agent.amazon-ssm-agent.service || systemctl is-active --quiet amazon-ssm-agent; then
  echo "SSM Agent: active"
else
  echo "WARNING: SSM Agent service not active; verify Ubuntu SSM snap/service." >&2
fi

echo "[8/8] Verifying host disk and memory capacity..."
df -h /
free -m
echo "Bootstrap complete."
