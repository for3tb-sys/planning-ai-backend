"""Access gate for the private CAD and search APIs. No secrets are returned."""
import os
import secrets
from starlette.responses import JSONResponse

PROTECTED = ("/smart-plan", "/ask")

def allowed_origins():
    return [v.strip().rstrip("/") for v in os.getenv(
        "MASAR_ALLOWED_ORIGINS", "http://127.0.0.1:8080,http://localhost:8080"
    ).split(",") if v.strip() and v.strip() != "*"]

async def protect_api(request, call_next):
    if request.method == "POST" and any(
        request.url.path == p or request.url.path.startswith(p + "/")
        for p in PROTECTED
    ):
        token = os.getenv("MASAR_ACCESS_TOKEN", "")
        if not token:
            return JSONResponse({"detail": "Private API is not configured"}, status_code=503)
        provided = request.headers.get("Authorization", "")
        if not secrets.compare_digest(provided.encode(), ("Bearer " + token).encode()):
            return JSONResponse({"detail": "Access denied"}, status_code=401)
    response = await call_next(request)
    if request.method=="POST":
        response.headers["Cache-Control"]="private, no-store"
    return response
