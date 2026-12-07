# Build the static export, then serve it with nginx (which also proxies /api/ to the api gateway).
# 2E: the conf is now an envsubst TEMPLATE (official image mechanism) so the operator token from
# the visr-auth Secret reaches the role->token map without ever being baked into the image.
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM node:20-alpine@sha256:fb4cd12c85ee03686f6af5362a0b0d56d50c58a04632e6c0fb8363f609372293 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:alpine@sha256:8b1e78743a03dbb2c95171cc58639fef29abc8816598e27fb910ed2e621e589a
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/out /usr/share/nginx/html
EXPOSE 80 443
