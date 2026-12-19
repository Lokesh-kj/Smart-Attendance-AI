
import os
import sqlite3
import secrets
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, jsonify,
    session, url_for
)
from werkzeug.security import generate_password_hash, check_password_hash


# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "attendance.db")

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "change-this-to-a-long-random-secret"
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------

def get_db():
    con = sqlite3.connect(DATABASE)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def initialize_database():
    with get_db() as con:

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
            token TEXT NOT NULL UNIQUE,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            FOREIGN KEY(room_id) REFERENCES rooms(id),
            FOREIGN KEY(faculty_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL
                CHECK(status IN ('Present', 'Absent')),
            marked_at TEXT,
            UNIQUE(session_id, student_id),
            FOREIGN KEY(session_id) REFERENCES sessions(id),
            FOREIGN KEY(student_id) REFERENCES users(id)
        );

        CREATE INDEX IF NOT EXISTS idx_attendance_student
        ON attendance(student_id);

        CREATE INDEX IF NOT EXISTS idx_attendance_session
        ON attendance(session_id);
        """)

        # Create demo accounts if they do not already exist.
        demo_accounts = [
            {
                "role": "admin",
                "username": "admin",
                "password": "admin123",
                "name": "Administrator"
            },
            {
                "role": "faculty",
                "username": "faculty",
                "password": "faculty123",
                "name": "Demo Faculty"
            },
            {
                "role": "student",
                "username": "1SS23AI001",
                "password": "student123",
                "name": "Demo Student"
            }
        ]

        for user in demo_accounts:
            existing = con.execute(
                "SELECT id FROM users WHERE username = ?",
                (user["username"],)
            ).fetchone()

            if not existing:
                con.execute("""
                    INSERT INTO users (
                        role, username, password, name,
                        usn, branch, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    user["role"],
                    user["username"],
                    generate_password_hash(user["password"]),
                    user["name"],
                    user["username"] if user["role"] == "student" else None,
                    "AIML" if user["role"] == "student" else None,
                    datetime.now().isoformat(timespec="seconds")
                ))

        # Create one default classroom.
        con.execute("""
            INSERT OR IGNORE INTO rooms (room_no, room_name)
            VALUES (?, ?)
        """, ("A101", "AIML Classroom A101"))


# Initialize database when application starts.
initialize_database()


# --------------------------------------------------
# COMMON HELPERS
# --------------------------------------------------

def json_data():
    return request.get_json(silent=True) or {}


def clean(value):
    if value is None:
        return ""
    return str(value).strip()


def error(message, status=400):
    return jsonify(ok=False, error=message), status


def login_required(*allowed_roles):
    def decorator(function):

        @wraps(function)
        def wrapper(*args, **kwargs):

            if not session.get("user_id"):
                return error("Please login first.", 401)

            if allowed_roles:
                if session.get("role") not in allowed_roles:
                    return error("You do not have permission.", 403)

            return function(*args, **kwargs)

        return wrapper

    return decorator


def current_time():
    return datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify(
        ok=True,
        status="SmartAttend AI backend is running"
    )


# --------------------------------------------------
# LOGIN AND LOGOUT
# --------------------------------------------------

@app.get("/api/me")
def get_current_user():

    if not session.get("user_id"):
        return jsonify(logged_in=False)

    return jsonify(
        logged_in=True,
        role=session.get("role"),
        name=session.get("name"),
        username=session.get("username")
    )


@app.post("/api/login")
def login():

    data = json_data()

    role = clean(data.get("role")).lower()
    username = clean(data.get("username"))
    password = data.get("password", "")

    if role not in ("admin", "faculty", "student"):
        return error("Select a valid login role.")

    if not username or not password:
        return error("Enter username and password.")

    with get_db() as con:
        user = con.execute("""
            SELECT *
            FROM users
            WHERE username = ? AND role = ?
        """, (username, role)).fetchone()

    if not user:
        return error("Invalid username or password.", 401)

    if not check_password_hash(user["password"], password):
        return error("Invalid username or password.", 401)

    session.clear()

    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["name"] = user["name"]
    session["username"] = user["username"]

    return jsonify(
        ok=True,
        message="Login successful.",
        role=user["role"],
        name=user["name"]
    )


@app.post("/api/logout")
def logout():

    session.clear()

    return jsonify(
        ok=True,
        message="Logged out successfully."
    )


# --------------------------------------------------
# ADMIN: CREATE STUDENT ACCOUNT
# --------------------------------------------------

@app.post("/api/admin/students")
@login_required("admin")
def create_student():

    data = json_data()

    name = clean(data.get("name"))
    usn = clean(data.get("usn")).upper()
    password = data.get("password", "")
    branch = clean(data.get("branch"))
    phone = clean(data.get("phone"))
    parent_phone = clean(data.get("parent_phone"))

    if not name:
        return error("Enter student name.")

    if not usn:
        return error("Enter student USN.")

    if len(password) < 6:
        return error("Password must contain at least 6 characters.")

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO users (
                    role, username, password, name,
                    usn, branch, phone, parent_phone, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                "student",
                usn,
                generate_password_hash(password),
                name,
                usn,
                branch,
                phone,
                parent_phone,
                current_time()
            ))

        return jsonify(
            ok=True,
            message="Student account created successfully.",
            username=usn
        )

    except sqlite3.IntegrityError:
        return error("This USN already exists.", 409)


# --------------------------------------------------
# ADMIN: CREATE FACULTY ACCOUNT
# --------------------------------------------------

@app.post("/api/admin/faculty")
@login_required("admin")
def create_faculty():

    data = json_data()

    name = clean(data.get("name"))
    username = clean(data.get("username"))
    password = data.get("password", "")

    if not name or not username:
        return error("Enter faculty name and username.")

    if len(password) < 6:
        return error("Password must contain at least 6 characters.")

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO users (
                    role, username, password, name, created_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                "faculty",
                username,
                generate_password_hash(password),
                name,
                current_time()
            ))

        return jsonify(
            ok=True,
            message="Faculty account created successfully."
        )

    except sqlite3.IntegrityError:
        return error("This username already exists.", 409)


# --------------------------------------------------
# ADMIN: CREATE CLASSROOM
# --------------------------------------------------

@app.post("/api/admin/rooms")
@login_required("admin")
def create_room():

    data = json_data()

    room_no = clean(data.get("room_no")).upper()
    room_name = clean(data.get("room_name"))

    if not room_no or not room_name:
        return error("Enter room number and room name.")

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO rooms (room_no, room_name)
                VALUES (?, ?)
            """, (room_no, room_name))

        return jsonify(
            ok=True,
            message="Classroom created successfully."
        )

    except sqlite3.IntegrityError:
        return error("This classroom number already exists.", 409)


# --------------------------------------------------
# ADMIN: DASHBOARD AND REPORTS
# --------------------------------------------------

@app.get("/api/admin/dashboard")
@login_required("admin")
def admin_dashboard():

    with get_db() as con:

        students = con.execute("""
            SELECT id, name, username, usn, branch,
                   phone, parent_phone, created_at
            FROM users
            WHERE role = 'student'
            ORDER BY name
        """).fetchall()

        faculty = con.execute("""
            SELECT id, name, username, created_at
            FROM users
            WHERE role = 'faculty'
            ORDER BY name
        """).fetchall()

        rooms = con.execute("""
            SELECT id, room_no, room_name
            FROM rooms
            ORDER BY room_no
        """).fetchall()

        records = con.execute("""
            SELECT
                u.name,
                u.usn,
                s.subject,
                r.room_no,
                s.started_at,
                a.status,
                a.marked_at
            FROM attendance a
            JOIN users u ON u.id = a.student_id
            JOIN sessions s ON s.id = a.session_id
            JOIN rooms r ON r.id = s.room_id
            ORDER BY a.id DESC
            LIMIT 500
        """).fetchall()

        counts = con.execute("""
            SELECT
                (SELECT COUNT(*) FROM users
                 WHERE role = 'student') AS students,

                (SELECT COUNT(*) FROM users
                 WHERE role = 'faculty') AS faculty,

                (SELECT COUNT(*) FROM rooms) AS rooms,

                (SELECT COUNT(*) FROM attendance
                 WHERE status = 'Present') AS present,

                (SELECT COUNT(*) FROM attendance
                 WHERE status = 'Absent') AS absent
        """).fetchone()

    return jsonify(
        ok=True,
        counts=dict(counts),
        students=[dict(row) for row in students],
        faculty=[dict(row) for row in faculty],
        rooms=[dict(row) for row in rooms],
        records=[dict(row) for row in records]
    )


# --------------------------------------------------
# FACULTY: DASHBOARD
# --------------------------------------------------

@app.get("/api/faculty/dashboard")
@login_required("faculty")
def faculty_dashboard():

    with get_db() as con:

        rooms = con.execute("""
            SELECT id, room_no, room_name
            FROM rooms
            ORDER BY room_no
        """).fetchall()

        active = con.execute("""
            SELECT
                s.id,
                s.subject,
                s.room_id,
                s.started_at,
                r.room_no,
                r.room_name
            FROM sessions s
            JOIN rooms r ON r.id = s.room_id
            WHERE s.faculty_id = ?
              AND s.ended_at IS NULL
            ORDER BY s.id DESC
            LIMIT 1
        """, (session["user_id"],)).fetchone()

    return jsonify(
        ok=True,
        rooms=[dict(row) for row in rooms],
        active=dict(active) if active else None
    )


# --------------------------------------------------
# FACULTY: START ATTENDANCE SESSION
# --------------------------------------------------

@app.post("/api/faculty/start")
@login_required("faculty")
def start_attendance():

    data = json_data()

    subject = clean(data.get("subject"))
    room_id = data.get("room_id")

    if not subject:
        return error("Enter subject name.")

    try:
        room_id = int(room_id)
    except (ValueError, TypeError):
        return error("Select a valid classroom.")

    with get_db() as con:

        active = con.execute("""
            SELECT id
            FROM sessions
            WHERE faculty_id = ?
              AND ended_at IS NULL
            LIMIT 1
        """, (session["user_id"],)).fetchone()

        if active:
            return error(
                "You already have an active session. Close it first.",
                409
            )

        room = con.execute("""
            SELECT id
            FROM rooms
            WHERE id = ?
        """, (room_id,)).fetchone()

        if not room:
            return error("Selected classroom does not exist.", 404)

        token = secrets.token_urlsafe(32)

        cursor = con.execute("""
            INSERT INTO sessions (
                subject, room_id, faculty_id,
                token, started_at
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            subject,
            room_id,
            session["user_id"],
            token,
            current_time()
        ))

        session_id = cursor.lastrowid

    mark_url = url_for(
        "qr_page",
        session_id=session_id,
        token=token,
        _external=True
    )

    return jsonify(
        ok=True,
        message="Attendance session started.",
        session_id=session_id,
        token=token,
        mark_url=mark_url
    )


# --------------------------------------------------
# QR LINK PAGE
# --------------------------------------------------

@app.get("/qr/<int:session_id>")
def qr_page(session_id):

    token = clean(request.args.get("token"))

    with get_db() as con:
        record = con.execute("""
            SELECT id
            FROM sessions
            WHERE id = ?
              AND token = ?
              AND ended_at IS NULL
        """, (session_id, token)).fetchone()

    if not record:
        return "Invalid or expired attendance QR code.", 404

    return render_template(
        "index.html",
        qr_session=session_id,
        qr_token=token
    )


# --------------------------------------------------
# STUDENT: MARK ATTENDANCE
# --------------------------------------------------

@app.post("/api/mark")
@login_required("student")
def mark_attendance():

    data = json_data()

    try:
        session_id = int(data.get("session_id"))
    except (ValueError, TypeError):
        return error("Invalid attendance session.")

    token = clean(data.get("token"))

    if not token:
        return error("QR token is missing.")

    with get_db() as con:

        record = con.execute("""
            SELECT id
            FROM sessions
            WHERE id = ?
              AND token = ?
              AND ended_at IS NULL
        """, (session_id, token)).fetchone()

        if not record:
            return error("QR code is invalid or attendance is closed.", 400)

        try:
            con.execute("""
                INSERT INTO attendance (
                    session_id, student_id, status, marked_at
                )
                VALUES (?, ?, 'Present', ?)
            """, (
                session_id,
                session["user_id"],
                current_time()
            ))

        except sqlite3.IntegrityError:
            return error("Your attendance is already marked.", 409)

    return jsonify(
        ok=True,
        message="Your attendance has been marked successfully."
    )


# --------------------------------------------------
# FACULTY: SESSION DETAILS
# --------------------------------------------------

@app.get("/api/faculty/session/<int:session_id>")
@login_required("faculty")
def faculty_session_details(session_id):

    with get_db() as con:

        record = con.execute("""
            SELECT id, subject, started_at, ended_at
            FROM sessions
            WHERE id = ? AND faculty_id = ?
        """, (session_id, session["user_id"])).fetchone()

        if not record:
            return error("Attendance session not found.", 404)

        counts = con.execute("""
            SELECT
                SUM(status = 'Present') AS present,
                SUM(status = 'Absent') AS absent
            FROM attendance
            WHERE session_id = ?
        """, (session_id,)).fetchone()

    return jsonify(
        ok=True,
        session=dict(record),
        counts={
            "present": counts["present"] or 0,
            "absent": counts["absent"] or 0
        }
    )


# --------------------------------------------------
# FACULTY: CLOSE ATTENDANCE
# --------------------------------------------------

@app.post("/api/faculty/close/<int:session_id>")
@login_required("faculty")
def close_attendance(session_id):

    with get_db() as con:

        record = con.execute("""
            SELECT id
            FROM sessions
            WHERE id = ?
              AND faculty_id = ?
              AND ended_at IS NULL
        """, (session_id, session["user_id"])).fetchone()

        if not record:
            return error("Active attendance session not found.", 404)

        # Record every student who has not marked attendance as absent.
        con.execute("""
            INSERT OR IGNORE INTO attendance (
                session_id, student_id, status, marked_at
            )
            SELECT ?, id, 'Absent', ?
            FROM users
            WHERE role = 'student'
        """, (session_id, current_time()))

        con.execute("""
            UPDATE sessions
            SET ended_at = ?
            WHERE id = ?
        """, (current_time(), session_id))

        counts = con.execute("""
            SELECT
                SUM(status = 'Present') AS present,
                SUM(status = 'Absent') AS absent
            FROM attendance
            WHERE session_id = ?
        """, (session_id,)).fetchone()

    return jsonify(
        ok=True,
        message="Attendance closed. Absent students recorded.",
        present=counts["present"] or 0,
        absent=counts["absent"] or 0,
        sms_status="SMS provider not configured"
    )


# --------------------------------------------------
# STUDENT: DASHBOARD AND ATTENDANCE HISTORY
# --------------------------------------------------

@app.get("/api/student/dashboard")
@login_required("student")
def student_dashboard():

    student_id = session["user_id"]

    with get_db() as con:

        stats = con.execute("""
            SELECT
                SUM(status = 'Present') AS present,
                SUM(status = 'Absent') AS absent
            FROM attendance
            WHERE student_id = ?
        """, (student_id,)).fetchone()

        history = con.execute("""
            SELECT
                s.subject,
                s.started_at,
                r.room_no,
                r.room_name,
                a.status,
                a.marked_at
            FROM attendance a
            JOIN sessions s ON s.id = a.session_id
            JOIN rooms r ON r.id = s.room_id
            WHERE a.student_id = ?
            ORDER BY s.id DESC
        """, (student_id,)).fetchall()

    return jsonify(
        ok=True,
        stats={
            "present": stats["present"] or 0,
            "absent": stats["absent"] or 0
        },
        history=[dict(row) for row in history]
    )


# --------------------------------------------------
# ERROR HANDLERS
# --------------------------------------------------

@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return error("API endpoint not found.", 404)
    return "Page not found.", 404


@app.errorhandler(500)
def server_error(_):
    if request.path.startswith("/api/"):
        return error("Internal server error. Check the Flask terminal.", 500)
    return "Internal server error.", 500


# --------------------------------------------------
# START SERVER
# --------------------------------------------------

if __name__ == "__main__":
    print("=" * 50)
    print("SMARTATTEND AI BACKEND")
    print("Database:", DATABASE)
    print("Server: http://127.0.0.1:5000")
    print("=" * 50)

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
