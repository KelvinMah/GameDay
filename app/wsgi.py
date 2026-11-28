"""WSGI entrypoint for gunicorn: ``gunicorn wsgi:app``."""

from gameday import create_app

app = create_app()

if __name__ == "__main__":  # local dev: python wsgi.py
    app.run(host="0.0.0.0", port=8080)
