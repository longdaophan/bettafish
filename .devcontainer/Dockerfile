# The upstream Python Bookworm devcontainer image may include a stale Yarn
# APT source whose signing key is missing. Dev Container Features run apt-get
# update after this Dockerfile is built, so the stale source would break
# docker-in-docker installation before the Codespace can start.
#
# BettaFish does not depend on Yarn. Remove only the Yarn repository source
# before Features are installed; this is a no-op when the base image is fixed.
FROM mcr.microsoft.com/devcontainers/python:1-3.11-bookworm

USER root

RUN set -eu; \
    for source_file in /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; do \
        [ -f "${source_file}" ] || continue; \
        if grep -q 'dl.yarnpkg.com/debian' "${source_file}"; then \
            if [ "${source_file}" = "/etc/apt/sources.list" ]; then \
                sed -i '\|dl.yarnpkg.com/debian|d' "${source_file}"; \
            else \
                rm -f "${source_file}"; \
            fi; \
        fi; \
    done

USER vscode
