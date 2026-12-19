
"use strict";

let currentUser = null;
let activeSession = null;
let scanner = null;
let refreshTimer = null;
let scanning = false;


// ---------------- API CONNECTION ----------------

async function api(url, options = {}) {

    const response = await fetch(url, {
        ...options,
        credentials: "same-origin",
        headers: {
            "Content-Type": "application/json",
            ...(options.headers || {})
        }
    });

    const data = await response.json().catch(() => ({}));

    if (!response.ok || data.ok === false) {
        throw new Error(data.message || "Something went wrong.");
    }

    return data;
}


// ---------------- SAFE HTML ----------------

function escapeHTML(value) {

    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}


// ---------------- PAGE CONTROL ----------------

function showPage(page) {

    document.querySelectorAll(".page").forEach(element => {
        element.classList.remove("active");
    });

    const target = document.getElementById(page + "-page");

    if (target) {
        target.classList.add("active");
    }
}


// ---------------- LOGIN ----------------

async function login() {

    const role = document.getElementById("login-role").value;
    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    const output = document.getElementById("login-message");

    if (!username || !password) {
        output.textContent = "Enter username and password.";
        return;
    }

    output.textContent = "Checking login...";

    try {

        const data = await api("/api/login", {
            method: "POST",
            body: JSON.stringify({
                role,
                username,
                password
            })
        });

        currentUser = data.user;

        document.getElementById("user-display").textContent =
            currentUser.name;

        document.getElementById("logout-btn")
            .classList.remove("hidden");

        output.textContent = "";

        if (role === "admin") {
            showPage("admin");
            await loadAdmin();
        }

        if (role === "faculty") {
            showPage("faculty");
            await loadFaculty();
        }

        if (role === "student") {
            showPage("student");
            await loadStudent();
        }

    } catch (error) {

        output.textContent = error.message;

    }
}


// ---------------- LOGOUT ----------------

async function logout() {

    await stopScanner();

    clearInterval(refreshTimer);
    refreshTimer = null;

    try {
        await api("/api/logout", {
            method: "POST",
            body: JSON.stringify({})
        });
    } catch (error) {
        console.error(error);
    }

    currentUser = null;
    activeSession = null;

    document.getElementById("user-display").textContent = "";

    document.getElementById("logout-btn")
        .classList.add("hidden");

    document.getElementById("username").value = "";
    document.getElementById("password").value = "";

    showPage("login");
}


// ---------------- ADMIN DASHBOARD ----------------

async function loadAdmin() {

    try {

        const data = await api("/api/admin/dashboard");

        document.getElementById("student-count").textContent =
            data.students.length;

        document.getElementById("room-count").textContent =
            data.rooms.length;

        document.getElementById("present-count").textContent =
            data.present;

        document.getElementById("absent-count").textContent =
            data.absent;


        // STUDENT TABLE

        document.getElementById("admin-students").innerHTML =
            data.students.map(student => `
                <tr>
                    <td>${escapeHTML(student.name)}</td>
                    <td>${escapeHTML(student.usn)}</td>
                    <td>${escapeHTML(student.branch)}</td>
                    <td>${escapeHTML(student.phone || "-")}</td>
                </tr>
            `).join("") ||
            '<tr><td colspan="4">No students found.</td></tr>';


        // ROOM LIST

        document.getElementById("room-list").innerHTML =
            data.rooms.map(room => `
                <div class="notice">
                    <b>${escapeHTML(room.number)}</b>
                    - ${escapeHTML(room.name)}
                </div>
            `).join("") ||
            "<p>No classrooms registered.</p>";


        // ATTENDANCE TABLE

        document.getElementById("admin-records").innerHTML =
            data.records.map(record => `
                <tr>
                    <td>${escapeHTML(record.student)}</td>
                    <td>${escapeHTML(record.subject)}</td>
                    <td>${escapeHTML(record.room)}</td>
                    <td>
                        <span class="badge ${
                            record.status === "Present" ? "present" : "absent"
                        }">
                            ${escapeHTML(record.status)}
                        </span>
                    </td>
                    <td>${escapeHTML(record.date)}</td>
                </tr>
            `).join("") ||
            '<tr><td colspan="5">No attendance records.</td></tr>';

    } catch (error) {

        alert("Admin dashboard: " + error.message);

    }
}


// ---------------- ADD STUDENT ----------------

async function addStudent() {

    const payload = {
        name: document.getElementById("new-name").value.trim(),
        usn: document.getElementById("new-usn").value.trim(),
        phone: document.getElementById("new-phone").value.trim(),
        branch: document.getElementById("new-branch").value.trim(),
        password: document.getElementById("new-password").value
    };

    if (!payload.name || !payload.usn || !payload.password) {
        alert("Enter student name, USN and password.");
        return;
    }

    try {

        const data = await api("/api/admin/students", {
            method: "POST",
            body: JSON.stringify(payload)
        });

        alert(data.message);

        document.getElementById("new-name").value = "";
        document.getElementById("new-usn").value = "";
        document.getElementById("new-phone").value = "";

        await loadAdmin();

    } catch (error) {

        alert(error.message);

    }
}


// ---------------- ADD CLASSROOM ----------------

async function addRoom() {

    const payload = {
        number: document.getElementById("new-room").value.trim(),
        name: document.getElementById("new-room-name").value.trim()
    };

    if (!payload.number) {
        alert("Enter room number.");
        return;
    }

    try {

        const data = await api("/api/admin/rooms", {
            method: "POST",
            body: JSON.stringify(payload)
        });

        alert(data.message);

        document.getElementById("new-room").value = "";
        document.getElementById("new-room-name").value = "";

        await loadAdmin();

        // Refresh faculty room selection
        await loadFaculty();

        showPage("admin");

    } catch (error) {

        alert(error.message);

    }
}


// ---------------- FACULTY DASHBOARD ----------------

async function loadFaculty() {

    try {

        const data = await api("/api/faculty/dashboard");

        const select = document.getElementById("faculty-room");

        const previousValue = select.value;

        select.innerHTML = `
            <option value="">Select Classroom</option>
            ${data.rooms.map(room => `
                <option value="${escapeHTML(room.number)}">
                    ${escapeHTML(room.number)} - ${escapeHTML(room.name)}
                </option>
            `).join("")}
        `;

        if (data.rooms.some(r => r.number === previousValue)) {
            select.value = previousValue;
        }

        if (data.active) {

            activeSession = data.active;

            showActiveSession(data.active);

            await loadSession();

            startRefresh();

        } else {

            activeSession = null;

            clearInterval(refreshTimer);

            document.getElementById("active-session").innerHTML =
                "<p>No active session. Start a new class.</p>";

        }

    } catch (error) {

        alert("Faculty dashboard: " + error.message);

    }
}


// ---------------- ACTIVE SESSION DISPLAY ----------------

function showActiveSession(item) {

    document.getElementById("active-session").innerHTML = `
        <div class="notice">
            <h3>${escapeHTML(item.subject)}</h3>
            <p>Room: ${escapeHTML(item.room)}</p>
            <p>Status: Active</p>
            <br>
            <button class="primary" onclick="openSessionPage()">
                Open QR Session
            </button>
        </div>
    `;

}


function openSessionPage() {

    showPage("session");

    loadSession();

}


// ---------------- START ATTENDANCE ----------------

async function startAttendance() {

    const subject = document.getElementById("subject").value.trim();

    const room = document.getElementById("faculty-room").value;

    if (!subject || !room) {
        alert("Enter subject and select classroom.");
        return;
    }

    try {

        const data = await api("/api/faculty/start", {
            method: "POST",
            body: JSON.stringify({
                subject,
                room
            })
        });

        activeSession = data.session;

        document.getElementById("subject").value = "";

        showPage("session");

        await loadSession();

        startRefresh();

    } catch (error) {

        alert(error.message);

    }
}


// ---------------- LOAD QR SESSION ----------------

async function loadSession() {

    if (!activeSession) return;

    try {

        const data = await api(
            "/api/faculty/session/" + activeSession.id
        );

        document.getElementById("session-subject").textContent =
            data.session.subject;

        document.getElementById("session-room").textContent =
            data.session.room;

        document.getElementById("qr-image").src =
            data.qr_data;

        document.getElementById("session-status").textContent =
            "Attendance session is active.";

        const rows = data.present.map(student => `
            <tr>
                <td>${escapeHTML(student.name)}</td>
                <td>${escapeHTML(student.usn)}</td>
                <td>${escapeHTML(student.time || "-")}</td>
            </tr>
        `).join("");

        const empty = `
            <tr>
                <td colspan="3">Waiting for students...</td>
            </tr>
        `;

        document.getElementById("session-present").innerHTML =
            rows || empty;

        document.getElementById("faculty-present").innerHTML =
            rows || empty;

    } catch (error) {

        console.error("Session refresh:", error.message);

    }
}


// ---------------- AUTOMATIC REFRESH ----------------

function startRefresh() {

    clearInterval(refreshTimer);

    refreshTimer = setInterval(() => {

        if (activeSession) {
            loadSession();
        }

    }, 5000);

}


// ---------------- CLOSE ATTENDANCE ----------------

async function closeAttendance() {

    if (!activeSession) {
        alert("No active session.");
        return;
    }

    const confirmed = confirm(
        "Close attendance? Students without a present mark will be marked absent and parent SMS attempts will begin."
    );

    if (!confirmed) return;

    try {

        const data = await api(
            "/api/faculty/close/" + activeSession.id,
            {
                method: "POST",
                body: JSON.stringify({})
            }
        );

        alert(data.message);

        clearInterval(refreshTimer);

        activeSession = null;

        showPage("faculty");

        await loadFaculty();

    } catch (error) {

        alert(error.message);

    }
}


// ---------------- STUDENT DASHBOARD ----------------

async function loadStudent() {

    try {

        const data = await api("/api/student/dashboard");

        document.getElementById("my-present").textContent =
            data.present;

        document.getElementById("my-absent").textContent =
            data.absent;

        document.getElementById("student-history").innerHTML =
            data.records.map(record => `
                <div class="notice">
                    <b>${escapeHTML(record.subject)}</b>
                    <br>
                    Room: ${escapeHTML(record.room)}
                    <br>
                    Date: ${escapeHTML(record.date)}
                    <br>
                    Status:
                    <span class="badge ${
                        record.status === "Present" ? "present" : "absent"
                    }">
                        ${escapeHTML(record.status)}
                    </span>
                </div>
            `).join("") ||
            "<p>No attendance records available.</p>";

    } catch (error) {

        alert("Student dashboard: " + error.message);

    }
}


// ---------------- QR SCANNER ----------------

async function startScanner() {

    if (scanning) return;

    if (typeof Html5Qrcode === "undefined") {
        message("QR scanner library could not load.");
        return;
    }

    try {

        scanner = new Html5Qrcode("reader");

        scanning = true;

        message("Starting camera...");

        await scanner.start(

            { facingMode: "environment" },

            {
                fps: 10,
                qrbox: {
                    width: 230,
                    height: 230
                }
            },

            async decodedText => {

                if (!scanning) return;

                try {

                    const qrURL = new URL(decodedText);

                    const match = qrURL.pathname.match(
                        /\/qr-mark\/(\d+)/
                    );

                    const token = qrURL.searchParams.get("token");

                    if (!match || !token) {
                        message("Invalid SmartAttend QR code.");
                        return;
                    }

                    await stopScanner();

                    const data = await api("/api/mark", {
                        method: "POST",
                        body: JSON.stringify({
                            session_id: Number(match[1]),
                            token
                        })
                    });

                    message(data.message);

                    await loadStudent();

                } catch (error) {

                    message(error.message);

                }

            }

        );

        message("Camera active. Scan the classroom QR.");

    } catch (error) {

        scanning = false;
        scanner = null;

        message(
            "Camera error. Allow camera access and open the website through localhost or HTTPS."
        );

    }
}


// ---------------- STOP SCANNER ----------------

async function stopScanner() {

    if (!scanner) {
        scanning = false;
        return;
    }

    try {

        if (scanning) {
            await scanner.stop();
        }

        scanner.clear();

    } catch (error) {

        console.error(error);

    }

    scanner = null;
    scanning = false;

}


// ---------------- SCANNER MESSAGE ----------------

function message(text) {

    const output = document.getElementById("message");

    if (output) {
        output.textContent = text;
    }

}


// ---------------- INITIAL PAGE ----------------

document.addEventListener("DOMContentLoaded", () => {

    showPage("login");

    document.getElementById("username").focus();

    // Enter key submits login
    document.getElementById("password").addEventListener(
        "keydown",
        event => {
            if (event.key === "Enter") {
                login();
            }
        }
    );

});
