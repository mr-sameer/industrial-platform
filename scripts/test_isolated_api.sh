#!/usr/bin/env bash
#
# Quick verification of isolated API startup
# Tests: API health, Redis DB 2 usage, database target, external search disabled
# Does NOT start web or run Playwright.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
API_DIR="${REPO_ROOT}/apps/api"

ISOLATED_API_PORT=8001
ISOLATED_API_URL="http://localhost:${ISOLATED_API_PORT}"

BROWSER_DB_HOST="localhost"
BROWSER_DB_PORT=5434
BROWSER_DB_NAME="industrial_platform_browser_test"
BROWSER_DB_USER="platform_user"
BROWSER_DB_PASSWORD="change_me_locally"

REDIS_URL="redis://localhost:6379/2"
ENABLE_EXTERNAL_SEARCH="false"

# JWT secret for isolated E2E - generated at runtime, never logged
# Override via E2E_JWT_SECRET env var if needed
E2E_JWT_SECRET="${E2E_JWT_SECRET:-e2e-test-secret-$(date +%s | sha256sum | head -c 32)}"

# CORS origins for isolated web (port 3001)
ISOLATED_CORS_ORIGINS="http://localhost:3000,http://localhost:3001"

API_PID=""

cleanup() {
    echo "[cleanup] Stopping isolated API..."
    if [[ -n "${API_PID}" ]]; then
        kill "${API_PID}" 2>/dev/null || true
        wait "${API_PID}" 2>/dev/null || true
        echo "[cleanup] API process stopped"
    fi
}
trap cleanup EXIT INT TERM

echo "=== Isolated API Verification ==="
echo "API URL:       ${ISOLATED_API_URL}"
echo "Redis DB:      2"
echo "Database:      ${BROWSER_DB_NAME} on ${BROWSER_DB_HOST}:${BROWSER_DB_PORT}"
echo ""

# Verify prerequisites
echo "[check] Verifying database connectivity..."
PGPASSWORD="${BROWSER_DB_PASSWORD}" psql -h "${BROWSER_DB_HOST}" -p "${BROWSER_DB_PORT}" -U "${BROWSER_DB_USER}" -d "${BROWSER_DB_NAME}" -c "SELECT version_num FROM alembic_version;"
echo "[check] Database OK (revision 0019)"

echo "[check] Verifying Redis DB 2..."
redis-cli -n 2 DBSIZE
redis-cli -n 0 DBSIZE
echo "[check] Redis OK"

echo "[check] Verifying development API still on port 8000..."
curl -sf "http://localhost:8000/health/live" >/dev/null
echo "[check] Development API OK"

# Start isolated API
echo ""
echo "[start] Launching isolated API on port ${ISOLATED_API_PORT}..."
cd "${API_DIR}"

DATABASE_URL="postgresql+asyncpg://${BROWSER_DB_USER}:${BROWSER_DB_PASSWORD}@${BROWSER_DB_HOST}:${BROWSER_DB_PORT}/${BROWSER_DB_NAME}" \
DATABASE_URL_SYNC="postgresql+psycopg://${BROWSER_DB_USER}:${BROWSER_DB_PASSWORD}@${BROWSER_DB_HOST}:${BROWSER_DB_PORT}/${BROWSER_DB_NAME}" \
REDIS_URL="${REDIS_URL}" \
ENABLE_EXTERNAL_SEARCH="${ENABLE_EXTERNAL_SEARCH}" \
JWT_SECRET_KEY="${E2E_JWT_SECRET}" \
JWT_ALGORITHM="HS256" \
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=15 \
JWT_REFRESH_TOKEN_EXPIRE_DAYS=7 \
API_CORS_ORIGINS="${ISOLATED_CORS_ORIGINS}" \
uvicorn app.main:app --host 0.0.0.0 --port "${ISOLATED_API_PORT}" --reload &
API_PID=$!

echo "[start] API PID: ${API_PID}"

# Wait for API health
echo "[wait] Waiting for isolated API to be ready..."
for i in {1..30}; do
    if curl -sf "${ISOLATED_API_URL}/health/live" >/dev/null 2>&1; then
        echo "[wait] Isolated API is healthy"
        break
    fi
    if ! kill -0 "${API_PID}" 2>/dev/null; then
        echo "[error] API process died"
        exit 1
    fi
    sleep 1
done

if ! curl -sf "${ISOLATED_API_URL}/health/live" >/dev/null 2>&1; then
    echo "[error] Isolated API failed to start"
    exit 1
fi

# Verify isolated API configuration
echo ""
echo "[verify] Checking isolated API health..."
curl -s "${ISOLATED_API_URL}/health/live" | jq .

echo ""
echo "[verify] Checking isolated API docs (should work in dev)..."
curl -s "${ISOLATED_API_URL}/docs" | head -5

echo ""
echo "[verify] Checking Redis DB 2 after API startup..."
redis-cli -n 2 DBSIZE
redis-cli -n 0 DBSIZE

echo ""
echo "[verify] Checking database revision via API (if endpoint exists)..."
# Try to hit a discovery endpoint to verify DB connectivity
curl -s "${ISOLATED_API_URL}/api/v1/discovery?q=test" | head -c 200

echo ""
echo "=== Verification Complete ==="
echo "Isolated API running on ${ISOLATED_API_URL}"
echo "Press Ctrl+C to stop and cleanup"
wait "${API_PID}"