# L2 aggregator: static Go binary on distroless.
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM golang:1.23-alpine@sha256:383395b794dffa5b53012a212365d40c8e37109a626ca30d6151c8348d380b5f AS build
WORKDIR /src
COPY go.mod main.go ./
RUN CGO_ENABLED=0 go build -ldflags="-s -w" -o /aggregator .

FROM gcr.io/distroless/static-debian12@sha256:9c346e4be81b5ca7ff31a0d89eaeade58b0f95cfd3baed1f36083ddb47ca3160
COPY --from=build /aggregator /aggregator
# queries.yaml is provided at runtime via a ConfigMap mounted at /etc/aggregator/
EXPOSE 9000
USER 65532:65532
ENTRYPOINT ["/aggregator"]
