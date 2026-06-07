# --- build stage: compile the SvelteKit static SPA ---
FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
# VITE_API_BASE empty → same-origin; Caddy proxies /auth and /sync to the backend.
RUN npm run build

# --- serve stage: Caddy serves the static shell and reverse-proxies the API ---
FROM caddy:2-alpine
COPY --from=build /app/build /srv
COPY Caddyfile /etc/caddy/Caddyfile
