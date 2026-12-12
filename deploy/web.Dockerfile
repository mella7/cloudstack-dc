# The public demo's front door: the built frontend plus Caddy, which serves it,
# gets the TLS certificate and passes /api/* to the API container.
# Build from the repo root: docker build -f deploy/web.Dockerfile .

# The build output is plain files, so it is built once on the runner's own
# platform and copied into every architecture of the final image.
FROM --platform=$BUILDPLATFORM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Same origin as the page, so the API needs no CORS and no second hostname.
ENV VITE_API_URL=/api
# Type checks and tests already passed in ci, and the tests reach into
# backend/, which is not in this build context. Only the bundle is needed.
RUN npx vite build

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
