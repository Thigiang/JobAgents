# The web image: builds the React website into plain files, then serves them with Caddy, which also
# - gets and renews the HTTPS certificate automatically (Let's Encrypt),
# - passes /api/... requests on to the API container.

# Step 1: build the website (only this step has Node.js; the final image doesn't).
FROM node:22.12.0-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Step 2: the web server.
FROM caddy:2.8.4-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /src/dist /srv/www
