
import os
import io
import base64
import sqlite3
import secrets
from datetime import datetime
from functools import wraps

from flask import Flask, request, jsonify, session, render_template
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
import qrcode

load_dotenv()

try:
    from twilio.rest import Client
except ImportError:
    Client = None


app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-secret-key")

DB_PATH = os.path.join(os.path.dirname(__file__), "attendance.db")


# ---------------- DATABASE ----------------

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db():
    with get_db() as con:

        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            full_name TEXT NOT NULL,
            usn TEXT UNIQUE,
            parent_phone TEXT,
            branch TEXT
        );

        CREATE TABLE IF NOT EXISTS rooms(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_number TEXT UNIQUE NOT NULL,
            room_name TEXT
        );

        CREATE TABLE IF NOT EXISTS class_sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            faculty_id INTEGER NOT NULL,
            subject TEXT NOT NULL,
            room_number TEXT NOT NULL,
            token TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            started_at TEXT NOT NULL,
            closed_at TEXT,
            FOREIGN KEY(faculty_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS attendance(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            marked_at TEXT,
            UNIQUE(session_id, student_id),
            FOREIGN KEY(session_id) REFERENCES class_sessions(id),
            FOREIGN KEY(student_id) REFERENCES users(id)
        );
        """)

        demo_users = [
            ("admin", "admin123", "admin", "College Admin",
             None, None, "Administration"),

            ("faculty", "faculty123", "faculty", "Demo Faculty",
             None, None, "AIML"),

            ("1SS23AI001", "student123", "student", "Rahul Kumar",
             "1SS23AI001", os.getenv("DEMO_PARENT_PHONE", ""), "AIML")
        ]

        for username, password, role, name, usn, phone, branch in demo_users:

            existing = con.execute(
                "SELECT id FROM users WHERE username=?",
                (username,)
            ).fetchone()

            if not existing:
                con.execute("""
                    INSERT INTO users
                    (username,password_hash,role,full_name,usn,parent_phone,branch)
                    VALUES(?,?,?,?,?,?,?)
                """, (
                    username,
                    generate_password_hash(password),
                    role,
                    name,
                    usn,
                    phone,
                    branch
                ))

        con.execute("""
            INSERT OR IGNORE INTO rooms(room_number,room_name)
            VALUES('AIML-204','AIML Classroom')
        """)


# ---------------- HELPERS ----------------

def response(message, ok=False, status=200, **extra):
    return jsonify({
        "ok": ok,
        "message": message,
        **extra
    }), status


def login_required(role=None):

    def decorator(function):

        @wraps(function)
        def wrapper(*args, **kwargs):

            if not session.get("user_id"):
                return response("Please login first.", False, 401)

            if role and session.get("role") != role:
                return response("You do not have permission.", False, 403)

            return function(*args, **kwargs)

        return wrapper

    return decorator


def current_time():
    return datetime.now().isoformat(timespec="seconds")


def send_parent_sms(phone, message):

    sid = os.getenv("TWILIO_ACCOUNT_SID")
    token = os.getenv("TWILIO_AUTH_TOKEN")
    sender = os.getenv("TWILIO_FROM_NUMBER")

    if not all([sid, token, sender, phone, Client]):
        print("SMS NOT SENT - Configure Twilio:", phone, message)
        return False

    try:
        client = Client(sid, token)
        client.messages.create(
            body=message,
            from_=sender,
            to=phone
        )
        return True

    except Exception as error:
        print("TWILIO ERROR:", error)
        return False


def get_session_for_faculty(session_id):

    with get_db() as con:
        return con.execute("""
            SELECT * FROM class_sessions
            WHERE id=? AND faculty_id=?
        """, (session_id, session["user_id"])).fetchone()


def mark_student_present(session_id, token, student_id):

    with get_db() as con:

        item = con.execute("""
            SELECT * FROM class_sessions
            WHERE id=?
        """, (session_id,)).fetchone()

        if not item or item["status"] != "active":
            return False, "This attendance session is closed."

        if not secrets.compare_digest(item["token"], token or ""):
            return False, "Invalid classroom QR code."

        student = con.execute("""
            SELECT * FROM users
            WHERE id=? AND role='student'
        """, (student_id,)).fetchone()

        if not student:
            return False, "Student account not found."

        try:
            con.execute("""
                INSERT INTO attendance
                (session_id,student_id,status,marked_at)
                VALUES(?,?,'Present',?)
            """, (session_id, student_id, current_time()))

            return True, "Attendance marked PRESENT in room " + item["room_number"]

        except sqlite3.IntegrityError:
            return False, "Attendance already marked for this class."


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- LOGIN ----------------

@app.route("/api/login", methods=["POST"])
def api_login():

    data = request.get_json(silent=True) or {}

    role = data.get("role", "").strip().lower()
    username = data.get("username", "").strip()
    password = data.get("password", "")

    if not all([role, username, password]):
        return response("Enter all login details.", False, 400)

    with get_db() as con:
        user = con.execute("""
            SELECT * FROM users WHERE username=? AND role=?
        """, (username, role)).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return response("Invalid username or password.", False, 401)

    session.clear()

    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["full_name"] = user["full_name"]

    return jsonify({
        "ok": True,
        "message": "Login successful.",
        "user": {
            "id": user["id"],
            "name": user["full_name"],
            "username": user["username"],
            "role": user["role"]
        }
    })


# ---------------- LOGOUT ----------------

@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return response("Logged out successfully.", True)


# ---------------- ADMIN DASHBOARD ----------------

@app.route("/api/admin/dashboard")
@login_required("admin")
def admin_dashboard():

    with get_db() as con:

        students = con.execute("""
            SELECT * FROM users WHERE role='student'
            ORDER BY full_name
        """).fetchall()

        rooms = con.execute("""
            SELECT * FROM rooms ORDER BY room_number
        """).fetchall()

        records = con.execute("""
            SELECT u.full_name AS student,
                   s.subject,
                   s.room_number AS room,
                   a.status,
                   s.started_at AS date
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            JOIN class_sessions s ON s.id=a.session_id
            ORDER BY a.id DESC
            LIMIT 200
        """).fetchall()

        today = datetime.now().strftime("%Y-%m-%d")

        present = con.execute("""
            SELECT COUNT(*) AS n FROM attendance a
            JOIN class_sessions s ON s.id=a.session_id
            WHERE a.status='Present' AND substr(s.started_at,1,10)=?
        """, (today,)).fetchone()["n"]

        absent = con.execute("""
            SELECT COUNT(*) AS n FROM attendance a
            JOIN class_sessions s ON s.id=a.session_id
            WHERE a.status='Absent' AND substr(s.started_at,1,10)=?
        """, (today,)).fetchone()["n"]

    return jsonify({
        "students": [{
            "name": s["full_name"],
            "usn": s["usn"] or "",
            "branch": s["branch"] or "",
            "phone": s["parent_phone"] or ""
        } for s in students],

        "rooms": [{
            "number": r["room_number"],
            "name": r["room_name"] or ""
        } for r in rooms],

        "records": [{
            "student": r["student"],
            "subject": r["subject"],
            "room": r["room"],
            "status": r["status"],
            "date": r["date"][:10]
        } for r in records],

        "present": present,
        "absent": absent
    })


# ---------------- ADD STUDENT ----------------

@app.route("/api/admin/students", methods=["POST"])
@login_required("admin")
def add_student():

    data = request.get_json(silent=True) or {}

    name = data.get("name", "").strip()
    usn = data.get("usn", "").strip().upper()
    phone = data.get("phone", "").strip()
    branch = data.get("branch", "AIML").strip()
    password = data.get("password", "")

    if not all([name, usn, password]):
        return response("Name, USN and password are required.", False, 400)

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO users
                (username,password_hash,role,full_name,usn,parent_phone,branch)
                VALUES(?,?,'student',?,?,?,?)
            """, (
                usn,
                generate_password_hash(password),
                name,
                usn,
                phone,
                branch
            ))

        return response("Student added successfully.", True)

    except sqlite3.IntegrityError:
        return response("This USN already exists.", False, 409)


# ---------------- ADD CLASSROOM ----------------

@app.route("/api/admin/rooms", methods=["POST"])
@login_required("admin")
def add_room():

    data = request.get_json(silent=True) or {}

    number = data.get("number", "").strip().upper()
    name = data.get("name", "").strip()

    if not number:
        return response("Enter classroom number.", False, 400)

    try:
        with get_db() as con:
            con.execute("""
                INSERT INTO rooms(room_number,room_name)
                VALUES(?,?)
            """, (number, name))

        return response("Classroom registered successfully.", True)

    except sqlite3.IntegrityError:
        return response("Room number already exists.", False, 409)


# ---------------- FACULTY DASHBOARD ----------------

@app.route("/api/faculty/dashboard")
@login_required("faculty")
def faculty_dashboard():

    with get_db() as con:

        rooms = con.execute("""
            SELECT * FROM rooms ORDER BY room_number
        """).fetchall()

        active = con.execute("""
            SELECT * FROM class_sessions
            WHERE faculty_id=? AND status='active'
            ORDER BY id DESC LIMIT 1
        """, (session["user_id"],)).fetchone()

    return jsonify({
        "rooms": [{
            "number": r["room_number"],
            "name": r["room_name"] or ""
        } for r in rooms],

        "active": ({
            "id": active["id"],
            "subject": active["subject"],
            "room": active["room_number"]
        } if active else None)
    })


# ---------------- START ATTENDANCE ----------------

@app.route("/api/faculty/start", methods=["POST"])
@login_required("faculty")
def faculty_start():

    data = request.get_json(silent=True) or {}

    subject = data.get("subject", "").strip()
    room = data.get("room", "").strip().upper()

    if not subject or not room:
        return response("Enter subject and room.", False, 400)

    with get_db() as con:

        valid_room = con.execute("""
            SELECT id FROM rooms WHERE room_number=?
        """, (room,)).fetchone()

        active = con.execute("""
            SELECT id FROM class_sessions
            WHERE faculty_id=? AND status='active'
        """, (session["user_id"],)).fetchone()

        if not valid_room:
            return response("Classroom is not registered.", False, 404)

        if active:
            return response("Close your current session first.", False, 409)

        token = secrets.token_urlsafe(32)

        cur = con.execute("""
            INSERT INTO class_sessions
            (faculty_id,subject,room_number,token,status,started_at)
            VALUES(?,?,?,?,'active',?)
        """, (
            session["user_id"],
            subject,
            room,
            token,
            current_time()
        ))

        session_id = cur.lastrowid

    return jsonify({
        "ok": True,
        "message": "Attendance session started.",
        "session": {
            "id": session_id,
            "subject": subject,
            "room": room
        }
    })


# ---------------- SESSION DETAILS AND QR ----------------

@app.route("/api/faculty/session/<int:session_id>")
@login_required("faculty")
def faculty_session(session_id):

    with get_db() as con:

        item = get_session_for_faculty(session_id)

        if not item:
            return response("Session not found.", False, 404)

        if item["status"] != "active":
            return response("Session is closed.", False, 400)

        students = con.execute("""
            SELECT u.full_name,u.usn,a.marked_at
            FROM attendance a
            JOIN users u ON u.id=a.student_id
            WHERE a.session_id=? AND a.status='Present'
            ORDER BY u.full_name
        """, (session_id,)).fetchall()

    qr_path = f"/qr-mark/{session_id}?token={item['token']}"

    public_base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

    if public_base:
        qr_url = public_base + qr_path
    else:
        qr_url = request.url_root.rstrip("/") + qr_path

    qr = qrcode.make(qr_url)
    buffer = io.BytesIO()
    qr.save(buffer, format="PNG")

    qr_data = "data:image/png;base64," + base64.b64encode(
        buffer.getvalue()
    ).decode()

    return jsonify({
        "session": {
            "id": item["id"],
            "subject": item["subject"],
            "room": item["room_number"],
            "status": item["status"]
        },

        "qr_data": qr_data,

        "present": [{
            "name": s["full_name"],
            "usn": s["usn"],
            "time": s["marked_at"][11:16] if s["marked_at"] else ""
        } for s in students]
    })


# ---------------- MARK ATTENDANCE ----------------

@app.route("/api/mark", methods=["POST"])
@login_required("student")
def api_mark():

    data = request.get_json(silent=True) or {}

    try:
        session_id = int(data.get("session_id"))
    except (TypeError, ValueError):
        return response("Invalid session ID.", False, 400)

    token = data.get("token", "")

    ok, message = mark_student_present(
        session_id,
        token,
        session["user_id"]
    )

    return response(message, ok, 200 if ok else 400)


# ---------------- QR LINK ----------------

@app.route("/qr-mark/<int:session_id>")
@login_required("student")
def qr_mark(session_id):

    token = request.args.get("token", "")

    ok, message = mark_student_present(
        session_id,
        token,
        session["user_id"]
    )

    return response(message, ok, 200 if ok else 400)


# ---------------- CLOSE SESSION ----------------

@app.route("/api/faculty/close/<int:session_id>", methods=["POST"])
@login_required("faculty")
def close_session(session_id):

    with get_db() as con:

        item = con.execute("""
            SELECT * FROM class_sessions
            WHERE id=? AND faculty_id=? AND status='active'
        """, (session_id, session["user_id"])).fetchone()

        if not item:
            return response("Active session not found.", False, 404)

        students = con.execute("""
            SELECT * FROM users WHERE role='student'
        """).fetchall()

        present_ids = {
            row["student_id"]
            for row in con.execute("""
                SELECT student_id FROM attendance
                WHERE session_id=? AND status='Present'
            """, (session_id,)).fetchall()
        }

        absent_count = 0
        sms_attempts = 0

        for student in students:

            if student["id"] not in present_ids:

                con.execute("""
                    INSERT OR IGNORE INTO attendance
                    (session_id,student_id,status,marked_at)
                    VALUES(?,?,'Absent',NULL)
                """, (session_id, student["id"]))

                absent_count += 1

                phone = student["parent_phone"]

                if phone:
                    text = (
                        f"Attendance Alert: {student['full_name']} "
                        f"({student['usn']}) was marked ABSENT for "
                        f"{item['subject']} in room {item['room_number']}."
                    )

                    send_parent_sms(phone, text)
                    sms_attempts += 1

        con.execute("""
            UPDATE class_sessions
            SET status='closed',closed_at=?
            WHERE id=?
        """, (current_time(), session_id))

    return response(
        f"Session closed. {absent_count} absent records processed. "
        f"{sms_attempts} parent SMS attempts made. Check server logs "
        "and Twilio status to confirm delivery.",
        True
    )


# ---------------- STUDENT DASHBOARD ----------------

@app.route("/api/student/dashboard")
@login_required("student")
def student_dashboard():

    with get_db() as con:

        records = con.execute("""
            SELECT a.status,a.marked_at,
                   s.subject,s.room_number,s.started_at
            FROM attendance a
            JOIN class_sessions s ON s.id=a.session_id
            WHERE a.student_id=?
            ORDER BY a.id DESC
            LIMIT 100
        """, (session["user_id"],)).fetchall()

        present = sum(1 for r in records if r["status"] == "Present")
        absent = sum(1 for r in records if r["status"] == "Absent")

    return jsonify({
        "present": present,
        "absent": absent,

        "records": [{
            "subject": r["subject"],
            "room": r["room_number"],
            "date": r["started_at"][:10],
            "status": r["status"]
        } for r in records]
    })


# ---------------- HEALTH CHECK ----------------

@app.route("/health")
def health():
    return jsonify({
        "status": "running",
        "application": "SmartAttend AI"
    })


# ---------------- RUN APPLICATION ----------------

if __name__ == "__main__":

    init_db()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True
    )
