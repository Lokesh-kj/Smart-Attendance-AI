
const $ = id => document.getElementById(id);

let activeSessionId = null;
let scanner = null;
let scannerBusy = false;

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;",
        '"': "&quot;", "'": "&#039;"
    })[char]);
}

async function api(path, method = "GET", body = null) {
    const options = {
        method,
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" }
    };

    if (body !== null) {
        options.body = JSON.stringify(body);
    }

    let response;
    try {
        response = await fetch(path, options);
    } catch {
        throw new Error("Cannot contact the backend. Check the website connection.");
    }

    let result;
    try {
        result = await response.json();
    } catch {
        throw new Error("Server returned an invalid response.");
    }

    if (!response.ok) {
        throw new Error(result.error || "Request failed.");
    }

    return result;
}

function showMessage(id, message, isError = false) {
    const element = $(id);
    if (!element) return;
    element.textContent = message;
    element.className = "message " + (isError ? "error" : "success");
}

function showPage(page) {
    ["login", "admin", "faculty", "student"].forEach(name => {
        $(name + "-view").classList.add("hidden");
    });
    $(page + "-view").classList.remove("hidden");
}

function statCard(label, value) {
    return `<div class="stat-card"><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}</strong></div>`;
}

async function login(event) {
    if (event) event.preventDefault();

    try {
        const result = await api("/api/login", "POST", {
            role: $("role").value,
            username: $("username").value.trim(),
            password: $("password").value
        });

        $("welcome").textContent = result.name;
        $("logout").classList.remove("hidden");
        $("password").value = "";
        showMessage("login-msg", "Login successful.");

        if (result.role === "admin") {
            showPage("admin");
            await loadAdmin();
        } else if (result.role === "faculty") {
            showPage("faculty");
            await loadFaculty();
        } else {
            showPage("student");
            await loadStudent();
        }
    } catch (error) {
        showMessage("login-msg", error.message, true);
    }
}

async function logout() {
    try {
        await stopScanner();
        await api("/api/logout", "POST", {});
        activeSessionId = null;
        $("welcome").textContent = "";
        $("logout").classList.add("hidden");
        showPage("login");
        showMessage("login-msg", "You have logged out.");
    } catch (error) {
        alert(error.message);
    }
}


// ---------------- ADMIN ----------------

async function loadAdmin() {
    try {
        const result = await api("/api/admin/dashboard");

        const c = result.counts;
        $("admin-stats").innerHTML =
            statCard("Students", c.students) +
            statCard("Faculty", c.faculty) +
            statCard("Classrooms", c.rooms) +
            statCard("Present", c.present) +
            statCard("Absent", c.absent);

        $("student-list").innerHTML = result.students.map(s => `
            <tr>
                <td>${escapeHTML(s.name)}</td>
                <td>${escapeHTML(s.usn)}</td>
                <td>${escapeHTML(s.branch)}</td>
                <td>${escapeHTML(s.parent_phone)}</td>
            </tr>
        `).join("") || `<tr><td colspan="4">No students added.</td></tr>`;

        $("faculty-list").innerHTML = result.faculty.map(f => `
            <tr><td>${escapeHTML(f.name)}</td><td>${escapeHTML(f.username)}</td></tr>
        `).join("") || `<tr><td colspan="2">No faculty accounts.</td></tr>`;

        $("room-list").innerHTML = result.rooms.map(r => `
            <p class="room-item"><b>${escapeHTML(r.room_no)}</b> — ${escapeHTML(r.room_name)}</p>
        `).join("") || "No classrooms added.";

        $("admin-records").innerHTML = result.records.map(r => `
            <tr>
                <td>${escapeHTML(r.name)}</td>
                <td>${escapeHTML(r.usn)}</td>
                <td>${escapeHTML(r.subject)}</td>
                <td>${escapeHTML(r.room_no)}</td>
                <td><span class="status ${r.status === "Present" ? "present" : "absent"}">${escapeHTML(r.status)}</span></td>
                <td>${escapeHTML(r.started_at)}</td>
            </tr>
        `).join("") || `<tr><td colspan="6">No attendance records yet.</td></tr>`;

    } catch (error) {
        alert(error.message);
    }
}

async function createStudent(event) {
    event.preventDefault();

    try {
        const result = await api("/api/admin/students", "POST", {
            name: $("s-name").value,
            usn: $("s-usn").value,
            password: $("s-pass").value,
            branch: $("s-branch").value,
            phone: $("s-phone").value,
            parent_phone: $("p-phone").value
        });

        showMessage("student-msg", result.message + " Login USN: " + result.username);
        $("student-form").reset();
        await loadAdmin();
    } catch (error) {
        showMessage("student-msg", error.message, true);
    }
}

async function createFaculty(event) {
    event.preventDefault();

    try {
        const result = await api("/api/admin/faculty", "POST", {
            name: $("f-name").value,
            username: $("f-user").value,
            password: $("f-pass").value
        });

        showMessage("admin-faculty-msg", result.message);
        $("faculty-form").reset();
        await loadAdmin();
    } catch (error) {
        showMessage("admin-faculty-msg", error.message, true);
    }
}

async function createRoom(event) {
    event.preventDefault();

    try {
        const result = await api("/api/admin/rooms", "POST", {
            room_no: $("room-no").value,
            room_name: $("room-name").value
        });

        showMessage("room-msg", result.message);
        $("room-form").reset();
        await loadAdmin();
    } catch (error) {
        showMessage("room-msg", error.message, true);
    }
}


// ---------------- FACULTY ----------------

async function loadFaculty() {
    try {
        const result = await api("/api/faculty/dashboard");

        $("room-select").innerHTML =
            `<option value="">Select classroom</option>` +
            result.rooms.map(room => `
                <option value="${room.id}">
                    ${escapeHTML(room.room_no)} - ${escapeHTML(room.room_name)}
                </option>
            `).join("");

        if (result.active) {
            activeSessionId = result.active.id;
            $("active-info").textContent =
                result.active.subject + " | " + result.active.room_no;
            $("active-box").classList.remove("hidden");
            await refreshSession();
        } else {
            activeSessionId = null;
            $("active-box").classList.add("hidden");
        }
    } catch (error) {
        alert(error.message);
    }
}

async function startAttendance(event) {
    event.preventDefault();

    try {
        const result = await api("/api/faculty/start", "POST", {
            subject: $("subject").value,
            room_id: $("room-select").value
        });

        activeSessionId = result.session_id;
        $("active-info").textContent =
            $("subject").value + " | Session " + result.session_id;

        $("qr").src =
            "https://api.qrserver.com/v1/create-qr-code/?size=280x280&data=" +
            encodeURIComponent(result.mark_url);

        $("active-box").classList.remove("hidden");
        showMessage("faculty-msg", "Attendance started. Display this QR to students.");
        await refreshSession();
    } catch (error) {
        showMessage("faculty-msg", error.message, true);
    }
}

async function refreshSession() {
    if (!activeSessionId) return;

    try {
        const result = await api("/api/faculty/session/" + activeSessionId);
        $("live-counts").textContent =
            "Present: " + result.counts.present +
            " | Absent: " + result.counts.absent;
    } catch (error) {
        $("live-counts").textContent = error.message;
    }
}

async function closeAttendance() {
    if (!activeSessionId) return;

    if (!confirm("Close this attendance session and mark remaining students absent?")) {
        return;
    }

    try {
        const result = await api(
            "/api/faculty/close/" + activeSessionId,
            "POST",
            {}
        );

        showMessage(
            "close-msg",
            result.message + " Present: " + result.present +
            ", Absent: " + result.absent +
            ". SMS sent: " + result.sms_sent +
            ", SMS failed/not configured: " + result.sms_failed
        );

        activeSessionId = null;
        $("active-box").classList.add("hidden");
    } catch (error) {
        showMessage("close-msg", error.message, true);
    }
}


// ---------------- STUDENT ----------------

async function loadStudent() {
    try {
        const result = await api("/api/student/dashboard");

        $("student-stats").innerHTML =
            statCard("Present", result.stats.present) +
            statCard("Absent", result.stats.absent);

        $("student-history").innerHTML = result.history.map(r => `
            <tr>
                <td>${escapeHTML(r.subject)}</td>
                <td>${escapeHTML(r.room_no)}</td>
                <td><span class="status ${r.status === "Present" ? "present" : "absent"}">${escapeHTML(r.status)}</span></td>
                <td>${escapeHTML(r.started_at)}</td>
            </tr>
        `).join("") || `<tr><td colspan="4">No attendance history.</td></tr>`;
    } catch (error) {
        alert(error.message);
    }
}


// ---------------- QR SCANNER ----------------

async function startScanner() {
    try {
        if (!window.Html5Qrcode) {
            throw new Error("QR scanner library did not load. Check your internet connection.");
        }

        if (!window.isSecureContext) {
            throw new Error("Camera scanning needs HTTPS or localhost.");
        }

        if (!scanner) {
            scanner = new Html5Qrcode("reader");
        }

        if (scanner.isScanning) return;

        scannerBusy = false;

        await scanner.start(
            { facingMode: "environment" },
            { fps: 10, qrbox: { width: 230, height: 230 } },
            async decodedText => {
                if (scannerBusy) return;
                scannerBusy = true;

                try {
                    const url = new URL(decodedText);
                    const match = url.pathname.match(/\/qr\/(\d+)/);
                    const token = url.searchParams.get("token");

                    if (!match || !token) {
                        throw new Error("This is not a valid attendance QR.");
                    }

                    const result = await api("/api/mark", "POST", {
                        session_id: Number(match[1]),
                        token: token
                    });

                    showMessage("scan-msg", result.message);
                    await stopScanner();
                    await loadStudent();
                } catch (error) {
                    showMessage("scan-msg", error.message, true);
                    scannerBusy = false;
                }
            }
        );

        showMessage("scan-msg", "Camera started. Point it at the faculty QR code.");
    } catch (error) {
        showMessage("scan-msg", error.message, true);
    }
}

async function stopScanner() {
    if (scanner && scanner.isScanning) {
        await scanner.stop();
    }
}


// ---------------- STARTUP ----------------

document.addEventListener("DOMContentLoaded", async () => {
    $("login-form").addEventListener("submit", login);
    $("student-form").addEventListener("submit", createStudent);
    $("faculty-form").addEventListener("submit", createFaculty);
    $("room-form").addEventListener("submit", createRoom);
    $("start-form").addEventListener("submit", startAttendance);

    $("start-scanner").addEventListener("click", startScanner);
    $("stop-scanner").addEventListener("click", stopScanner);
    $("close-attendance").addEventListener("click", closeAttendance);
    $("refresh-session").addEventListener("click", refreshSession);

    try {
        const result = await api("/api/me");

        if (!result.logged_in) return;

        $("welcome").textContent = result.name;
        $("logout").classList.remove("hidden");

        if (result.role === "admin") {
            showPage("admin");
            await loadAdmin();
        } else if (result.role === "faculty") {
            showPage("faculty");
            await loadFaculty();
        } else {
            showPage("student");
            await loadStudent();
        }
    } catch (error) {
        console.error(error);
    }
});
