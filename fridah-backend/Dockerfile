FROM python:3.14.6-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p logs media staticfiles

RUN python manage.py collectstatic --noinput || true

# Run as an ordinary user, not root: if the app is ever compromised the attacker does not get root in the container.
# The writable folders are created above and handed over here so the named volumes inherit this ownership.
RUN useradd --system --uid 10001 --home /app --shell /usr/sbin/nologin fridah \
    && chown -R fridah:fridah /app/logs /app/media /app/staticfiles
USER fridah

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "60"]
