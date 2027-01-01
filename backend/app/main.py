from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import CORS_ALLOW_HEADERS, CORS_ALLOW_METHODS, get_settings, parse_allowed_origins
from app.core.tracing import instrument_app
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.expenses import router as expenses_router
from app.routes.folders import router as folders_router
from app.routes.notifications import router as notifications_router
from app.routes.release import router as release_router
from app.routes.runs import router as runs_router
from app.routes.uploads import router as uploads_router
from app.routes.ws_runs import router as ws_runs_router
from app.routes.visitor_activity import router as visitor_activity_router

app = FastAPI(title="AX Platform")

settings = get_settings()
origins = parse_allowed_origins(settings.allowed_origins)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=CORS_ALLOW_METHODS,
    allow_headers=CORS_ALLOW_HEADERS,
)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(expenses_router)
app.include_router(runs_router)
app.include_router(release_router)
app.include_router(folders_router)
app.include_router(notifications_router)
app.include_router(ws_runs_router)
app.include_router(uploads_router)
app.include_router(visitor_activity_router)

instrument_app(app)


@app.get("/health")
def health():
    return {"status": "ok"}
