
import os
import secrets
import sqlite3
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, request, jsonify, session, render_template, url_for
from werkzeug.security import generate_password_hash, check_password_hash

from database import get_db, initialize_database
from ai_engine import (
    predict_attendance_risk,
    detect_anomalies,
    attendance_assistant
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "replace-this-secret-before-deployment")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "false").lower() == "true"
)

QR_VALID_MINUTES = 2
initialize_database()


def now():
    return datetime.now()


def stamp():
    return now().isoformat(timespec="seconds")


def clean(value):
    return str(value or "").strip()


def body():
    return request.get_json(silent=True) or {}


def fail(message, code=400):
    return jsonify(ok=False, error=message), code


def auth(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return fail("Login required.", 401)
            if roles and session.get("role") not in roles:
                return fail("Permission denied.", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def all_records(con):
    rows = con.execute("""
        SELECT a.student_id, a.status, a.marked_at, s.started_at
        FROM attendance a
        JOIN sessions s ON s.id=a.session_id
        ORDER BY s.started_at, a.id
    """).fetchall()
    return [dict(r) for r in rows]


def get_students(con):
    rows = con.execute("""
        SELECT id, name, usn, branch, phone, parent_phone
        FROM users WHERE role='student' ORDER BY name
    """).fetchall()
    return [dict(r) for r in rows]


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify(ok=True, message="SmartAttend AI is running")


@app.get("/api/me")
def me():
    if not session.get("user_id"):
        return jsonify(logged_in=False)
    return jsonify(
        logged_in=True,
        role=session["role"],
        name=session["name"],
        username=session["username"]
    )


@app.post("/api/login")
def login():
    d = body()
    role = clean(d.get("role")).lower()
    username = clean(d.get("username"))
    password = d.get("password", "")

    if role not in ("admin", "faculty", "student"):
        return fail("Choose a valid portal.")
    if not username or not password:
        return fail("Enter username and password.")

    with get_db() as con:
        user = con.execute(
            "SELECT * FROM users WHERE username=? AND role=?",
            (username, role)
        ).fetchone()

    if not user or not check_password_hash(user["password"], password):
        return fail("Incorrect username or password.", 401)

    session.clear()
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["name"] = user["name"]
    session["username"] = user["username"]

    return jsonify(ok=True, role=user["role"], name=user["name"])


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/admin/students")
@auth("admin")
def add_student():
    d = body()
    name = clean(d.get("name"))
    usn = clean(d.get("usn")).upper()
    password = d.get("password", "")

    if not name or not usn:
        return fail("Name and USN are required.")
    if len(password) < 8:
        return fail("Use a password with at least 8 characters.")

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO users
                (role, username, password, name, usn, branch,
                 phone, parent_phone, created_at)
                VALUES ('student', ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                usn, generate_password_hash(password), name, usn,
                clean(d.get("branch")), clean(d.get("phone")),
                clean(d.get("parent_phone")), stamp()
            ))
        return jsonify(ok=True, message="Student created.", username=usn)
    except sqlite3.IntegrityError:
        return fail("This USN already exists.", 409)


@app.post("/api/admin/faculty")
@auth("admin")
def add_faculty():
    d = body()
    name = clean(d.get("name"))
    username = clean(d.get("username"))
    password = d.get("password", "")

    if not name or not username or len(password) < 8:
        return fail("Enter name, username and password of at least 8 characters.")

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO users(role, username, password, name, created_at)
                VALUES('faculty', ?, ?, ?, ?)
            """, (username, generate_password_hash(password), name, stamp()))
        return jsonify(ok=True, message="Faculty account created.")
    except sqlite3.IntegrityError:
        return fail("Username already exists.", 409)


@app.post("/api/admin/rooms")
@auth("admin")
def add_room():
    d = body()
    number = clean(d.get("room_no")).upper()
    name = clean(d.get("room_name"))

    if not number or not name:
        return fail("Room number and name are required.")

    try:
        with get_db() as con:
            con.execute(
                "INSERT INTO rooms(room_no, room_name) VALUES(?,?)",
                (number, name)
            )
        return jsonify(ok=True, message="Room added.")
    except sqlite3.IntegrityError:
        return fail("Room number already exists.", 409)


@app.get("/api/admin/dashboard")
@auth("admin")
def admin_dashboard():
    with get_db() as con:
        counts = con.execute("""
            SELECT
              (SELECT COUNT(*) FROM users WHERE role='student') students,
              (SELECT COUNT(*) FROM users WHERE role='faculty') faculty,
              (SELECT COUNT(*) FROM rooms) rooms,
              (SELECT COUNT(*) FROM attendance WHERE status='Present') present,
              (SELECT COUNT(*) FROM attendance WHERE status='Absent') absent
        """).fetchone()

        students = get_students(con)
        faculty = [dict(r) for r in con.execute(
            "SELECT id,name,username FROM users WHERE role='faculty'"
        ).fetchall()]
        rooms = [dict(r) for r in con.execute(
            "SELECT id,room_no,room_name FROM rooms ORDER BY room_no"
        ).fetchall()]
        records = [dict(r) for r in con.execute("""
            SELECT u.name,u.usn,s.subject,r.room_no,s.started_at,
                   a.status,a.marked_at
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            JOIN sessions s ON s.id=a.session_id
            JOIN rooms r ON r.id=s.room_id
            ORDER BY a.id DESC LIMIT 500
        """).fetchall()]

    return jsonify(
        ok=True, counts=dict(counts), students=students,
        faculty=faculty, rooms=rooms, records=records
    )


@app.get("/api/ai/insights")
@auth("admin")
def ai_insights():
    with get_db() as con:
        records = all_records(con)
        students = get_students(con)

    risk = predict_attendance_risk(records)
    anomalies = detect_anomalies(records)

    student_names = {s["id"]: s["name"] for s in students}

    for item in risk.get("students", []):
        item["name"] = student_names.get(item["student_id"], "Unknown")

    for item in anomalies.get("students", []):
        item["name"] = student_names.get(item["student_id"], "Unknown")

    return jsonify(ok=True, risk=risk, anomalies=anomalies)


@app.post("/api/ai/assistant")
@auth("admin", "faculty")
def ai_assistant():
    question = clean(body().get("question"))
    with get_db() as con:
        students = get_students(con)
        records = all_records(con)

    answer = attendance_assistant(question, students, records)
    return jsonify(ok=True, answer=answer)


@app.get("/api/faculty/dashboard")
@auth("faculty")
def faculty_dashboard():
    with get_db() as con:
        rooms = [dict(r) for r in con.execute(
            "SELECT id,room_no,room_name FROM rooms"
        ).fetchall()]

        active = con.execute("""
            SELECT s.id,s.subject,s.room_id,s.started_at,
                   r.room_no,r.room_name
            FROM sessions s JOIN rooms r ON r.id=s.room_id
            WHERE s.faculty_id=? AND s.ended_at IS NULL
            ORDER BY s.id DESC LIMIT 1
        """, (session["user_id"],)).fetchone()

    return jsonify(
        ok=True, rooms=rooms, active=dict(active) if active else None
    )


@app.post("/api/faculty/start")
@auth("faculty")
def start_session():
    d = body()
    subject = clean(d.get("subject"))

    try:
        room_id = int(d.get("room_id"))
    except (TypeError, ValueError):
        return fail("Select a classroom.")

    if not subject:
        return fail("Enter subject.")

    with get_db() as con:
        active = con.execute("""
            SELECT id FROM sessions
            WHERE faculty_id=? AND ended_at IS NULL
        """, (session["user_id"],)).fetchone()

        if active:
            return fail("Close the previous session first.", 409)

        room = con.execute("SELECT id FROM rooms WHERE id=?", (room_id,)).fetchone()
        if not room:
            return fail("Classroom not found.", 404)

        token = secrets.token_urlsafe(32)
        cur = con.execute("""
            INSERT INTO sessions(subject,room_id,faculty_id,token,started_at)
            VALUES(?,?,?,?,?)
        """, (subject, room_id, session["user_id"], token, stamp()))
        sid = cur.lastrowid

    qr_url = url_for("qr_page", sid=sid, token=token, _external=True)
    return jsonify(ok=True, session_id=sid, token=token, qr_url=qr_url)


@app.get("/qr/<int:sid>")
def qr_page(sid):
    token = clean(request.args.get("token"))
    with get_db() as con:
        item = con.execute(
            "SELECT id,started_at,ended_at,token FROM sessions WHERE id=?",
            (sid,)
        ).fetchone()

    if not item or item["token"] != token or item["ended_at"]:
        return "Invalid or closed QR.", 404

    started = datetime.fromisoformat(item["started_at"])
    if now() - started > timedelta(minutes=QR_VALID_MINUTES):
        return "This QR code has expired. Ask your faculty to generate a new one.", 410

    return render_template("index.html", qr_session=sid, qr_token=token)


@app.post("/api/mark")
@auth("student")
def mark_attendance():
    d = body()
    try:
        sid = int(d.get("session_id"))
    except (TypeError, ValueError):
        return fail("Invalid session.")

    token = clean(d.get("token"))

    with get_db() as con:
        item = con.execute(
            "SELECT * FROM sessions WHERE id=? AND token=?",
            (sid, token)
        ).fetchone()

        if not item or item["ended_at"]:
            return fail("Invalid or closed QR.")

        started = datetime.fromisoformat(item["started_at"])
        if now() - started > timedelta(minutes=QR_VALID_MINUTES):
            return fail("QR code expired. Ask faculty for a new QR.")

        try:
            con.execute("""
                INSERT INTO attendance(session_id,student_id,status,marked_at)
                VALUES(?,?,'Present',?)
            """, (sid, session["user_id"], stamp()))
        except sqlite3.IntegrityError:
            return fail("Attendance already marked.", 409)

    return jsonify(ok=True, message="Attendance successfully marked.")


@app.get("/api/faculty/session/<int:sid>")
@auth("faculty")
def session_status(sid):
    with get_db() as con:
        owner = con.execute("""
            SELECT id,subject,started_at,ended_at
            FROM sessions WHERE id=? AND faculty_id=?
        """, (sid, session["user_id"])).fetchone()

        if not owner:
            return fail("Session not found.", 404)

        counts = con.execute("""
            SELECT
              SUM(status='Present') present,
              SUM(status='Absent') absent
            FROM attendance WHERE session_id=?
        """, (sid,)).fetchone()

    return jsonify(
        ok=True, session=dict(owner),
        counts={
            "present": counts["present"] or 0,
            "absent": counts["absent"] or 0
        }
    )


@app.post("/api/faculty/close/<int:sid>")
@auth("faculty")
def close_session(sid):
    with get_db() as con:
        item = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND faculty_id=? AND ended_at IS NULL
        """, (sid, session["user_id"])).fetchone()

        if not item:
            return fail("Active session not found.", 404)

        con.execute("""
            INSERT OR IGNORE INTO attendance
            (session_id,student_id,status,marked_at)
            SELECT ?,id,'Absent',?
            FROM users WHERE role='student'
        """, (sid, stamp()))

        con.execute(
            "UPDATE sessions SET ended_at=? WHERE id=?",
            (stamp(), sid)
        )

        counts = con.execute("""
            SELECT SUM(status='Present') present,
                   SUM(status='Absent') absent
            FROM attendance WHERE session_id=?
        """, (sid,)).fetchone()

    return jsonify(
        ok=True,
        present=counts["present"] or 0,
        absent=counts["absent"] or 0,
        message="Attendance closed. Absentees recorded."
    )


@app.get("/api/student/dashboard")
@auth("student")
def student_dashboard():
    with get_db() as con:
        stats = con.execute("""
            SELECT SUM(status='Present') present,
                   SUM(status='Absent') absent
            FROM attendance WHERE student_id=?
        """, (session["user_id"],)).fetchone()

        history = [dict(r) for r in con.execute("""
            SELECT s.subject,s.started_at,r.room_no,a.status,a.marked_at
            FROM attendance a
            JOIN sessions s ON s.id=a.session_id
            JOIN rooms r ON r.id=s.room_id
            WHERE a.student_id=?
            ORDER BY s.id DESC
        """, (session["user_id"],)).fetchall()]

    return jsonify(
        ok=True,
        stats={
            "present": stats["present"] or 0,
            "absent": stats["absent"] or 0
        },
        history=history
    )


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
