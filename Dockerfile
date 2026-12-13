# The app image. Never published (ADR-0009). Build: docker compose build
# Base images are pinned by version and digest. Keep the uv version in step with CI.

FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /bin/uv
# The Python of this image, so the environment works in the final stage
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /app
# The dependencies first, so that a change in src/ does not download them again
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
# The package metadata names it, so the build of the app needs it
COPY LICENSE ./
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
ENV PYTHONDONTWRITEBYTECODE=1 \
    PATH=/app/.venv/bin:$PATH
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
# Only the installed app and the default settings. Secrets and config/local/ are
# mounted at run time, never copied (see .dockerignore)
COPY --from=build /app/.venv /app/.venv
COPY config ./config
USER 10001:10001
ENTRYPOINT ["agentic-investment-research"]
CMD ["health"]
