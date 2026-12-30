#!/usr/bin/env sh
set -eu

: "${SEARXNG_SECRET:?SEARXNG_SECRET must be supplied through a Codespaces secret or .env}"

SETTINGS_DIR="${SEARXNG_SETTINGS_DIR:-/etc/searxng}"
SETTINGS_FILE="${SETTINGS_DIR}/settings.yml"
DEFAULTS_FILE="${SEARXNG_DEFAULT_SETTINGS_PATH:-/usr/local/searxng/searx/settings.yml}"
TEMPLATE_FILE="${SEARXNG_TEMPLATE_PATH:-/usr/local/searxng/settings.template.yml}"
PROFILE_FILE="/opt/bettafish/searxng/opportunity-engine-profile.yml"
CONFIG_SCRIPT="/opt/bettafish/scripts/configure_searxng_container.py"

mkdir -p "${SETTINGS_DIR}"
if [ ! -s "${SETTINGS_FILE}" ]; then
    if [ ! -s "${TEMPLATE_FILE}" ]; then
        echo "Missing SearXNG settings template: ${TEMPLATE_FILE}" >&2
        exit 1
    fi
    cp "${TEMPLATE_FILE}" "${SETTINGS_FILE}"
fi

for required in "${DEFAULTS_FILE}" "${PROFILE_FILE}" "${CONFIG_SCRIPT}"; do
    if [ ! -s "${required}" ]; then
        echo "Required SearXNG deployment file is missing: ${required}" >&2
        exit 1
    fi
done

export PYTHONPATH="/opt/bettafish${PYTHONPATH:+:${PYTHONPATH}}"
PYTHON="/usr/local/searxng/.venv/bin/python"
if [ ! -x "${PYTHON}" ]; then
    echo "Could not find the Python interpreter in the official SearXNG image: ${PYTHON}" >&2
    exit 1
fi

"${PYTHON}" "${CONFIG_SCRIPT}" \
    --settings "${SETTINGS_FILE}" \
    --defaults "${DEFAULTS_FILE}" \
    --profile "${PROFILE_FILE}" \
    --engine-config "${SETTINGS_DIR}/searxng-engine-config.json" \
    --bridge-port "${BETTAFISH_SOCIAL_BRIDGE_PORT:-8766}"

# The official image runs as the searxng account (UID/GID 977). Ensure both
# settings.yml and the shared engine JSON can be read by that account.
SEARXNG_UID="$(id -u searxng)"
SEARXNG_GID="$(id -g searxng)"
chown -R "${SEARXNG_UID}:${SEARXNG_GID}" "${SETTINGS_DIR}"
