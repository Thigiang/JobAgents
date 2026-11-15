# The backend image: the API, the worker and the daily fetcher all run from it (with different commands).
# Built on the server from the project folder:  docker compose -f docker-compose.prod.yml build
FROM python:3.12-slim-bookworm

# The worker starts the PDF sandbox through the server's Docker, so it needs the docker command (only the
# command-line tool, copied from Docker's official image; not a second Docker engine).
COPY --from=docker:27.5.1-cli /usr/local/bin/docker /usr/local/bin/docker

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# The shared engine and prompts (the CLI's own code), then the backend. Secrets are never copied in: settings
# come from the server's .env file at run time (see .dockerignore).
COPY jobagent/ jobagent/
COPY prompts/ prompts/
COPY config.toml ./
COPY backend/ backend/

# Run as an ordinary user, not root.
RUN useradd --uid 10001 --create-home app
USER app
WORKDIR /srv/app/backend
EXPOSE 8000
