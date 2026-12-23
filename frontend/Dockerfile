# Production image: the built web app served by nginx, which also proxies /api to the API
# so the browser talks to one origin (cookies stay same-site; no CORS needed).

FROM node:24-slim AS build
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine
COPY deploy/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /build/dist /usr/share/nginx/html
# The API's address inside the deployment network
ENV API_UPSTREAM=api:8000 \
    NGINX_ENVSUBST_FILTER=^API_
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO /dev/null http://127.0.0.1:8080/healthz || exit 1
