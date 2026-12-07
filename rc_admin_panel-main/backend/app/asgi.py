"""ASGI entry point. Run with a SINGLE worker (long-poll waiters and WS clients live in memory):

    uvicorn app.asgi:app --host 0.0.0.0 --port 8000 --workers 1
"""
from .main import create_app

app = create_app()
