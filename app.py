
import os
import sqlite3
import secrets
from datetime import datetime
from functools import wraps

from flask import (
    Flask, request, jsonify, session,
    render_template, url_for
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "replace-with-a-long-random-secret")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "false").lower() == "true"
)

DB_PATH = os.environ.get("DB_PATH", "attendance.db")


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def now():
    return datetime.now().isoformat(timespec="seconds")


def initialize():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            name TEXT NOT NULL,
            usn TEXT,
            branch TEXT,
            phone TEXT,
            parent_phone TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_no TEXT UNIQUE NOT NULL,
            room_name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            room_id INTEGER NOT NULL,
            faculty_id INTEGER NOT NULL,
            token TEXT UNIQUE NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            FOREIGN KEY(room_id) REFERENCES rooms(id),
            FOREIGN KEY(faculty_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            marked_at TEXT,
            UNIQUE(session_id, student_id),
            FOREIGN KEY(session_id) REFERENCES sessions(id),
            FOREIGN KEY(student_id) REFERENCES users(id)
        );
        """)

        demo = [
            ("admin", "admin", "admin123", "Administrator"),
            ("faculty", "faculty", "faculty123", "Demo Faculty"),
            ("student", "1SS23AI001", "student123", "Demo Student")
        ]

        for role, username, password, name in demo:
            exists = con.execute(
                "SELECT id FROM users WHERE username=?", (username,)
            ).fetchone()

            if not exists:
                con.execute("""
                    INSERT INTO users
                    (role, username, password, name, usn, branch, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    role, username, generate_password_hash(password),
                    name, username if role == "student" else None,
                    "AIML" if role == "student" else None, now()
                ))

        con.execute("""
            INSERT OR IGNORE INTO rooms(room_no, room_name)
            VALUES('A101', 'AIML Classroom A101')
        """)


def fail(message, status=400):
    return jsonify(ok=False, error=message), status


def data():
    return request.get_json(silent=True) or {}


def text(value):
    return str(value or "").strip()


def require(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return fail("Please login first.", 401)
            if roles and session.get("role") not in roles:
                return fail("You do not have permission.", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def send_parent_sms(phone, message):
    """Sends SMS only when Twilio credentials are configured."""
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    token = os.environ.get("TWILIO_AUTH_TOKEN")
    sender = os.environ.get("TWILIO_PHONE_NUMBER")

    if not all([sid, token, sender, phone]):
        return False, "SMS provider is not configured"

    try:
        from twilio.rest import Client
        Client(sid, token).messages.create(
            body=message,
            from_=sender,
            to=phone
        )
        return True, "SMS sent"
    except Exception as exc:
        app.logger.exception("SMS sending failed: %s", exc)
        return False, "SMS could not be sent"


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify(ok=True, status="running")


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
    d = data()
    role = text(d.get("role")).lower()
    username = text(d.get("username"))
    password = d.get("password", "")

    if role not in ("admin", "faculty", "student"):
        return fail("Choose a valid role.")
    if not username or not password:
        return fail("Enter username and password.")

    with db() as con:
        user = con.execute(
            "SELECT * FROM users WHERE username=? AND role=?",
            (username, role)
        ).fetchone()

    if not user or not check_password_hash(user["password"], password):
        return fail("Invalid username or password.", 401)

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
@require("admin")
def create_student():
    d = data()
    name = text(d.get("name"))
    usn = text(d.get("usn")).upper()
    password = d.get("password", "")

    if not name or not usn:
        return fail("Student name and USN are required.")
    if len(password) < 6:
        return fail("Password must have at least 6 characters.")

    try:
        with db() as con:
            con.execute("""
                INSERT INTO users
                (role, username, password, name, usn, branch,
                 phone, parent_phone, created_at)
                VALUES ('student', ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                usn, generate_password_hash(password), name, usn,
                text(d.get("branch")), text(d.get("phone")),
                text(d.get("parent_phone")), now()
            ))
        return jsonify(ok=True, message="Student account created.", username=usn)
    except sqlite3.IntegrityError:
        return fail("That USN already exists.", 409)


@app.post("/api/admin/faculty")
@require("admin")
def create_faculty():
    d = data()
    name = text(d.get("name"))
    username = text(d.get("username"))
    password = d.get("password", "")

    if not name or not username:
        return fail("Faculty name and username are required.")
    if len(password) < 6:
        return fail("Password must have at least 6 characters.")

    try:
        with db() as con:
            con.execute("""
                INSERT INTO users(role, username, password, name, created_at)
                VALUES('faculty', ?, ?, ?, ?)
            """, (username, generate_password_hash(password), name, now()))
        return jsonify(ok=True, message="Faculty account created.")
    except sqlite3.IntegrityError:
        return fail("That username already exists.", 409)


@app.post("/api/admin/rooms")
@require("admin")
def create_room():
    d = data()
    room_no = text(d.get("room_no")).upper()
    room_name = text(d.get("room_name"))

    if not room_no or not room_name:
        return fail("Room number and name are required.")

    try:
        with db() as con:
            con.execute(
                "INSERT INTO rooms(room_no, room_name) VALUES(?, ?)",
                (room_no, room_name)
            )
        return jsonify(ok=True, message="Classroom added.")
    except sqlite3.IntegrityError:
        return fail("Room number already exists.", 409)


@app.get("/api/admin/dashboard")
@require("admin")
def admin_dashboard():
    with db() as con:
        counts = con.execute("""
            SELECT
              (SELECT COUNT(*) FROM users WHERE role='student') students,
              (SELECT COUNT(*) FROM users WHERE role='faculty') faculty,
              (SELECT COUNT(*) FROM rooms) rooms,
              (SELECT COUNT(*) FROM attendance WHERE status='Present') present,
              (SELECT COUNT(*) FROM attendance WHERE status='Absent') absent
        """).fetchone()

        students = con.execute("""
            SELECT id, name, username, usn, branch, phone, parent_phone
            FROM users WHERE role='student' ORDER BY name
        """).fetchall()

        faculty = con.execute("""
            SELECT id, name, username FROM users
            WHERE role='faculty' ORDER BY name
        """).fetchall()

        rooms = con.execute(
            "SELECT id, room_no, room_name FROM rooms ORDER BY room_no"
        ).fetchall()

        records = con.execute("""
            SELECT u.name, u.usn, s.subject, r.room_no,
                   s.started_at, a.status, a.marked_at
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            JOIN sessions s ON s.id=a.session_id
            JOIN rooms r ON r.id=s.room_id
            ORDER BY a.id DESC LIMIT 500
        """).fetchall()

    return jsonify(
        ok=True, counts=dict(counts),
        students=[dict(x) for x in students],
        faculty=[dict(x) for x in faculty],
        rooms=[dict(x) for x in rooms],
        records=[dict(x) for x in records]
    )


@app.get("/api/faculty/dashboard")
@require("faculty")
def faculty_dashboard():
    with db() as con:
        rooms = con.execute(
            "SELECT id, room_no, room_name FROM rooms ORDER BY room_no"
        ).fetchall()

        active = con.execute("""
            SELECT s.id, s.subject, s.room_id, s.started_at,
                   r.room_no, r.room_name
            FROM sessions s JOIN rooms r ON r.id=s.room_id
            WHERE s.faculty_id=? AND s.ended_at IS NULL
            ORDER BY s.id DESC LIMIT 1
        """, (session["user_id"],)).fetchone()

    return jsonify(
        ok=True,
        rooms=[dict(x) for x in rooms],
        active=dict(active) if active else None
    )


@app.post("/api/faculty/start")
@require("faculty")
def start_attendance():
    d = data()
    subject = text(d.get("subject"))

    try:
        room_id = int(d.get("room_id"))
    except (TypeError, ValueError):
        return fail("Select a classroom.")

    if not subject:
        return fail("Enter a subject.")

    with db() as con:
        active = con.execute("""
            SELECT id FROM sessions
            WHERE faculty_id=? AND ended_at IS NULL
        """, (session["user_id"],)).fetchone()

        if active:
            return fail("Close your previous session first.", 409)

        room = con.execute(
            "SELECT id FROM rooms WHERE id=?", (room_id,)
        ).fetchone()
        if not room:
            return fail("Classroom not found.", 404)

        token = secrets.token_urlsafe(32)
        cur = con.execute("""
            INSERT INTO sessions(subject, room_id, faculty_id, token, started_at)
            VALUES(?, ?, ?, ?, ?)
        """, (subject, room_id, session["user_id"], token, now()))
        sid = cur.lastrowid

    mark_url = url_for("qr_page", session_id=sid, token=token, _external=True)
    return jsonify(ok=True, session_id=sid, token=token, mark_url=mark_url)


@app.get("/qr/<int:session_id>")
def qr_page(session_id):
    token = text(request.args.get("token"))
    with db() as con:
        found = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND token=? AND ended_at IS NULL
        """, (session_id, token)).fetchone()

    if not found:
        return "This QR code is invalid or expired.", 404

    return render_template("index.html")


@app.post("/api/mark")
@require("student")
def mark_attendance():
    d = data()

    try:
        sid = int(d.get("session_id"))
    except (TypeError, ValueError):
        return fail("Invalid attendance session.")

    token = text(d.get("token"))

    with db() as con:
        found = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND token=? AND ended_at IS NULL
        """, (sid, token)).fetchone()

        if not found:
            return fail("QR code is invalid or attendance is closed.")

        try:
            con.execute("""
                INSERT INTO attendance(session_id, student_id, status, marked_at)
                VALUES(?, ?, 'Present', ?)
            """, (sid, session["user_id"], now()))
        except sqlite3.IntegrityError:
            return fail("Your attendance is already marked.", 409)

    return jsonify(ok=True, message="Attendance marked successfully.")


@app.get("/api/faculty/session/<int:sid>")
@require("faculty")
def session_details(sid):
    with db() as con:
        owner = con.execute("""
            SELECT id, subject, started_at, ended_at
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
@require("faculty")
def close_attendance(sid):
    sms_sent = 0
    sms_failed = 0

    with db() as con:
        active = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND faculty_id=? AND ended_at IS NULL
        """, (sid, session["user_id"])).fetchone()

        if not active:
            return fail("Active session not found.", 404)

        # Mark all students without an attendance row as absent.
        con.execute("""
            INSERT OR IGNORE INTO attendance
            (session_id, student_id, status, marked_at)
            SELECT ?, id, 'Absent', ?
            FROM users WHERE role='student'
        """, (sid, now()))

        con.execute(
            "UPDATE sessions SET ended_at=? WHERE id=?", (now(), sid)
        )

        absent_students = con.execute("""
            SELECT u.name, u.usn, u.parent_phone, s.subject
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            JOIN sessions s ON s.id=a.session_id
            WHERE a.session_id=? AND a.status='Absent'
              AND u.parent_phone IS NOT NULL AND u.parent_phone!=''
        """, (sid,)).fetchall()

        counts = con.execute("""
            SELECT
              SUM(status='Present') present,
              SUM(status='Absent') absent
            FROM attendance WHERE session_id=?
        """, (sid,)).fetchone()

    for student in absent_students:
        ok, _ = send_parent_sms(
            student["parent_phone"],
            "Attendance alert: " + student["name"] +
            " (" + (student["usn"] or "") + ") was marked absent for " +
            student["subject"] + ". Please contact the college if needed."
        )
        if ok:
            sms_sent += 1
        else:
            sms_failed += 1

    return jsonify(
        ok=True,
        message="Attendance closed and absentees recorded.",
        present=counts["present"] or 0,
        absent=counts["absent"] or 0,
        sms_sent=sms_sent,
        sms_failed=sms_failed
    )


@app.get("/api/student/dashboard")
@require("student")
def student_dashboard():
    with db() as con:
        stats = con.execute("""
            SELECT
              SUM(status='Present') present,
              SUM(status='Absent') absent
            FROM attendance WHERE student_id=?
        """, (session["user_id"],)).fetchone()

        history = con.execute("""
            SELECT s.subject, s.started_at, r.room_no,
                   r.room_name, a.status, a.marked_at
            FROM attendance a
            JOIN sessions s ON s.id=a.session_id
            JOIN rooms r ON r.id=s.room_id
            WHERE a.student_id=?
            ORDER BY s.id DESC
        """, (session["user_id"],)).fetchall()

    return jsonify(
        ok=True,
        stats={
            "present": stats["present"] or 0,
            "absent": stats["absent"] or 0
        },
        history=[dict(x) for x in history]
    )


if __name__ == "__main__":
    initialize()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
