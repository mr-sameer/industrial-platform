#!/usr/bin/env bash
#
# ForgeX E2E Isolation Runner
#
# Starts an isolated API + web stack for browser E2E tests:
#   - API on port 8001 with Redis DB 2 and browser-test database
#   - Web on port 3001 pointing to isolated API
#   - Playwright configured to use both
#
# Prerequisites:
#   - Docker infrastructure running (postgres, test-postgres, redis)
#   - industrial_platform_browser_test database exists and migrated
#   - Redis DB 2 available
#
# Does NOT affect:
#   - Development API (port 8000, Redis DB 0, industrial_platform DB)
#   - Development Web (port 3000, points to dev API)
#   - Pytest (Redis DB 1)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
API_DIR="${REPO_ROOT}/apps/api"
WEB_DIR="${REPO_ROOT}/apps/web"

# Configuration
ISOLATED_API_PORT=8001
ISOLATED_WEB_PORT=3001
ISOLATED_API_URL="http://localhost:${ISOLATED_API_PORT}"
ISOLATED_WEB_URL="http://localhost:${ISOLATED_WEB_PORT}"

# Database (browser-test DB on test-postgres host port 5434)
BROWSER_DB_HOST="localhost"
BROWSER_DB_PORT=5434
BROWSER_DB_NAME="industrial_platform_browser_test"
BROWSER_DB_USER="platform_user"
BROWSER_DB_PASSWORD="change_me_locally"

# Redis
REDIS_URL="redis://localhost:6379/2"

# Feature flags
ENABLE_EXTERNAL_SEARCH="false"

# JWT secret for isolated E2E - generated at runtime, never logged
# Override via E2E_JWT_SECRET env var if needed
E2E_JWT_SECRET="${E2E_JWT_SECRET:-e2e-test-secret-$(date +%s | sha256sum | head -c 32)}"

# CORS origins for isolated web (port 3001)
ISOLATED_CORS_ORIGINS="http://localhost:3000,http://localhost:3001"

# PID tracking for cleanup
API_PID=""
WEB_PID=""

cleanup() {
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

echo "=== ForgeX E2E Isolation Runner ==="
echo "Isolated API:  ${ISOLATED_API_URL}"
echo "Isolated Web:  ${ISOLATED_WEB_URL}"
echo "Redis DB:      2"
echo "Database:      ${BROWSER_DB_NAME} on ${BROWSER_DB_HOST}:${BROWSER_DB_PORT}"
echo ""

# Verify prerequisites
echo "[check] Verifying database connectivity..."
PGPASSWORD="${BROWSER_DB_PASSWORD}" psql -h "${BROWSER_DB_HOST}" -p "${BROWSER_DB_PORT}" -U "${BROWSER_DB_USER}" -d "${BROWSER_DB_NAME}" -c "SELECT 1;" >/dev/null
echo "[check] Database OK"

echo "[check] Verifying Redis DB 2..."
redis-cli -n 2 PING >/dev/null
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
echo "[verify] Checking isolated API configuration..."
HEALTH=$(curl -s "${ISOLATED_API_URL}/health/live")
echo "[verify] Health response: ${HEALTH}"

# Start isolated web (native next dev)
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
echo "[wait] Waiting for isolated web to be ready..."
for i in {1..60}; do
    if curl -sf "${ISOLATED_WEB_URL}" >/dev/null 2>&1; then
        echo "[wait] Isolated web is responding"
        break
    fi
    if ! kill -0 "${WEB_PID}" 2>/dev/null; then
        echo "[error] Web process died"
        exit 1
    fi
    sleep 2
done

if ! curl -sf "${ISOLATED_WEB_URL}" >/dev/null 2>&1; then
    echo "[error] Isolated web failed to start"
    exit 1
fi

# Run Playwright
echo ""
echo "[test] Running Playwright E2E tests against isolated stack..."
cd "${WEB_DIR}"

E2E_BASE_URL="${ISOLATED_WEB_URL}" \
E2E_API_BASE_URL="${ISOLATED_API_URL}" \
E2E_DATABASE_URL="postgresql://${BROWSER_DB_USER}:${BROWSER_DB_PASSWORD}@${BROWSER_DB_HOST}:${BROWSER_DB_PORT}/${BROWSER_DB_NAME}" \
pnpm test:e2e

TEST_EXIT_CODE=$?

echo ""
echo "=== E2E Isolation Test Complete ==="
echo "Exit code: ${TEST_EXIT_CODE}"
exit ${TEST_EXIT_CODE}