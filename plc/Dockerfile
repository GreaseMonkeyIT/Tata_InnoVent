# OpenPLC v3 runtime (IEC 61131-3) — real Modbus TCP slave on :502, web UI on :8080.
# Build is source-based (their install.sh) and SLOW (~10-15 min, once); runtime is light.
# BOX-VERIFY (LOG-033): this image + the headless program upload in entrypoint.sh are the
# unproven steps of 2F — prove them early; until then the sim runs open-loop by design.
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM debian:bookworm@sha256:30482e873082e906a4908c10529180aefb6f77620aea7404b909829fadc5d168
RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl sudo build-essential pkg-config autoconf automake libtool \
        python3 python3-pip sqlite3 cmake bison flex ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 https://github.com/thiagoralves/OpenPLC_v3.git /OpenPLC_v3
WORKDIR /OpenPLC_v3
RUN ./install.sh docker
# LOG-077: the REST API (HTTPS, port 8443) is off. rest-off.sh gives the reason and checks the edit.
# On the box, deploy/openplc-rollout.sh builds these steps on top of the running image instead (no source build).
COPY rest-off.sh /rest-off.sh
RUN sh /rest-off.sh
COPY program.st /program.st
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
EXPOSE 502 8080
ENTRYPOINT ["/entrypoint.sh"]
