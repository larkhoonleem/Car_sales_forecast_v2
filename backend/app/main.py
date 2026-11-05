"""FastAPI application entry point."""
import logging
from dotenv import load_dotenv
load_dotenv()  # populates os.environ from .env before anything else runs

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)

settings = get_settings()

app = FastAPI(
    title="Car Sales Forecast v2 Research API",
    description=(
        "Evidence-led Hyundai and Kia sales outlook research using analyst-report subagents."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
