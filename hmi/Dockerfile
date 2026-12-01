FROM python:3.12-slim

# Print logs immediately so `docker compose logs` shows them live.
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so code changes don't re-run pip.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Dashboard (TCP 8090) and heartbeat receiver (UDP 5092).
# The HMI is a client on 5091 and 5094, so those are not exposed.
EXPOSE 8090/tcp 5092/udp

CMD ["python", "app.py"]