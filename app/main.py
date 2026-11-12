import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .db import init_db
from .routers import analysis, farms, sensors

logging.basicConfig(level=settings.log_level)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if settings.device_api_key == "dev-device-key-change-me":
        logging.getLogger("agripilot").warning(
            "DEVICE_API_KEY يستخدم القيمة الافتراضية للتطوير — غيّره في .env قبل أي نشر.")
    yield


app = FastAPI(title="AgriPilot API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])


app.include_router(farms.router, prefix="/farms", tags=["farms"])
app.include_router(analysis.router, prefix="/farms", tags=["analysis"])
app.include_router(sensors.router, prefix="/sensors", tags=["sensors"])


@app.get("/health")
def health():
    return {"status": "ok", "version": app.version}
