"""
Decipher API -- FastAPI entry point.
"""

import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.dependencies.clients import init_clients
from app.routers.chat import router as chat_router
from app.routers.conversations import router as conversations_router
from app.routers.analysis import router as analysis_router
from app.routers.documents import router as documents_router
from app.routers.decfinder import router as decfinder_router
from app.routers.mel import router as mel_router

_DEFAULT_ORIGINS = "https://d1hwm54siqkb6u.cloudfront.net,http://localhost:3000,http://localhost:5173"
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", _DEFAULT_ORIGINS).split(",")
    if o.strip()
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Initializing clients...")
    init_clients()
    print("Clients initialized. Server ready.")
    yield


limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])

app = FastAPI(
    title="Decipher API",
    version="2.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

app.include_router(chat_router)
app.include_router(conversations_router)
app.include_router(analysis_router)
app.include_router(documents_router)
app.include_router(decfinder_router)
app.include_router(mel_router)


@app.get("/")
async def root():
    return {
        "service": "Decipher API",
        "version": "2.0.0",
        "endpoints": {
            "chat": "/api/chat/*",
            "mel": "/api/mel/*",
        },
    }


@app.get("/api/health")
async def health():
    return {
        "success": True,
        "status": "healthy",
        "service": "Decipher API",
        "modules": {
            "chat": True,
            "conversations": True,
            "analysis": True,
            "decfinder": True,
            "mel": True,
        },
    }
