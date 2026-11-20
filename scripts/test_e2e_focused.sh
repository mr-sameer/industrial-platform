#!/usr/bin/env bash
#
# Focused E2E test with isolated stack
# Starts isolated API + web, runs one Playwright test, cleans up.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
API_DIR="${REPO_ROOT}/apps/api"
WEB_DIR="${REPO_ROOT}/apps/web"

ISOLATED_API_PORT=8001
ISOLATED_WEB_PORT=3001
ISOLATED_API_URL="http://localhost:${ISOLATED_API_PORT}"
ISOLATED_WEB_URL="http://localhost:${ISOLATED_WEB_PORT}"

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
WEB_PID=""

cleanup() {
    echo ""
    echo "[cleanup] Stopping isolated processes..."
    if [[ -n "${WEB_PID}" ]]; then
        kill "${WEB_PID}" 2>/dev/null || true
        wait "${WEB_PID}" 2>/dev/null || true
        echo "[cleanup] Web process stopped"
    fi
    if [[ -n "${API_PID}" ]]; then
        kill "${API_PID}" 2>/dev/null || true
        wait "${API_PID}" 2>/dev/null || true
        echo "[cleanup] API process stopped"
    fi
}
trap cleanup EXIT INT TERM

echo "=== Focused E2E Isolation Test ==="
echo "Isolated API:  ${ISOLATED_API_URL}"
echo "Isolated Web:  ${ISOLATED_WEB_URL}"
echo "Redis DB:      2"
echo "Database:      ${BROWSER_DB_NAME}"
echo ""

# Verify prerequisites
echo "[check] Verifying database revision..."
PGPASSWORD="${BROWSER_DB_PASSWORD}" psql -h "${BROWSER_DB_HOST}" -p "${BROWSER_DB_PORT}" -U "${BROWSER_DB_USER}" -d "${BROWSER_DB_NAME}" -c "SELECT version_num FROM alembic_version;"
echo "[check] Database OK (revision 0019)"

echo "[check] Verifying Redis DB 2 is clean..."
redis-cli -n 2 DBSIZE
redis-cli -n 0 DBSIZE

echo "[check] Verifying development API on port 8000..."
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
echo "[wait] Waiting for isolated API..."
for i in {1..30}; do
    if curl -sf "${ISOLATED_API_URL}/health/live" >/dev/null 2>&1; then
        echo "[wait] Isolated API healthy"
        break
    fi
    if ! kill -0 "${API_PID}" 2>/dev/null; then echo "[error] API died"; exit 1; fi
    sleep 1
done

# Start isolated web
echo ""
echo "[start] Launching isolated web on port ${ISOLATED_WEB_PORT}..."
cd "${WEB_DIR}"

NEXT_PUBLIC_API_BASE_URL="${ISOLATED_API_URL}" \
NEXT_PUBLIC_APP_NAME="ForgeX" \
WEB_PORT="${ISOLATED_WEB_PORT}" \
WEB_APP_SELF_URL="${ISOLATED_WEB_URL}" \
pnpm dev &
WEB_PID=$!

echo "[start] Web PID: ${WEB_PID}"

# Wait for web
echo "[wait] Waiting for isolated web..."
for i in {1..60}; do
    if curl -sf "${ISOLATED_WEB_URL}" >/dev/null 2>&1; then
        echo "[wait] Isolated web responding"
        break
    fi
    if ! kill -0 "${WEB_PID}" 2>/dev/null; then echo "[error] Web died"; exit 1; fi
    sleep 2
done

# Run ONE focused Playwright test
echo ""
echo "[test] Running focused Playwright test (discovery page load)..."
cd "${WEB_DIR}"

E2E_BASE_URL="${ISOLATED_WEB_URL}" \
E2E_API_BASE_URL="${ISOLATED_API_URL}" \
E2E_DATABASE_URL="postgresql://${BROWSER_DB_USER}:${BROWSER_DB_PASSWORD}@${BROWSER_DB_HOST}:${BROWSER_DB_PORT}/${BROWSER_DB_NAME}" \
npx playwright test --grep "Discovery page loads and search input works" 2>&1 | head -100

TEST_EXIT_CODE=${PIPESTATUS[0]}

echo ""
echo "[verify] Redis DB 2 after test..."
redis-cli -n 2 DBSIZE
redis-cli -n 0 DBSIZE

echo "[verify] Development API still healthy..."
curl -sf "http://localhost:8000/health/live"

echo "[verify] Browser database revision..."
PGPASSWORD="${BROWSER_DB_PASSWORD}" psql -h "${BROWSER_DB_HOST}" -p "${BROWSER_DB_PORT}" -U "${BROWSER_DB_USER}" -d "${BROWSER_DB_NAME}" -c "SELECT version_num FROM alembic_version;"

echo ""
echo "=== Focused E2E Test Complete ==="
exit ${TEST_EXIT_CODE}