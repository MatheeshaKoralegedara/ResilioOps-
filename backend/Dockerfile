FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Pick up Debian security fixes newer than the base image.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
# setuptools and wheel are only needed to build packages, not to run the app.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y setuptools wheel

COPY app.py .

# gunicorn keeps a control socket in the home folder, so the user needs one.
RUN useradd --uid 10001 --create-home appuser
USER 10001

EXPOSE 5000

# One worker keeps the Prometheus counters in a single process. Scale with replicas.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "8", "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-", "app:app"]
