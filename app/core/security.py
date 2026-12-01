import hmac
import os
from typing import List
from fastapi import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from app.config.settings import settings
from app.core.observability import log_tracker

# Paths & filenames blocked from arbitrary workspace read/write via diff endpoints
SENSITIVE_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
}
SENSITIVE_EXTENSIONS = (".pem", ".key", ".p12")
SENSITIVE_DIR_SEGMENTS = {".git", "credentials"}

PUBLIC_AUTH_PATHS = {
    "/",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/api/observability/health",
}


def get_allowed_workspace_roots() -> List[str]:
    """Return canonical directory roots permitted for workspace file inspection and diffing."""
    roots = [os.path.realpath(os.getcwd())]

    try:
        from app.routes.upload_repo import load_active_repo, load_repos

        active = load_active_repo()
        if active and active.get("path") and os.path.isdir(active["path"]):
            roots.append(os.path.realpath(active["path"]))

        repos = load_repos()
        for repo_path in repos.values():
            if repo_path and os.path.isdir(repo_path):
                roots.append(os.path.realpath(repo_path))
    except Exception:
        pass

    # Deduplicate preserving order
    unique_roots: List[str] = []
    for r in roots:
        if r not in unique_roots:
            unique_roots.append(r)
    return unique_roots


def _is_within_root(target: str, root: str) -> bool:
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:
        return False


def _has_sensitive_path_component(target_path: str) -> bool:
    parts = [p for p in target_path.replace("\\", "/").split("/") if p]
    if any(part in SENSITIVE_DIR_SEGMENTS or part in SENSITIVE_FILENAMES for part in parts):
        return True
    basename = os.path.basename(target_path).lower()
    if basename.startswith(".env.") or basename.endswith(SENSITIVE_EXTENSIONS):
        return True
    return False


def resolve_safe_workspace_path(file_path: str) -> str:
    """Resolve file_path and confine it strictly within authorized workspace roots.

    Prevents path traversal (e.g. '../../etc/passwd') and access to secrets (.env, .git, keys).
    """
    if not file_path or not file_path.strip():
        raise HTTPException(status_code=400, detail="Target file path cannot be empty.")

    raw = file_path.strip()
    roots = get_allowed_workspace_roots()
    primary_root = roots[0]

    # Prefer active repo root when resolving relative paths
    if not os.path.isabs(raw):
        clean_rel = raw.lstrip("/")
        candidate_base = primary_root
        try:
            from app.routes.upload_repo import load_active_repo

            active = load_active_repo()
            if active and active.get("path") and os.path.isdir(active["path"]):
                candidate_base = os.path.realpath(active["path"])
        except Exception:
            pass
        candidate = os.path.join(candidate_base, clean_rel)
        if not os.path.exists(candidate) and candidate_base != primary_root:
            fallback_candidate = os.path.join(primary_root, clean_rel)
            if os.path.exists(fallback_candidate):
                candidate = fallback_candidate
        real_target = os.path.realpath(candidate)
    else:
        real_target = os.path.realpath(raw)

    if not any(_is_within_root(real_target, root) for root in roots):
        log_tracker.add_event(
            level="WARN",
            component="SECURITY",
            message=f"Blocked out-of-workspace path traversal attempt: {raw}",
            details={"requested_path": raw, "resolved_path": real_target},
        )
        raise HTTPException(
            status_code=403,
            detail="Access denied: Target file path must reside within an active workspace repository.",
        )

    if _has_sensitive_path_component(real_target):
        log_tracker.add_event(
            level="WARN",
            component="SECURITY",
            message=f"Blocked access to sensitive credential/git file: {os.path.basename(real_target)}",
            details={"requested_path": raw},
        )
        raise HTTPException(
            status_code=403,
            detail="Access denied: Sensitive configuration, credential, and git metadata files are protected.",
        )

    return real_target


def get_configured_api_key() -> str:
    """Resolve configured API key from env or settings (supports dynamic env updates)."""
    return (os.getenv("DEVPILOT_API_KEY") or settings.DEVPILOT_API_KEY or "").strip()


def verify_api_key_token(token: str, expected_key: str) -> bool:
    if not expected_key:
        return True
    if not token:
        return False
    return hmac.compare_digest(token.strip(), expected_key)


class ApiKeyAuthMiddleware(BaseHTTPMiddleware):
    """Optional API-key access control middleware.

    When DEVPILOT_API_KEY is configured, protects API routes via Bearer token or X-API-Key header.
    When unset, allows frictionless local development.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS" or request.url.path in PUBLIC_AUTH_PATHS:
            return await call_next(request)

        expected_key = get_configured_api_key()
        if not expected_key:
            return await call_next(request)

        provided = request.headers.get("X-API-Key", "")
        if not provided:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.lower().startswith("bearer "):
                provided = auth_header[7:]

        if not verify_api_key_token(provided, expected_key):
            log_tracker.add_event(
                level="WARN",
                component="SECURITY",
                message=f"Unauthorized API request rejected on {request.method} {request.url.path}",
                details={"path": request.url.path, "method": request.method},
            )
            return JSONResponse(
                status_code=401,
                content={"error": "Unauthorized: Valid X-API-Key or Bearer token required."},
            )

        return await call_next(request)
