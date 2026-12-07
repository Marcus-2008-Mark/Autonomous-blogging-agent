import hmac
import os
import secrets
import threading
import webbrowser
from datetime import datetime, timedelta
from functools import wraps
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from waitress import serve

from editorial_agent import build_editorial_report
from post_store import (
    dashboard_snapshot,
    get_agent_settings,
    initialize_store,
    update_agent_settings,
)

load_dotenv()


def parse_posting_slots(value):
    slots = tuple(part.strip() for part in value.split(",") if part.strip())
    if len(slots) != 3 or len(set(slots)) != 3:
        raise ValueError("POSTING_SLOTS must contain exactly three unique HH:MM times.")

    for slot in slots:
        try:
            parsed = datetime.strptime(slot, "%H:%M")
        except ValueError as error:
            raise ValueError(f"Invalid posting time {slot!r}; expected HH:MM.") from error
        if parsed.strftime("%H:%M") != slot:
            raise ValueError(f"Invalid posting time {slot!r}; use zero-padded HH:MM.")
    return tuple(sorted(slots))


POSTING_TIMEZONE_NAME = os.getenv("POSTING_TIMEZONE", "Africa/Lagos")
POSTING_SLOTS = parse_posting_slots(
    os.getenv("POSTING_SLOTS", "08:00,14:00,20:00")
)
SCHEDULER_RUNNING = False
SCHEDULER = None

try:
    POSTING_TIMEZONE = ZoneInfo(POSTING_TIMEZONE_NAME)
except ZoneInfoNotFoundError as error:
    raise RuntimeError(
        f"Unknown POSTING_TIMEZONE: {POSTING_TIMEZONE_NAME}"
    ) from error


def _csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def _require_login(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("authenticated"):
            return jsonify({"error": "Authentication required"}), 401
        return view(*args, **kwargs)

    return wrapped


def _today_slot_ids(now):
    return [
        f"{now.date().isoformat()}T{slot}"
        for slot in get_agent_settings(POSTING_SLOTS)["posting_slots"]
    ]


def _dashboard_status():
    now = datetime.now(POSTING_TIMEZONE)
    settings = get_agent_settings(POSTING_SLOTS)
    posting_slots = settings["posting_slots"]
    slot_ids = _today_slot_ids(now)
    data = dashboard_snapshot(now.date().isoformat(), slot_ids)
    runs_by_slot = {
        run["slot_id"]: run
        for run in data["runs"]
        if run["slot_id"] in slot_ids
    }

    slots = []
    next_run = None
    for slot, slot_id in zip(posting_slots, slot_ids):
        hour, minute = (int(part) for part in slot.split(":"))
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        run = runs_by_slot.get(slot_id)
        if run:
            status = run["status"]
        elif now < scheduled:
            status = "scheduled"
        elif now - scheduled <= timedelta(minutes=15):
            status = "due"
        else:
            status = "missed"

        slots.append(
            {
                "slot_id": slot_id,
                "time": slot,
                "status": status,
                "topic": run["topic"] if run else None,
            }
        )
        if next_run is None and now < scheduled:
            next_run = scheduled

    if next_run is None:
        tomorrow = now + timedelta(days=1)
        hour, minute = (int(part) for part in posting_slots[0].split(":"))
        next_run = tomorrow.replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )

    data.update(
        {
            "timezone": POSTING_TIMEZONE_NAME,
            "scheduler_running": SCHEDULER_RUNNING,
            "posting_slots": list(posting_slots),
            "daily_target": settings["daily_target"],
            "agent_report": build_editorial_report(
                data["agent_runs"],
                data["published_total"],
                settings["daily_target"],
                now,
            ),
            "slots": slots,
            "next_run_at": next_run.isoformat(),
            "updated_at": now.isoformat(),
        }
    )
    return data


def create_app():
    admin_password = os.getenv("ADMIN_PASSWORD", "")
    secret_key = os.getenv("SECRET_KEY", "")
    if len(admin_password) < 16:
        raise RuntimeError("Set ADMIN_PASSWORD to a strong value of at least 16 characters.")
    if len(secret_key) < 32:
        raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters.")

    flask_app = Flask(__name__)
    flask_app.config.update(
        SECRET_KEY=secret_key,
        ADMIN_PASSWORD=admin_password,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=os.getenv("RENDER", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )

    @flask_app.get("/healthz")
    def healthz():
        try:
            initialize_store()
        except Exception:
            flask_app.logger.exception("Health check could not access the persistent state store")
            return jsonify({"status": "unavailable"}), 503
        return jsonify({"status": "ok"})

    @flask_app.get("/")
    def index():
        if not session.get("authenticated"):
            return redirect(url_for("login"))
        return render_template("dashboard.html", csrf_token=_csrf_token())

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            submitted_csrf = request.form.get("csrf_token", "")
            if not hmac.compare_digest(submitted_csrf, session.get("csrf_token", "")):
                return render_template(
                    "login.html", csrf_token=_csrf_token(), error="Refresh and try again."
                ), 400
            password = request.form.get("password", "")
            if not hmac.compare_digest(password, flask_app.config["ADMIN_PASSWORD"]):
                return render_template(
                    "login.html", csrf_token=_csrf_token(), error="Access denied."
                ), 401
            session.clear()
            session["authenticated"] = True
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            return redirect(url_for("index"))
        return render_template("login.html", csrf_token=_csrf_token(), error=None)

    @flask_app.post("/logout")
    @_require_login
    def logout():
        submitted_csrf = request.form.get("csrf_token", "")
        if not hmac.compare_digest(submitted_csrf, session.get("csrf_token", "")):
            return jsonify({"error": "Invalid CSRF token"}), 400
        session.clear()
        return redirect(url_for("login"))

    @flask_app.get("/api/status")
    @_require_login
    def status():
        return jsonify(_dashboard_status())

    @flask_app.get("/api/agent/history")
    @_require_login
    def agent_history():
        from autonomous_agent import session_history

        agent_session_id = session.get("agent_session_id")
        if not agent_session_id:
            agent_session_id = uuid4().hex
            session["agent_session_id"] = agent_session_id
        return jsonify({"messages": session_history(agent_session_id)})

    @flask_app.post("/api/agent/chat")
    @_require_login
    def agent_chat():
        csrf = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(csrf, session.get("csrf_token", "")):
            return jsonify({"error": "Invalid CSRF token"}), 400
        payload = request.get_json(silent=True) or {}
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > 2000:
            return jsonify({"error": "Message must be 1-2000 characters."}), 400
        agent_session_id = session.get("agent_session_id")
        if not agent_session_id:
            agent_session_id = uuid4().hex
            session["agent_session_id"] = agent_session_id

        try:
            from autonomous_agent import chat

            return jsonify(chat(agent_session_id, message.strip()))
        except Exception as error:
            flask_app.logger.exception("Groq agent request failed")
            return jsonify(
                {"error": f"Agent request failed ({type(error).__name__})."}
            ), 502

    return flask_app


app = create_app()


def _schedule_jobs(scheduler, slots):
    for job in scheduler.get_jobs():
        scheduler.remove_job(job.id)

    for slot in slots:
        hour, minute = (int(part) for part in slot.split(":"))

        def run_slot(current_slot=slot):
            now = datetime.now(POSTING_TIMEZONE)
            scheduled = now.replace(
                hour=int(current_slot[:2]),
                minute=int(current_slot[3:]),
                second=0,
                microsecond=0,
            )
            from main import run_blog_pipeline

            run_blog_pipeline(
                f"{now.date().isoformat()}T{current_slot}",
                scheduled.isoformat(),
            )

        scheduler.add_job(
            run_slot,
            trigger=CronTrigger(
                hour=hour,
                minute=minute,
                timezone=POSTING_TIMEZONE,
            ),
            id=f"blog-post-{hour:02d}{minute:02d}",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=15 * 60,
            replace_existing=True,
        )


def apply_posting_schedule(value):
    slots = parse_posting_slots(value)
    update_agent_settings(posting_slots=slots)
    global POSTING_SLOTS
    POSTING_SLOTS = slots
    if SCHEDULER is not None and SCHEDULER_RUNNING:
        _schedule_jobs(SCHEDULER, slots)
    return slots


def start_scheduler():
    global SCHEDULER, SCHEDULER_RUNNING

    initialize_store()
    scheduler = BackgroundScheduler(timezone=POSTING_TIMEZONE)
    slots = get_agent_settings(POSTING_SLOTS)["posting_slots"]
    _schedule_jobs(scheduler, slots)
    scheduler.start()
    SCHEDULER = scheduler
    SCHEDULER_RUNNING = True
    print(
        f"Scheduler active: {', '.join(slots)} "
        f"({POSTING_TIMEZONE_NAME})"
    )
    return scheduler


def validate_runtime_configuration():
    required_keys = (
        "BLOGGER_BLOG_ID",
        "GROQ_API_KEY",
        "SERPAPI_KEY",
        "NEWSDATA_API_KEY",
    )
    missing = [key for key in required_keys if not os.getenv(key)]
    if not (
        os.getenv("BLOGGER_TOKEN_JSON")
        or os.getenv("BLOGGER_TOKEN_FILE")
        or os.path.isfile("token.pickle")
    ):
        missing.append("Blogger OAuth credentials")
    if missing:
        raise RuntimeError(
            "Missing required live publishing configuration: "
            + ", ".join(missing)
        )

    from blogger import MY_BLOG_ID, get_service

    blog = get_service().blogs().get(blogId=MY_BLOG_ID).execute()
    if not blog.get("id"):
        raise RuntimeError("Blogger returned no blog identity.")


def run_server():
    dashboard_only = os.getenv("DASHBOARD_ONLY", "").lower() == "true"
    hosted = os.getenv("RENDER", "").lower() == "true"
    if dashboard_only:
        print("Dashboard-only mode: scheduled publishing is disabled.")
    else:
        validate_runtime_configuration()
        start_scheduler()

    port = int(os.getenv("PORT", "8000"))
    host = "0.0.0.0" if hosted else "127.0.0.1"
    open_browser = os.getenv("AUTO_OPEN_BROWSER", "true").lower() == "true"
    if open_browser and not hosted:
        dashboard_url = f"http://127.0.0.1:{port}/login"
        browser_timer = threading.Timer(
            1.0, webbrowser.open_new_tab, args=(dashboard_url,)
        )
        browser_timer.daemon = True
        browser_timer.start()
        print(f"Opening dashboard: {dashboard_url}")
    serve(app, host=host, port=port, threads=8)


if __name__ == "__main__":
    run_server()
