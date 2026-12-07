# 2F.2 tag server. Same slim base and pymodbus pin as plant-sim.
# FLEET.md 8 adds the fleet registry (fleet.py) and the protocol drivers (drivers/).
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM python:3.11-slim@sha256:b27df5841f3355e9473f9a516d38a6783b6c8dfeacaf2d14a240f443b368ddb6
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY tags.py fleet.py tagserver.py ./
COPY drivers/ ./drivers/
# Register maps, one YAML per vendor/model (drivers/regmap.py). REGMAP_DIR overrides the folder.
COPY regmaps/ ./regmaps/
EXPOSE 9300
CMD ["python", "-u", "tagserver.py"]
