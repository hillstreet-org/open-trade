#!/usr/bin/env bash
# Publish the prepared Open Trade repository to GitHub.
#
# Why this script exists
# ----------------------
# The AI agent that prepared this tree had GitHub *API* access (it could read the
# repo, confirm admin rights, and change settings) but no git credential in its
# sandbox, so it could not `git push`. Everything else is done: the tree is
# complete, hardened, tested, and the CI/CD control plane is written.
#
# Run this from the root of the extracted archive.
#
#   ./scripts/publish.sh
#
# Requirements: git, and a credential that can push to hillstreet-org/open-trade.

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/hillstreet-org/open-trade.git}"
BRANCH="${BRANCH:-main}"

if [ ! -f "apps/api/pyproject.toml" ]; then
  echo "error: run this from the repository root (apps/api/pyproject.toml not found)" >&2
  exit 1
fi

# --- safety: never publish a secret -----------------------------------------
echo "==> scanning for credentials"
if grep -rInE '(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|[0-9]{8,10}:AA[A-Za-z0-9_-]{30,})' \
     --exclude-dir=.git --exclude-dir=node_modules --exclude=package-lock.json . ; then
  echo "error: a credential-like string was found above. Refusing to publish." >&2
  exit 1
fi
echo "    clean"

# --- safety: never publish runtime state ------------------------------------
if [ -f ".env" ]; then
  echo "error: .env exists. It is git-ignored, but remove it before publishing." >&2
  exit 1
fi

# --- initialise and push ----------------------------------------------------
if [ ! -d ".git" ]; then
  git init -q
  git symbolic-ref HEAD "refs/heads/${BRANCH}"
fi

git add -A
git -c user.name="${GIT_AUTHOR_NAME:-Open Trade}" \
    -c user.email="${GIT_AUTHOR_EMAIL:-engineering@hillstreet.ph}" \
    commit -q -m "Initial commit: Open Trade paper-trading platform

Source: FastAPI API + Next.js frontend + market-data and simulation packages.
Hardened for deployment: rate limiting, Sentry wiring, CORS gating, safe error
handling, production config validation, non-root container.

CI/CD: lint, tests, security scans, build, migration round-trip, Docker build;
PR validation with review summary; versioned image publish and staging deploy;
gated production release; rollback; Sentry/Linear incident reporting; scheduled
maintenance.

Paper trading only. No live order path, no exchange private keys." || echo "    (nothing new to commit)"

git remote remove origin 2>/dev/null || true
git remote add origin "$REPO_URL"

echo "==> pushing to ${REPO_URL} (${BRANCH})"
git push -u origin "$BRANCH"

echo
echo "Done. Next steps:"
echo "  1. Settings > Branches: require the 'CI OK' status check on ${BRANCH}."
echo "  2. Settings > Environments: create 'staging' and 'production';"
echo "     add required reviewers to 'production'."
echo "  3. Settings > Secrets: RAILWAY_TOKEN, LINEAR_API_KEY, DATABASE_URL,"
echo "     SUPABASE_ACCESS_TOKEN."
echo "  4. Settings > Variables: STAGING_API_URL, PRODUCTION_API_URL,"
echo "     RAILWAY_STAGING_SERVICE, RAILWAY_PRODUCTION_SERVICE, LINEAR_TEAM_ID,"
echo "     SUPABASE_PROJECT_REF, NEXT_PUBLIC_API_BASE_URL."
echo "  5. See docs/DEPLOYMENT.md for the full runbook."
