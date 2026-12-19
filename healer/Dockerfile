FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Pick up Debian security fixes newer than the base image.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# setuptools and wheel are only needed to build packages, not to run the app.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y setuptools wheel

COPY app.py healer.py kube.py ./

# gunicorn keeps a control socket in the home folder, so the user needs one.
RUN useradd --uid 10001 --create-home appuser
USER 10001

EXPOSE 8080

# One worker: cooldowns and the hourly limit live in memory and must be shared.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--worker-tmp-dir", "/dev/shm", "app:build_app()"]
