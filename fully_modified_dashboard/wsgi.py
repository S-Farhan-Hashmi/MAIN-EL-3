"""Gunicorn WSGI entrypoint. Database initialization is done by deployment_init.py."""
from production_app import create_app
app = create_app()
