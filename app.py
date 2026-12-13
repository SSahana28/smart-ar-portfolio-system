"""Flask application for Smart AR-Based Interactive Business Card & Professional Portfolio System."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import time
import uuid
from typing import Any
from urllib.parse import urlparse

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    render_template,
    request,
    send_from_directory,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from backend.db import (
    BASE_DIR,
    generate_next_card_id,
    get_admin_emails,
    get_connection,
    get_db_path,
    init_db,
    insert_returning_id,
    serialize_card,
    using_postgres,
    utc_now_iso,
)
from backend.qr_utils import (
    THEME_PALETTES,
    generate_printable_card_bytes,
    generate_qr_bytes,
    generate_vcard,
)

UPLOAD_DIR = (
    "/tmp/smart_ar_uploads"
    if os.environ.get("VERCEL")
    else os.path.join(BASE_DIR, "static", "uploads")
)
ALLOWED_IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "gif"}
ALLOWED_VIDEO_EXTS = {"mp4", "webm"}
ALLOWED_DOC_EXTS = {"pdf"}
ALLOWED_TEMPLATES = set(THEME_PALETTES.keys())
ALLOWED_MODELS = {"polyhedron", "torus", "cube", "dna"}
VALID_EVENT_TYPES = {
    "scan",
    "view",
    "click_profile",
    "click_skills",
    "click_projects",
    "click_resume",
    "click_phone",
    "click_email",
    "click_website",
    "click_location",
    "click_linkedin",
    "click_github",
    "click_instagram",
    "click_vcard",
    "click_video",
    "click_portfolio",
    "unlock_success",
    "unlock_failed",
}
VALID_SOURCES = {"ar_camera", "qr", "manual_id", "direct", "offline_cache", "vuforia_android"}


def _load_or_create_secret_key() -> str:
    """Load SECRET_KEY from environment or persist a generated key locally."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_dir = "/tmp" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "data")
    key_path = os.path.join(key_dir, ".secret_key")
    os.makedirs(os.path.dirname(key_path), exist_ok=True)
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = _load_or_create_secret_key()
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400

os.makedirs(UPLOAD_DIR, exist_ok=True)
init_db()
_pg_initialized = using_postgres()
_USER_UNSET = object()


@app.before_request
def ensure_db_ready() -> None:
    """Ensure SQLite or PostgreSQL schema and seed data exist (skipping static assets)."""
    global _pg_initialized
    g._cached_user = _USER_UNSET
    if request.path.startswith("/static/"):
        return
    if using_postgres():
        if not _pg_initialized:
            init_db()
            _pg_initialized = True
    elif not os.path.exists(get_db_path()):
        init_db()


@app.after_request
def apply_security_headers(response: Response) -> Response:
    """Attach standard browser security and static cache headers to every response."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self)")
    if request.path.startswith("/static/") and response.status_code == 200:
        response.headers.setdefault(
            "Cache-Control", "public, max-age=86400, stale-while-revalidate=604800"
        )
    return response


def _sanitize_url(raw: str | None, allow_local: bool = False) -> str:
    """Allow only safe http/https URLs (and optionally local upload paths / image data URIs)."""
    val = (raw or "").strip()
    if not val:
        return ""
    if allow_local and (
        val.startswith("/static/")
        or val.startswith("/media/")
        or re.match(r"^data:image/(png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$", val)
    ):
        return val
    parsed = urlparse(val)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return val
    if not parsed.scheme and "." in val and not val.lower().startswith("javascript:"):
        return f"https://{val}"
    return ""


def _sanitize_skills(raw: Any) -> list[str]:
    """Normalize comma-separated string or list of skill names."""
    if isinstance(raw, str):
        items = [s.strip() for s in raw.split(",")]
    elif isinstance(raw, list):
        items = [str(s).strip() for s in raw]
    else:
        return []
    seen: list[str] = []
    for item in items:
        clean = item[:40]
        if clean and clean not in seen:
            seen.append(clean)
        if len(seen) >= 16:
            break
    return seen


def _sanitize_portfolio(items: Any) -> list[dict[str, str]]:
    """Validate and normalize portfolio project entries."""
    if not isinstance(items, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in items[:8]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:80]
        if not title:
            continue
        cleaned.append(
            {
                "title": title,
                "description": str(item.get("description") or "").strip()[:240],
                "tech": str(item.get("tech") or "").strip()[:80],
                "url": _sanitize_url(item.get("url")),
            }
        )
    return cleaned


def _current_user() -> dict[str, Any] | None:
    """Return the authenticated user dict (memoized per request on flask.g), or None."""
    cached = getattr(g, "_cached_user", _USER_UNSET)
    if cached is not _USER_UNSET:
        return cached  # type: ignore[return-value]

    user_id = session.get("user_id")
    user_email = session.get("user_email")
    if not user_id:
        g._cached_user = None
        return None
    with get_connection() as conn:
        if user_email:
            row = conn.execute(
                "SELECT id, name, email, role, created_at FROM users WHERE id = ? AND email = ?",
                (user_id, user_email),
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT id, name, email, role, created_at FROM users WHERE email = ?",
                    (user_email,),
                ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, name, email, role, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
    if not row:
        session.pop("user_id", None)
        session.pop("user_email", None)
        g._cached_user = None
        return None
    user_dict = dict(row)
    g._cached_user = user_dict
    return user_dict


def _require_admin() -> tuple[dict[str, Any] | None, tuple[Response, int] | None]:
    """Enforce Developer / Admin role for administrative APIs."""
    user = _current_user()
    if not user:
        return None, (jsonify({"error": "Authentication required."}), 401)
    if user.get("role") != "admin":
        return None, (jsonify({"error": "Developer / Admin role required."}), 403)
    return user, None


def _get_card_row_or_404(card_id: str) -> Any:
    """Fetch raw card row by case-insensitive card_id or abort with 404."""
    normalized = card_id.strip().upper()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM cards WHERE UPPER(card_id) = ?", (normalized,)).fetchone()
    if row is None:
        abort(404, description=f"Card '{normalized}' not found.")
    return row


def _can_access_card(row: Any) -> bool:
    """Return True if card is unlocked, owned by viewer, or has no PIN."""
    pass_hash = row["passcode_hash"] if "passcode_hash" in row.keys() else ""
    if not pass_hash:
        return True
    user_id = session.get("user_id")
    if user_id and user_id == row["user_id"]:
        return True
    unlocked = session.get("unlocked_cards") or []
    return row["card_id"].upper() in unlocked


def _serialize_for_viewer(row: Any) -> dict[str, Any]:
    """Serialize card with private contact/portfolio fields hidden when locked."""
    return serialize_card(row, include_private=_can_access_card(row))  # type: ignore[return-value]


def _record_event(card_id: str, event_type: str, source: str = "direct") -> None:
    """Persist an analytics event if valid."""
    ev = event_type if event_type in VALID_EVENT_TYPES else "view"
    src = source if source in VALID_SOURCES else "direct"
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO analytics_events (card_id, event_type, source, created_at) VALUES (?, ?, ?, ?)",
            (card_id.upper(), ev, src, utc_now_iso()),
        )
        conn.commit()


def _card_target_url(card_id: str) -> str:
    """Build the canonical QR target URL for a card."""
    base = request.host_url.rstrip("/")
    return f"{base}/card/{card_id.upper()}?src=qr"


# ---------------------------------------------------------------------------
# Web Page Routes
# ---------------------------------------------------------------------------


@app.context_processor
def inject_current_user() -> dict[str, Any]:
    """Expose active individual account metadata to all templates."""
    return {"current_user": _current_user()}


@app.route("/")
def index_page() -> str:
    """Render the entrance sign-in gate and Phase-I Portfolio Hub."""
    return render_template("index.html")


@app.route("/account")
def account_page() -> str:
    """Render individual profile sign-in, registration, and switcher."""
    return render_template("account.html")


@app.route("/scanner")
def scanner_page() -> str:
    """Render the WebAR camera scanner and 3D AR Portfolio Layer."""
    return render_template("scanner.html")


@app.route("/studio")
def studio_page() -> str:
    """Render the card owner builder (Profile, Skills, Projects, Resume, 3D Asset) & Analytics."""
    return render_template("studio.html")


@app.route("/blueprint")
def blueprint_page() -> str:
    """Render the System Architecture, 8 Modules, FR/NFR/PT Matrix & Unity C# Bridge."""
    cs_path = os.path.join(BASE_DIR, "unity_phase2", "ARPortfolioClient.cs")
    unity_cs = ""
    if os.path.exists(cs_path):
        with open(cs_path, "r", encoding="utf-8") as fh:
            unity_cs = fh.read()
    return render_template("blueprint.html", unity_cs=unity_cs)


@app.route("/admin")
def admin_page() -> tuple[str, int] | str:
    """Render the Developer / Admin portal (enforcing RBAC)."""
    user = _current_user()
    if not user or user.get("role") != "admin":
        return render_template("admin.html", forbidden=True), (403 if user else 401)
    return render_template("admin.html", forbidden=False)


@app.route("/card/<card_id>")
def card_viewer_page(card_id: str) -> str:
    """Render the interactive 3D AR Portfolio Layer with virtual category buttons."""
    normalized = card_id.strip().upper()
    src = request.args.get("src", "direct")
    ev = "scan" if src in {"qr", "ar_camera"} else "view"
    clean_src = src if src in VALID_SOURCES else "direct"
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM cards WHERE UPPER(card_id) = ?", (normalized,)).fetchone()
        if row is None:
            abort(404, description=f"Card '{normalized}' not found.")
        card = _serialize_for_viewer(row)
        conn.execute(
            "INSERT INTO analytics_events (card_id, event_type, source, created_at) VALUES (?, ?, ?, ?)",
            (card["card_id"].upper(), ev, clean_src, utc_now_iso()),
        )
    return render_template("card.html", card=card)


@app.route("/health")
def health_check() -> Response:
    """Health check endpoint."""
    return jsonify({"status": "ok", "service": "smart-ar-portfolio-system", "time": utc_now_iso()})


@app.route("/robots.txt")
def robots_txt() -> Response:
    """Serve robots.txt."""
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\n", mimetype="text/plain")


# ---------------------------------------------------------------------------
# Authentication API
# ---------------------------------------------------------------------------


@app.route("/api/auth/me", methods=["GET"])
def api_auth_me() -> Response:
    """Return current session user or null."""
    return jsonify({"user": _current_user()})


@app.route("/api/auth/register", methods=["POST"])
def api_auth_register() -> tuple[Response, int] | Response:
    """Register a new individual owner profile."""
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()[:80]
    email = str(data.get("email") or "").strip().lower()[:120]
    password = str(data.get("password") or "")

    if not name or not email or "@" not in email:
        return jsonify({"error": "Valid name and email are required."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    role = "admin" if email in get_admin_emails() else "user"
    with get_connection() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return jsonify({"error": "An account with this email already exists."}), 409
        user_id = insert_returning_id(
            conn,
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, email, generate_password_hash(password), role, utc_now_iso()),
        )
        conn.commit()

    session.pop("unlocked_cards", None)
    session["user_id"] = user_id
    session["user_email"] = email
    return jsonify({"user": {"id": user_id, "name": name, "email": email, "role": role}}), 201


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login() -> tuple[Response, int] | Response:
    """Sign in an individual owner."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    session.pop("unlocked_cards", None)
    session["user_id"] = row["id"]
    session["user_email"] = row["email"]
    role = row["role"] if "role" in row.keys() else "user"
    return jsonify({"user": {"id": row["id"], "name": row["name"], "email": row["email"], "role": role}})


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout() -> Response:
    """Sign out active user."""
    session.pop("user_id", None)
    session.pop("user_email", None)
    session.pop("unlocked_cards", None)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Cards CRUD, Lookup & Security Pass API
# ---------------------------------------------------------------------------


@app.route("/api/cards", methods=["GET"])
def api_list_cards() -> Response:
    """List public showcase cards, or cards owned by the authenticated user if ?mine=1."""
    mine = request.args.get("mine") == "1"
    user = _current_user()

    with get_connection() as conn:
        if mine:
            if not user:
                return jsonify({"cards": []})
            rows = conn.execute(
                "SELECT * FROM cards WHERE user_id = ? ORDER BY updated_at DESC",
                (user["id"],),
            ).fetchall()
            cards = [serialize_card(r, include_private=True) for r in rows]
        else:
            rows = conn.execute(
                "SELECT * FROM cards WHERE is_public = 1 ORDER BY id ASC"
            ).fetchall()
            cards = [_serialize_for_viewer(r) for r in rows]

    return jsonify({"cards": cards})


@app.route("/api/cards/lookup", methods=["GET"])
def api_lookup_card() -> tuple[Response, int] | Response:
    """Resolve a scanned QR URL or typed Card ID to a card."""
    raw = (request.args.get("q") or "").strip()
    if not raw:
        return jsonify({"error": "Query parameter 'q' is required."}), 400

    match = re.search(r"(?:^|/card/)([A-Za-z0-9_-]{3,20})(?:[/?#]|$)", raw)
    candidate = match.group(1).upper() if match else raw.upper()

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM cards WHERE UPPER(card_id) = ?", (candidate,)).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT * FROM cards WHERE LOWER(name) LIKE ? AND is_public = 1 LIMIT 1",
                (f"%{raw.lower()}%",),
            ).fetchone()

    if row is None:
        return jsonify({"error": f"No AR card found matching '{raw}'."}), 404

    return jsonify({"card": _serialize_for_viewer(row)})


@app.route("/api/cards/<card_id>", methods=["GET"])
def api_get_card(card_id: str) -> Response:
    """Return JSON metadata for a card (private fields masked when PIN-locked)."""
    row = _get_card_row_or_404(card_id)
    return jsonify({"card": _serialize_for_viewer(row)})


@app.route("/api/cards/<card_id>/unlock", methods=["POST"])
def api_unlock_card(card_id: str) -> tuple[Response, int] | Response:
    """Verify the card's security PIN and unlock private fields for this session."""
    row = _get_card_row_or_404(card_id)
    pass_hash = row["passcode_hash"] if "passcode_hash" in row.keys() else ""
    cid = row["card_id"].upper()

    if not pass_hash:
        return jsonify({"card": serialize_card(row, include_private=True)})

    attempts = session.get("unlock_attempts") or {}
    entry = attempts.get(cid, {"count": 0, "until": 0})
    now_ts = int(time.time())
    if entry.get("until", 0) > now_ts:
        wait_sec = entry["until"] - now_ts
        return jsonify({"error": f"Too many wrong attempts. Try again in {wait_sec}s."}), 429

    data = request.get_json(silent=True) or {}
    passcode = str(data.get("passcode") or "").strip()
    source = str(data.get("source") or "direct")

    if not passcode or not check_password_hash(pass_hash, passcode):
        count = int(entry.get("count", 0)) + 1
        until = now_ts + 60 if count >= 5 else 0
        attempts[cid] = {"count": 0 if count >= 5 else count, "until": until}
        session["unlock_attempts"] = attempts
        _record_event(cid, "unlock_failed", source)
        return jsonify({"error": "Invalid security PIN."}), 401

    attempts.pop(cid, None)
    session["unlock_attempts"] = attempts
    unlocked = list(session.get("unlocked_cards") or [])
    if cid not in unlocked:
        unlocked.append(cid)
    session["unlocked_cards"] = unlocked
    _record_event(cid, "unlock_success", source)
    return jsonify({"card": serialize_card(row, include_private=True)})


@app.route("/api/cards", methods=["POST"])
def api_create_card() -> tuple[Response, int] | Response:
    """Create a new dynamic AR business card and portfolio for the signed-in owner."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Please sign in or register first to create a card."}), 401

    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()[:80]
    if not name:
        return jsonify({"error": "Full name is required."}), 400

    template = str(data.get("template") or "cyber-dark")
    if template not in ALLOWED_TEMPLATES:
        template = "cyber-dark"

    model_preset = str(data.get("model_preset") or "polyhedron")
    if model_preset not in ALLOWED_MODELS:
        model_preset = "polyhedron"

    require_passcode = bool(data.get("require_passcode", True))
    raw_passcode = str(data.get("passcode") or "").strip()
    if require_passcode:
        if len(raw_passcode) < 4:
            return jsonify({"error": "Security PIN must be at least 4 characters."}), 400
        passcode_hash = generate_password_hash(raw_passcode)
    else:
        passcode_hash = ""

    now = utc_now_iso()
    with get_connection() as conn:
        card_id = generate_next_card_id(conn)
        conn.execute(
            """
            INSERT INTO cards (
                card_id, user_id, name, designation, company, phone, email,
                website, location, linkedin, github, instagram, bio,
                skills_json, resume_url, resume_summary, avatar_url, video_url,
                model_preset, portfolio_json, template, is_public,
                passcode_hash, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                card_id,
                user["id"],
                name,
                str(data.get("designation") or "").strip()[:80],
                str(data.get("company") or "").strip()[:80],
                str(data.get("phone") or "").strip()[:40],
                str(data.get("email") or "").strip()[:120],
                _sanitize_url(data.get("website")),
                str(data.get("location") or "").strip()[:120],
                _sanitize_url(data.get("linkedin")),
                _sanitize_url(data.get("github")),
                _sanitize_url(data.get("instagram")),
                str(data.get("bio") or "").strip()[:400],
                json.dumps(_sanitize_skills(data.get("skills"))),
                _sanitize_url(data.get("resume_url"), allow_local=True),
                str(data.get("resume_summary") or "").strip()[:500],
                _sanitize_url(data.get("avatar_url"), allow_local=True),
                _sanitize_url(data.get("video_url"), allow_local=True),
                model_preset,
                json.dumps(_sanitize_portfolio(data.get("portfolio"))),
                template,
                1 if data.get("is_public", True) else 0,
                passcode_hash,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM cards WHERE card_id = ?", (card_id,)).fetchone()

    return jsonify({"card": serialize_card(row)}), 201


@app.route("/api/cards/<card_id>", methods=["PUT"])
def api_update_card(card_id: str) -> tuple[Response, int] | Response:
    """Update an existing card owned by the signed-in user."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Authentication required."}), 401

    raw_row = _get_card_row_or_404(card_id)
    card = serialize_card(raw_row, include_private=True)
    if card["user_id"] != user["id"]:
        return jsonify({"error": "You can only edit cards you own."}), 403

    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or card["name"]).strip()[:80]
    if not name:
        return jsonify({"error": "Full name cannot be empty."}), 400

    template = str(data.get("template") or card["template"])
    if template not in ALLOWED_TEMPLATES:
        template = card["template"]

    model_preset = str(data.get("model_preset") or card["model_preset"])
    if model_preset not in ALLOWED_MODELS:
        model_preset = card["model_preset"]

    existing_hash = raw_row["passcode_hash"] or ""
    require_passcode = data.get("require_passcode", bool(existing_hash))
    raw_passcode = str(data.get("passcode") or "").strip()
    if require_passcode:
        if raw_passcode:
            if len(raw_passcode) < 4:
                return jsonify({"error": "Security PIN must be at least 4 characters."}), 400
            passcode_hash = generate_password_hash(raw_passcode)
        elif existing_hash:
            passcode_hash = existing_hash
        else:
            return jsonify({"error": "Enter a security PIN (min 4 characters) to enable protection."}), 400
    else:
        passcode_hash = ""

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE cards SET
                name = ?, designation = ?, company = ?, phone = ?, email = ?,
                website = ?, location = ?, linkedin = ?, github = ?, instagram = ?,
                bio = ?, skills_json = ?, resume_url = ?, resume_summary = ?,
                avatar_url = ?, video_url = ?, model_preset = ?, portfolio_json = ?,
                template = ?, is_public = ?, passcode_hash = ?, updated_at = ?
            WHERE card_id = ?
            """,
            (
                name,
                str(data.get("designation", card["designation"])).strip()[:80],
                str(data.get("company", card["company"])).strip()[:80],
                str(data.get("phone", card["phone"])).strip()[:40],
                str(data.get("email", card["email"])).strip()[:120],
                _sanitize_url(data.get("website", card["website"])),
                str(data.get("location", card["location"])).strip()[:120],
                _sanitize_url(data.get("linkedin", card["linkedin"])),
                _sanitize_url(data.get("github", card["github"])),
                _sanitize_url(data.get("instagram", card["instagram"])),
                str(data.get("bio", card["bio"])).strip()[:400],
                json.dumps(
                    _sanitize_skills(data["skills"]) if "skills" in data else card["skills"]
                ),
                _sanitize_url(data.get("resume_url", card["resume_url"]), allow_local=True),
                str(data.get("resume_summary", card["resume_summary"])).strip()[:500],
                _sanitize_url(data.get("avatar_url", card["avatar_url"]), allow_local=True),
                _sanitize_url(data.get("video_url", card["video_url"]), allow_local=True),
                model_preset,
                json.dumps(
                    _sanitize_portfolio(data["portfolio"])
                    if "portfolio" in data
                    else card["portfolio"]
                ),
                template,
                1 if data.get("is_public", card["is_public"]) else 0,
                passcode_hash,
                utc_now_iso(),
                card["card_id"],
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM cards WHERE card_id = ?", (card["card_id"],)).fetchone()

    return jsonify({"card": serialize_card(row)})


@app.route("/api/cards/<card_id>", methods=["DELETE"])
def api_delete_card(card_id: str) -> tuple[Response, int] | Response:
    """Delete a business card owned by the signed-in user."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Authentication required."}), 401

    row = _get_card_row_or_404(card_id)
    if row["user_id"] != user["id"]:
        return jsonify({"error": "You can only delete cards you own."}), 403

    with get_connection() as conn:
        conn.execute("DELETE FROM cards WHERE card_id = ?", (row["card_id"],))
        conn.execute("DELETE FROM analytics_events WHERE card_id = ?", (row["card_id"],))
        conn.commit()

    return jsonify({"deleted": row["card_id"]})


# ---------------------------------------------------------------------------
# Media Upload, QR, Printable Card, vCard & Analytics API
# ---------------------------------------------------------------------------


@app.route("/api/upload", methods=["POST"])
def api_upload_media() -> tuple[Response, int] | Response:
    """Upload a profile photo, resume PDF, or intro video for the signed-in owner."""
    user = _current_user()
    if not user:
        return jsonify({"error": "Sign in to upload media."}), 401

    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "No file selected."}), 400

    safe_name = secure_filename(file.filename)
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    if ext not in ALLOWED_IMAGE_EXTS and ext not in ALLOWED_VIDEO_EXTS and ext not in ALLOWED_DOC_EXTS:
        return jsonify({"error": "Allowed file types: png, jpg, webp, gif, mp4, webm, pdf."}), 400

    media_type = "video" if ext in ALLOWED_VIDEO_EXTS else ("document" if ext in ALLOWED_DOC_EXTS else "image")
    if os.environ.get("VERCEL") and media_type == "image":
        raw_bytes = file.read()
        if len(raw_bytes) <= 900 * 1024:
            mime_ext = "jpeg" if ext == "jpg" else ext
            encoded = base64.b64encode(raw_bytes).decode("ascii")
            return jsonify({"url": f"data:image/{mime_ext};base64,{encoded}", "type": "image"}), 201

    unique_name = f"{uuid.uuid4().hex}.{ext}"
    dest = os.path.join(UPLOAD_DIR, unique_name)
    file.save(dest)
    url_prefix = "/media" if os.environ.get("VERCEL") else "/static/uploads"
    return jsonify({"url": f"{url_prefix}/{unique_name}", "type": media_type}), 201


@app.route("/media/<path:filename>")
def serve_uploaded_media(filename: str) -> Response:
    """Serve uploaded media stored in UPLOAD_DIR."""
    return send_from_directory(UPLOAD_DIR, filename)


@app.route("/api/cards/<card_id>/qr.png", methods=["GET"])
def api_card_qr(card_id: str) -> Response:
    """Return QR code PNG linking directly to the AR card viewer."""
    row = _get_card_row_or_404(card_id)
    png_bytes = generate_qr_bytes(_card_target_url(row["card_id"]))
    return Response(png_bytes, mimetype="image/png")


@app.route("/api/cards/<card_id>/printable.png", methods=["GET"])
def api_printable_card(card_id: str) -> Response:
    """Return high-resolution printable AR business card PNG with fiducial markers + QR."""
    row = _get_card_row_or_404(card_id)
    card = _serialize_for_viewer(row)
    png_bytes = generate_printable_card_bytes(card, _card_target_url(card["card_id"]))
    return Response(png_bytes, mimetype="image/png")


@app.route("/api/cards/<card_id>/vcard", methods=["GET"])
def api_card_vcard(card_id: str) -> tuple[Response, int] | Response:
    """Return contact vCard 3.0 payload only when the card is unlocked."""
    row = _get_card_row_or_404(card_id)
    if not _can_access_card(row):
        return jsonify({"error": "Security PIN required before accessing contact details."}), 403
    card = serialize_card(row, include_private=True)
    _record_event(card["card_id"], "click_vcard", request.args.get("src", "direct"))
    vcf = generate_vcard(card)
    return Response(vcf, mimetype="text/vcard; charset=utf-8")


@app.route("/api/cards/<card_id>/events", methods=["POST"])
def api_record_event(card_id: str) -> Response:
    """Record a scan or virtual-button interaction analytics event."""
    row = _get_card_row_or_404(card_id)
    data = request.get_json(silent=True) or {}
    event_type = str(data.get("event_type") or "view")
    source = str(data.get("source") or "direct")
    _record_event(row["card_id"], event_type, source)
    return jsonify({"ok": True})


@app.route("/api/cards/<card_id>/analytics", methods=["GET"])
def api_card_analytics(card_id: str) -> Response:
    """Return scan and interaction analytics summary for a card."""
    row = _get_card_row_or_404(card_id)
    cid = row["card_id"]
    with get_connection() as conn:
        event_rows = conn.execute(
            "SELECT event_type, COUNT(*) AS cnt FROM analytics_events WHERE card_id = ? GROUP BY event_type",
            (cid,),
        ).fetchall()
        source_rows = conn.execute(
            "SELECT source, COUNT(*) AS cnt FROM analytics_events WHERE card_id = ? GROUP BY source",
            (cid,),
        ).fetchall()
        recent_rows = conn.execute(
            "SELECT event_type, source, created_at FROM analytics_events WHERE card_id = ? ORDER BY id DESC LIMIT 15",
            (cid,),
        ).fetchall()

    by_event = {r["event_type"]: r["cnt"] for r in event_rows}
    by_source = {r["source"]: r["cnt"] for r in source_rows}
    total_scans = by_event.get("scan", 0) + by_event.get("view", 0)
    total_clicks = sum(v for k, v in by_event.items() if k.startswith("click_"))

    return jsonify(
        {
            "card_id": cid,
            "total_scans": total_scans,
            "total_clicks": total_clicks,
            "by_event": by_event,
            "by_source": by_source,
            "recent": [dict(r) for r in recent_rows],
        }
    )


# ---------------------------------------------------------------------------
# Developer / Admin RBAC API
# ---------------------------------------------------------------------------


@app.route("/api/admin/overview", methods=["GET"])
def api_admin_overview() -> tuple[Response, int] | Response:
    """Return system-wide users, cards, telemetry, and database engine status for admins."""
    _, err = _require_admin()
    if err:
        return err

    with get_connection() as conn:
        users_rows = conn.execute(
            """
            SELECT u.id, u.name, u.email, u.role, u.created_at, COUNT(c.id) AS card_count
            FROM users u
            LEFT JOIN cards c ON c.user_id = u.id
            GROUP BY u.id, u.name, u.email, u.role, u.created_at
            ORDER BY u.id ASC
            """
        ).fetchall()

        cards_rows = conn.execute(
            """
            SELECT c.card_id, c.name, c.designation, c.company, c.is_public,
                   c.passcode_hash, c.updated_at, u.name AS owner_name, u.email AS owner_email
            FROM cards c
            JOIN users u ON u.id = c.user_id
            ORDER BY c.id ASC
            """
        ).fetchall()

        grouped_ev = conn.execute(
            "SELECT card_id, event_type, COUNT(*) AS cnt FROM analytics_events GROUP BY card_id, event_type"
        ).fetchall()

        recent_events = conn.execute(
            "SELECT card_id, event_type, source, created_at FROM analytics_events ORDER BY id DESC LIMIT 25"
        ).fetchall()

    ev_map: dict[str, int] = {}
    card_stats: dict[str, dict[str, int]] = {}
    for r in grouped_ev:
        et = r["event_type"]
        cnt = int(r["cnt"] or 0)
        ev_map[et] = ev_map.get(et, 0) + cnt
        cid = r["card_id"]
        st = card_stats.setdefault(cid, {"scans": 0, "clicks": 0})
        if et in {"scan", "view"}:
            st["scans"] += cnt
        elif et.startswith("click_"):
            st["clicks"] += cnt

    cards_out = []
    for r in cards_rows:
        st = card_stats.get(r["card_id"], {"scans": 0, "clicks": 0})
        cards_out.append(
            {
                "card_id": r["card_id"],
                "name": r["name"],
                "designation": r["designation"],
                "company": r["company"],
                "owner_name": r["owner_name"],
                "owner_email": r["owner_email"],
                "is_public": bool(r["is_public"]),
                "is_protected": bool(r["passcode_hash"]),
                "scans": st["scans"],
                "clicks": st["clicks"],
                "updated_at": r["updated_at"],
            }
        )

    return jsonify(
        {
            "system": {
                "database_engine": "PostgreSQL (Shared Cloud DB)" if using_postgres() else "SQLite (Local)",
                "serverless": bool(os.environ.get("VERCEL")),
                "total_users": len(users_rows),
                "total_cards": len(cards_out),
                "public_cards": sum(1 for c in cards_out if c["is_public"]),
                "protected_cards": sum(1 for c in cards_out if c["is_protected"]),
                "total_scans": ev_map.get("scan", 0) + ev_map.get("view", 0),
                "total_clicks": sum(v for k, v in ev_map.items() if k.startswith("click_")),
                "unlock_success": ev_map.get("unlock_success", 0),
                "unlock_failed": ev_map.get("unlock_failed", 0),
            },
            "users": [dict(r) for r in users_rows],
            "cards": cards_out,
            "recent_events": [dict(r) for r in recent_events],
        }
    )


@app.route("/api/admin/users/<int:target_id>/role", methods=["PATCH"])
def api_admin_update_user_role(target_id: int) -> tuple[Response, int] | Response:
    """Promote or demote a user between 'admin' and 'user'."""
    admin_user, err = _require_admin()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    new_role = str(data.get("role") or "").strip().lower()
    if new_role not in {"admin", "user"}:
        return jsonify({"error": "Role must be 'admin' or 'user'."}), 400
    if target_id == admin_user["id"] and new_role != "admin":
        return jsonify({"error": "You cannot remove your own admin role."}), 400

    with get_connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE id = ?", (target_id,)).fetchone()
        if not row:
            return jsonify({"error": "User not found."}), 404
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, target_id))
        conn.commit()
    return jsonify({"id": target_id, "role": new_role})


@app.route("/api/admin/users/<int:target_id>/password", methods=["PATCH"])
def api_admin_reset_user_password(target_id: int) -> tuple[Response, int] | Response:
    """Allow an admin to set a new temporary password for a user account."""
    _, err = _require_admin()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    new_password = str(data.get("password") or "")
    if len(new_password) < 6:
        return jsonify({"error": "New password must be at least 6 characters."}), 400

    with get_connection() as conn:
        row = conn.execute("SELECT id, email FROM users WHERE id = ?", (target_id,)).fetchone()
        if not row:
            return jsonify({"error": "User not found."}), 404
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_id),
        )
        conn.commit()
    return jsonify({"id": target_id, "email": row["email"], "password_reset": True})


@app.route("/api/admin/users/<int:target_id>", methods=["DELETE"])
def api_admin_delete_user(target_id: int) -> tuple[Response, int] | Response:
    """Delete a non-self user account and cascade-delete their cards."""
    admin_user, err = _require_admin()
    if err:
        return err
    if target_id == admin_user["id"]:
        return jsonify({"error": "You cannot delete your own active admin account."}), 400

    with get_connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE id = ?", (target_id,)).fetchone()
        if not row:
            return jsonify({"error": "User not found."}), 404
        card_ids = [r["card_id"] for r in conn.execute("SELECT card_id FROM cards WHERE user_id = ?", (target_id,)).fetchall()]
        for cid in card_ids:
            conn.execute("DELETE FROM analytics_events WHERE card_id = ?", (cid,))
        conn.execute("DELETE FROM users WHERE id = ?", (target_id,))
        conn.commit()
    return jsonify({"deleted_user_id": target_id})


@app.route("/api/admin/cards/<card_id>/visibility", methods=["PATCH"])
def api_admin_card_visibility(card_id: str) -> tuple[Response, int] | Response:
    """Toggle public directory visibility for any card."""
    _, err = _require_admin()
    if err:
        return err

    row = _get_card_row_or_404(card_id)
    data = request.get_json(silent=True) or {}
    is_public = bool(data.get("is_public", not bool(row["is_public"])))
    with get_connection() as conn:
        conn.execute(
            "UPDATE cards SET is_public = ?, updated_at = ? WHERE card_id = ?",
            (1 if is_public else 0, utc_now_iso(), row["card_id"]),
        )
        conn.commit()
    return jsonify({"card_id": row["card_id"], "is_public": is_public})


@app.route("/api/admin/cards/<card_id>", methods=["DELETE"])
def api_admin_delete_card(card_id: str) -> tuple[Response, int] | Response:
    """Allow an admin/developer to moderate and remove any card."""
    _, err = _require_admin()
    if err:
        return err

    row = _get_card_row_or_404(card_id)
    with get_connection() as conn:
        conn.execute("DELETE FROM cards WHERE card_id = ?", (row["card_id"],))
        conn.execute("DELETE FROM analytics_events WHERE card_id = ?", (row["card_id"],))
        conn.commit()
    return jsonify({"deleted": row["card_id"]})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5055"))
    app.run(host="0.0.0.0", port=port, debug=False)
