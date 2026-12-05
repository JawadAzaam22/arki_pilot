import logging
import mimetypes
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import init_db
from .routers import analysis, farms, ml, sensors

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")

logging.basicConfig(level=settings.log_level)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    if settings.app_env == "production" and "dev-device-key-change-me" in (settings.device_api_key, settings.admin_api_key):
        raise RuntimeError("APP_ENV=production but DEVICE_API_KEY/ADMIN_API_KEY still uses the development default.")
    if settings.device_api_key == "dev-device-key-change-me":
        logging.getLogger("agripilot").warning(
            "DEVICE_API_KEY يستخدم القيمة الافتراضية للتطوير — غيّره في .env قبل أي نشر.")
    yield


app = FastAPI(title="AgriPilot API", version="0.9.1", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])


app.include_router(farms.router, prefix="/farms", tags=["farms"])
app.include_router(analysis.router, prefix="/farms", tags=["analysis"])
app.include_router(sensors.router, prefix="/sensors", tags=["sensors"])
app.include_router(ml.router, prefix="/ml", tags=["ml"])


@app.get("/health")
def health():
    return {"status": "ok", "version": app.version}


_WEB = Path(__file__).resolve().parents[1] / "web" / "dist"
if _WEB.is_dir():
    app.mount("/", StaticFiles(directory=_WEB, html=True), name="web")
