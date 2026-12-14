import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .database import Base, engine
from .middleware import AuthRateLimit, SecurityHeaders
from .migrate import add_missing_columns
from .ai import pipeline
from .routers import analysis, auth, cases, dashboard, evidence, feedback, findings, reports

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="AI-Assisted Evidence Gap Finder")
app.add_middleware(AuthRateLimit)
app.add_middleware(SecurityHeaders)


@app.on_event("startup")
def on_startup() -> None:
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    added = add_missing_columns()  # additive only; existing records are never changed
    if added:
        logging.getLogger("egf").info("Upgraded the database schema: %s", ", ".join(added))
    reset = pipeline.reset_interrupted_jobs()
    if reset:
        logging.getLogger("egf").warning("Marked %d interrupted processing job(s) as failed.", reset)


@app.exception_handler(Exception)
async def unhandled(request, exc):
    logging.getLogger("egf").exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Internal server error."}, status_code=500)


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(cases.router)
app.include_router(evidence.router)
app.include_router(analysis.router)
app.include_router(findings.router)
app.include_router(feedback.router)
app.include_router(reports.router)

# Must stay last: serves the frontend pages from the site root.
app.mount("/", StaticFiles(directory=config.BASE_DIR / "frontend", html=True), name="frontend")
