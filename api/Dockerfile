# Base images are pinned by digest (audit X-2, 2026-12-05): the digest of the image that forge's
# last build used. A rebuild then gets the same base. Change a pin on purpose, after a test.
FROM python:3.12-slim@sha256:a39549e211a16149edf74e5fdc9ef03a6767e46cd987c5048b6659b6c9904c94
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# main.py imports security.py (2E gate and audit ledger), fleet.py (2H), integrity.py (SCENARIOS.md 5.2),
# metrics.py (LOG-088), incident.py (LOG-092), and narrator.py, advice.py, agent.py (LOG-093). A module
# missing here crashes the pod at import (forge, 2026-09-26: "No module named 'advice'").
COPY main.py security.py fleet.py integrity.py metrics.py incident.py narrator.py advice.py agent.py drift.py ./
EXPOSE 8088
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8088"]
