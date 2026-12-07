# plant-sim: stdlib Python + pymodbus (the ONE dep — the 2F PLC field wiring; the sim runs
# open-loop without it, so a stdlib-only rebuild still works if the wheel is unavailable).
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM python:3.11-slim@sha256:b27df5841f3355e9473f9a516d38a6783b6c8dfeacaf2d14a240f443b368ddb6
RUN pip install --no-cache-dir pymodbus==3.6.9
WORKDIR /app
COPY sim/main.py .
EXPOSE 9200
CMD ["python", "-u", "main.py"]
