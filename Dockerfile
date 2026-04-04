FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /app

# Copy dependency files first for layer caching
COPY pyproject.toml uv.lock* ./

# Install dependencies (no dev extras)
RUN uv sync --no-dev --frozen

# Copy application code
COPY pr_helper/ ./pr_helper/

# Volume for SQLite database persistence
VOLUME ["/data"]

ENV PR_HELPER_DB_PATH=/data/pr_helper.db

EXPOSE 8000

ENTRYPOINT ["uv", "run", "pr-helper"]
CMD ["--config", "/config/config.yaml"]
