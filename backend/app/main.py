"""
Decipher API -- FastAPI entry point.
"""

import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.dependencies.clients import init_clients
from app.routers.chat import router as chat_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize boto3 clients, retrieval system, etc.
    print("Initializing clients...")
    init_clients()
    print("Clients initialized. Server ready.")
    yield
    # Shutdown (cleanup if needed)


app = FastAPI(
    title="Decipher API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)


@app.get("/")
async def root():
    return {
        "service": "Decipher API",
        "version": "2.0.0",
        "endpoints": {
            "chat": "/api/chat/*",
        },
    }


@app.get("/api/health")
async def health():
    return {
        "success": True,
        "status": "healthy",
        "service": "Decipher API",
        "modules": {"chat": True},
    }
