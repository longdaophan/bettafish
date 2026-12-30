#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-${ROOT_DIR}/docker-compose.codespaces.yml}"
PROJECT_NAME="${COMPOSE_PROJECT_NAME:-bettafish}"

# Compose reads .env for interpolation, but the launcher also validates required
# values before invoking Compose. Import only variables not already supplied by
# Codespaces so account/repository secrets take precedence over a local .env.
load_local_env_fallbacks() {
    local line key value
    local env_file="${ROOT_DIR}/.env"
    [[ -f "${env_file}" ]] || return 0
    while IFS= read -r line || [[ -n "${line}" ]]; do
        [[ -z "${line}" || "${line}" =~ ^[[:space:]]*# ]] && continue
        [[ "${line}" == *=* ]] || continue
        key="${line%%=*}"
        value="${line#*=}"
        key="${key//[[:space:]]/}"
        [[ "${key}" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
        if [[ -z "${!key:-}" ]]; then
            export "${key}=${value}"
        fi
    done < "${env_file}"
}

load_local_env_fallbacks

compose() {
    docker compose --project-name "${PROJECT_NAME}" --project-directory "${ROOT_DIR}" -f "${COMPOSE_FILE}" "$@"
}

require_value() {
    local name="$1"
    if [[ -z "${!name:-}" ]]; then
        printf '[ERROR] Missing required environment variable: %s\n' "${name}" >&2
        printf 'Add it as a GitHub Codespaces secret, restart the Codespace, or set it in an ignored .env file.\n' >&2
        exit 2
    fi
}

require_runtime_secrets() {
    require_value DB_ROOT_PASSWORD
    require_value DB_PASSWORD
    require_value SEARXNG_SECRET
    if (( ${#SEARXNG_SECRET} < 32 )); then
        echo '[ERROR] SEARXNG_SECRET must contain at least 32 characters.' >&2
        exit 2
    fi
}

wait_for_http() {
    local label="$1" url="$2" timeout_seconds="${3:-600}"
    local started now
    started="$(date +%s)"
    printf 'Waiting for %-16s %s\n' "${label}" "${url}"
    while true; do
        if python - "${url}" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

with urllib.request.urlopen(sys.argv[1], timeout=4) as response:
    if response.status < 200 or response.status >= 400:
        raise SystemExit(1)
PY
        then
            printf '[READY] %s\n' "${label}"
            return 0
        fi
        now="$(date +%s)"
        if (( now - started >= timeout_seconds )); then
            printf '[ERROR] Timed out waiting for %s.\n' "${label}" >&2
            return 1
        fi
        sleep 3
    done
}

up() {
    require_runtime_secrets
    command -v docker >/dev/null 2>&1 || { echo '[ERROR] Docker CLI is unavailable.' >&2; exit 2; }
    docker compose version >/dev/null
    mkdir -p "${ROOT_DIR}/logs" "${ROOT_DIR}/final_reports" \
        "${ROOT_DIR}/insight_engine_streamlit_reports" \
        "${ROOT_DIR}/media_engine_streamlit_reports" \
        "${ROOT_DIR}/query_engine_streamlit_reports"

    echo '[1/6] Validating Docker Compose configuration...'
    compose config --quiet
    # searxng-config is a one-shot service. Force a fresh run on every "up"
    # so changed provider profiles and engine compatibility settings are
    # copied into the persistent settings volume before SearXNG starts.
    echo '[2/6] Refreshing persistent SearXNG configuration...'
    compose rm --stop --force searxng-config >/dev/null 2>&1 || true
    echo '[3/6] Building and starting BettaFish, MySQL and SearXNG...'
    compose up -d --build --force-recreate bettafish searxng
    echo '[4/6] Waiting for the application and SearXNG...'
    if ! wait_for_http 'BettaFish' 'http://127.0.0.1:5000/' 900; then
        compose logs --tail=120 bettafish mysql searxng searxng-config || true
        exit 1
    fi
    # A search-based readiness probe fans out to every enabled provider,
    # including the default-on social engines. The smoke test below checks
    # the JSON API and both social routes explicitly.
    if ! wait_for_http 'SearXNG HTTP' 'http://127.0.0.1:8888/' 300; then
        compose logs --tail=120 bettafish mysql searxng searxng-config || true
        exit 1
    fi
    echo '[5/6] Verifying the loaded SearXNG engine patches...'
    compose exec -T searxng /usr/local/searxng/.venv/bin/python -c '
from searx.engines import baidu, sogou
sogou_names = set(sogou.response.__code__.co_names)
if "next_request" in sogou_names:
    raise SystemExit("Sogou is still executing the stale next_request implementation")
if "SearxEngineAccessDeniedException" not in sogou_names:
    raise SystemExit("Sogou empty-response handling patch is not loaded")
baidu_names = set(baidu.response.__code__.co_names)
if not {"JSONDecodeError", "SearxEngineCaptchaException"}.issubset(baidu_names):
    raise SystemExit("Baidu CAPTCHA handling patch is not loaded")
print("[PASS] Sogou empty-response and Baidu CAPTCHA compatibility patches are loaded")
'
    echo '[6/6] Running end-to-end deployment smoke tests...'
    compose exec -T bettafish python scripts/smoke_test_codespaces.py
    echo
    echo 'BettaFish deployment is ready.'
    echo 'Open the Codespaces Ports tab: 5000 (BettaFish), 8888 (SearXNG), 8501-8503 (agent UIs).'
    echo 'Keep these ports Private unless you have added authentication and reviewed exposure.'
}

test_stack() {
    compose exec -T bettafish python scripts/smoke_test_codespaces.py
}

usage() {
    cat <<'EOF'
Usage: ./scripts/searxng.sh [up|test|status|logs|down|destroy|config]

  up       Build, start and test the complete Codespaces stack (default)
  test     Run app, MySQL, SearXNG and social-engine integration checks
  status   Show container status
  logs     Follow logs from all services
  down     Stop containers but preserve database, settings and report volumes
  destroy  Stop containers AND permanently delete all named volumes
  config   Validate the resolved Docker Compose configuration
EOF
}

case "${1:-up}" in
    up) up ;;
    test) test_stack ;;
    status) compose ps ;;
    logs) compose logs -f --tail=150 ;;
    down) compose down ;;
    destroy)
        echo 'WARNING: this permanently deletes MySQL data, SearXNG configuration/cache and generated reports.' >&2
        read -r -p 'Type DELETE to continue: ' confirmation
        [[ "${confirmation}" == 'DELETE' ]] || { echo 'Cancelled.'; exit 1; }
        compose down --volumes --remove-orphans
        ;;
    config) compose config ;;
    -h|--help|help) usage ;;
    *) usage >&2; exit 2 ;;
esac
