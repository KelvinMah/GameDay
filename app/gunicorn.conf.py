"""Gunicorn settings.

One worker with threads: the game store and the chaos/health flags live in
process memory, so a single worker keeps behaviour consistent across requests.
Scale horizontally (more instances) rather than with more workers.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8080')}"
workers = 1
threads = int(os.environ.get("GUNICORN_THREADS", "8"))
timeout = 30
graceful_timeout = 10
keepalive = 5
accesslog = None  # the app writes its own structured access log
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()
