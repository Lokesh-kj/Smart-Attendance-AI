
import os
import sqlite3
import secrets
from datetime import datetime
from functools import wraps

from flask import Flask, render_template, request, jsonify, session, url_for
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-secret-key")

DB = "attendance.db"


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def initialize():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            name TEXT NOT NULL,
            usn TEXT,
            branch TEXT,
            phone TEXT,
            parent_phone TEXT
        );

        CREATE TABLE IF NOT EXISTS rooms(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_no TEXT UNIQUE NOT NULL,
            room_name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            room_id INTEGER NOT NULL,
            faculty_id INTEGER NOT NULL,
            token TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT
        );

        CREATE TABLE IF NOT EXISTS attendance(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            marked_at TEXT,
            UNIQUE(session_id, student_id)
        );
        """)

        demo = [
            ("admin", "admin", "admin123", "Administrator"),
            ("faculty", "faculty", "faculty123", "Demo Faculty"),
            ("student", "1SS23AI001", "student123", "Demo Student")
        ]

        for role, username, password, name in demo:
            con.execute("""
                INSERT OR IGNORE INTO users
                (role, username, password, name, usn, branch)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                role, username,
                generate_password_hash(password),
                name,
                username if role == "student" else None,
                "AIML" if role == "student" else None
            ))

        con.execute("""
            INSERT OR IGNORE INTO rooms(room_no,room_name)
            VALUES('A101','Classroom A101')
        """)


def required(*roles):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return jsonify(error="Please login first"), 401

            if roles and session.get("role") not in roles:
                return jsonify(error="Permission denied"), 403

            return function(*args, **kwargs)
        return wrapper
    return decorator


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/api/me")
def me():
    if not session.get("user_id"):
        return jsonify(logged_in=False)

    return jsonify(
        logged_in=True,
        role=session["role"],
        name=session["name"]
    )


@app.post("/api/login")
def login():
    data = request.get_json() or {}

    role = data.get("role", "").strip().lower()
    username = data.get("username", "").strip()
    password = data.get("password", "")

    with connect() as con:
        user = con.execute("""
            SELECT * FROM users
            WHERE username=? AND role=?
        """, (username, role)).fetchone()

    if not user or not check_password_hash(user["password"], password):
        return jsonify(error="Invalid username or password"), 401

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


# ADMIN: CREATE STUDENT
@app.post("/api/admin/students")
@required("admin")
def create_student():
    d = request.get_json() or {}

    name = d.get("name", "").strip()
    usn = d.get("usn", "").strip().upper()
    password = d.get("password", "")

    if not name or not usn or len(password) < 6:
        return jsonify(
            error="Enter name, USN and password of at least 6 characters"
        ), 400

    try:
        with connect() as con:
            con.execute("""
                INSERT INTO users
                (role,username,password,name,usn,branch,phone,parent_phone)
                VALUES('student',?,?,?,?,?,?,?)
            """, (
                usn,
                generate_password_hash(password),
                name,
                usn,
                d.get("branch", ""),
                d.get("phone", ""),
                d.get("parent_phone", "")
            ))

        return jsonify(ok=True, message="Student account created")

    except sqlite3.IntegrityError:
        return jsonify(error="USN already exists"), 409


# ADMIN: CREATE FACULTY
@app.post("/api/admin/faculty")
@required("admin")
def create_faculty():
    d = request.get_json() or {}

    name = d.get("name", "").strip()
    username = d.get("username", "").strip()
    password = d.get("password", "")

    if not name or not username or len(password) < 6:
        return jsonify(error="Enter valid details and password"), 400

    try:
        with connect() as con:
            con.execute("""
                INSERT INTO users(role,username,password,name)
                VALUES('faculty',?,?,?)
            """, (
                username,
                generate_password_hash(password),
                name
            ))

        return jsonify(ok=True, message="Faculty account created")

    except sqlite3.IntegrityError:
        return jsonify(error="Username already exists"), 409


# ADMIN: ADD CLASSROOM
@app.post("/api/admin/rooms")
@required("admin")
def create_room():
    d = request.get_json() or {}

    try:
        with connect() as con:
            con.execute("""
                INSERT INTO rooms(room_no,room_name)
                VALUES(?,?)
            """, (
                d["room_no"].strip().upper(),
                d["room_name"].strip()
            ))

        return jsonify(ok=True, message="Classroom added")

    except (sqlite3.IntegrityError, KeyError):
        return jsonify(error="Invalid or duplicate room"), 400


@app.get("/api/admin/dashboard")
@required("admin")
def admin_dashboard():
    with connect() as con:
        students = con.execute("""
            SELECT id,name,username,usn,branch,parent_phone
            FROM users WHERE role='student'
        """).fetchall()

        rooms = con.execute("SELECT * FROM rooms").fetchall()

        records = con.execute("""
            SELECT u.name,u.usn,s.subject,s.started_at,a.status
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            JOIN sessions s ON s.id=a.session_id
            ORDER BY a.id DESC
        """).fetchall()

        counts = con.execute("""
            SELECT
            (SELECT COUNT(*) FROM users WHERE role='student') students,
            (SELECT COUNT(*) FROM rooms) rooms,
            (SELECT COUNT(*) FROM attendance WHERE status='Present') present,
            (SELECT COUNT(*) FROM attendance WHERE status='Absent') absent
        """).fetchone()

    return jsonify(
        students=[dict(x) for x in students],
        rooms=[dict(x) for x in rooms],
        records=[dict(x) for x in records],
        counts=dict(counts)
    )


@app.get("/api/faculty/dashboard")
@required("faculty")
def faculty_dashboard():
    with connect() as con:
        rooms = con.execute("SELECT * FROM rooms").fetchall()

        active = con.execute("""
            SELECT * FROM sessions
            WHERE faculty_id=? AND ended_at IS NULL
            ORDER BY id DESC LIMIT 1
        """, (session["user_id"],)).fetchone()

    return jsonify(
        rooms=[dict(x) for x in rooms],
        active=dict(active) if active else None
    )


@app.post("/api/faculty/start")
@required("faculty")
def start_attendance():
    d = request.get_json() or {}

    subject = d.get("subject", "").strip()
    room_id = d.get("room_id")

    if not subject or not room_id:
        return jsonify(error="Enter subject and classroom"), 400

    token = secrets.token_urlsafe(24)

    with connect() as con:
        active = con.execute("""
            SELECT id FROM sessions
            WHERE faculty_id=? AND ended_at IS NULL
        """, (session["user_id"],)).fetchone()

        if active:
            return jsonify(error="Close your previous session first"), 409

        room = con.execute(
            "SELECT id FROM rooms WHERE id=?", (room_id,)
        ).fetchone()

        if not room:
            return jsonify(error="Classroom not found"), 404

        cur = con.execute("""
            INSERT INTO sessions
            (subject,room_id,faculty_id,token,started_at)
            VALUES(?,?,?,?,?)
        """, (
            subject, room_id, session["user_id"],
            token, datetime.now().isoformat()
        ))

        sid = cur.lastrowid

    return jsonify(
        ok=True,
        session_id=sid,
        token=token,
        mark_url=url_for(
            "qr_page", session_id=sid, token=token,
            _external=True
        )
    )


@app.get("/qr/<int:session_id>")
def qr_page(session_id):
    token = request.args.get("token", "")

    with connect() as con:
        record = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND token=? AND ended_at IS NULL
        """, (session_id, token)).fetchone()

    if not record:
        return "Invalid or expired QR", 404

    return render_template(
        "index.html",
        qr_session=session_id,
        qr_token=token
    )


@app.post("/api/mark")
@required("student")
def mark_attendance():
    d = request.get_json() or {}

    with connect() as con:
        record = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND token=? AND ended_at IS NULL
        """, (d.get("session_id"), d.get("token"))).fetchone()

        if not record:
            return jsonify(error="Invalid or closed QR"), 400

        try:
            con.execute("""
                INSERT INTO attendance
                (session_id,student_id,status,marked_at)
                VALUES(?,?,'Present',?)
            """, (
                record["id"],
                session["user_id"],
                datetime.now().isoformat()
            ))
        except sqlite3.IntegrityError:
            return jsonify(error="Attendance already marked"), 409

    return jsonify(ok=True, message="Attendance marked successfully")


@app.post("/api/faculty/close/<int:sid>")
@required("faculty")
def close_attendance(sid):
    with connect() as con:
        record = con.execute("""
            SELECT id FROM sessions
            WHERE id=? AND faculty_id=? AND ended_at IS NULL
        """, (sid, session["user_id"])).fetchone()

        if not record:
            return jsonify(error="Session not found"), 404

        con.execute("""
            UPDATE sessions SET ended_at=? WHERE id=?
        """, (datetime.now().isoformat(), sid))

        con.execute("""
            INSERT OR IGNORE INTO attendance
            (session_id,student_id,status)
            SELECT ?,id,'Absent'
            FROM users WHERE role='student'
        """, (sid,))

    return jsonify(
        ok=True,
        message="Attendance closed and absentees recorded. SMS needs provider setup."
    )


@app.get("/api/student/dashboard")
@required("student")
def student_dashboard():
    with connect() as con:
        stats = con.execute("""
            SELECT
            SUM(status='Present') present,
            SUM(status='Absent') absent
            FROM attendance WHERE student_id=?
        """, (session["user_id"],)).fetchone()

        history = con.execute("""
            SELECT s.subject,s.started_at,r.room_no,a.status
            FROM attendance a
            JOIN sessions s ON s.id=a.session_id
            JOIN rooms r ON r.id=s.room_id
            WHERE a.student_id=?
            ORDER BY a.id DESC
        """, (session["user_id"],)).fetchall()

    return jsonify(
        stats={
            "present": stats["present"] or 0,
            "absent": stats["absent"] or 0
        },
        history=[dict(x) for x in history]
    )


@app.get("/health")
def health():
    return jsonify(status="running")


if __name__ == "__main__":
    initialize()
    app.run(debug=True, host="0.0.0.0", port=5000)
