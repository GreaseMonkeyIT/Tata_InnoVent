# 2H virtual PLC runtime (FLEET.md section 6). Same slim base and pymodbus pin as plant-sim.
# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM python:3.11-slim@sha256:b27df5841f3355e9473f9a516d38a6783b6c8dfeacaf2d14a240f443b368ddb6
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY st/ ./st/
COPY tasks/ ./tasks/
# 102 = S7comm (siemens-s7-1200), 502 = Modbus TCP SCADA port, 5020 = field port, 8080 = control HTTP
EXPOSE 102 502 5020 8080
CMD ["python", "-u", "main.py"]
