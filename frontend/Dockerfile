# NEXUS AI web client: built with Vite, served by an unprivileged nginx that also
# reverse-proxies /api to the API container (one origin, so no CORS in production).
# Build context is the repository root (see docker-compose.yml) so the nginx config
# in infrastructure/ can be copied in.

FROM node:26-slim AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Empty = same origin (nginx proxies /api). Set only when the API lives on another origin.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY infrastructure/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY infrastructure/nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
