#!/bin/bash
# One-time setup for the GitHub "Deploy to droplet" button. Run it yourself from the repo root on the Mac:
#   bash research/deploy/setup_deploy_key.sh
# It makes a new SSH key used only by GitHub Actions, lets that key run nothing on the droplet but
# /opt/deploy/deploy.sh, stores the private key, the droplet address and its host fingerprint as encrypted
# GitHub Actions secrets, tests the key, then deletes the local copy. Nothing is printed or committed.
set -euo pipefail
REPO=Kunj121/pxq_stocks
K=$(mktemp -d)/deploykey
trap 'rm -f "$K" "$K.pub"' EXIT                 # the local copy goes whatever happens
ssh-keygen -q -t ed25519 -N "" -C "github-actions-deploy pxq_stocks" -f "$K"
PUB=$(cat "$K.pub")
HOSTIP=$(ssh -G pxq-droplet | awk '/^hostname /{print $2}')
ssh pxq-droplet "grep -v 'github-actions-deploy pxq_stocks' /root/.ssh/authorized_keys > /root/.ssh/ak.tmp; \
  echo 'restrict,command=\"/opt/deploy/deploy.sh\" $PUB' >> /root/.ssh/ak.tmp; \
  chmod 600 /root/.ssh/ak.tmp && mv /root/.ssh/ak.tmp /root/.ssh/authorized_keys"
gh secret set DROPLET_SSH_KEY --repo "$REPO" < "$K"
printf '%s' "$HOSTIP" | gh secret set DROPLET_HOST --repo "$REPO"
ssh-keyscan -t ed25519 "$HOSTIP" 2>/dev/null | gh secret set DROPLET_KNOWN_HOSTS --repo "$REPO"
echo "--- the new key, asked for 'status' (should answer):"
ssh -i "$K" -o IdentitiesOnly=yes "root@$HOSTIP" status | grep -v '^==='
echo "--- the new key, asked for a shell command (should be refused):"
ssh -i "$K" -o IdentitiesOnly=yes "root@$HOSTIP" 'cat /etc/passwd' | grep -v '^===' | head -1 || true   # refused = exit 2, expected
rm -f "$K" "$K.pub"
echo "--- done; secrets now on $REPO:"; gh secret list --repo "$REPO"
