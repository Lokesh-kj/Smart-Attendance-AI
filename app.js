
const $ = id => document.getElementById(id);
let activeSession = null;
let scanner = null;
let chart = null;
let scanning = false;

function safe(v) {
    return String(v ?? "").replace(/[&<>"']/g, c => ({
        "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
    })[c]);
}

async function api(path, method="GET", data=null) {
    const options = {
        method,
        credentials:"same-origin",
        headers:{"Content-Type":"application/json"}
    };
    if (data !== null) options.body = JSON.stringify(data);

    let response;
    try {
        response = await fetch(path, options);
    } catch {
        throw new Error("Cannot connect to the server.");
    }

    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Request failed.");
    return result;
}

function message(id, value, bad=false) {
    const el = $(id);
    if (!el) return;
    el.textContent = value;
    el.className = "message " + (bad ? "error" : "success");
}

function showPage(name) {
    ["login","admin","faculty","student"].forEach(p =>
        $(p+"-view").classList.add("hidden")
    );
    $(name+"-view").classList.remove("hidden");
}

function stat(label,value) {
    return `<div class="stat"><span>${safe(label)}</span><strong>${safe(value)}</strong></div>`;
}


// LOGIN

async function login(e) {
    e.preventDefault();
    try {
        const r = await api("/api/login","POST",{
            role:$("role").value,
            username:$("username").value.trim(),
            password:$("password").value
        });

        $("welcome").textContent = r.name;
        $("logout").classList.remove("hidden");
        $("password").value = "";

        if (r.role==="admin") {
            showPage("admin");
            await loadAdmin();
        } else if (r.role==="faculty") {
            showPage("faculty");
            await loadFaculty();
        } else {
            showPage("student");
            await loadStudent();
        }
    } catch(err) {
        message("login-msg",err.message,true);
    }
}

async function logout() {
    await stopScanner();
    await api("/api/logout","POST",{});
    activeSession = null;
    $("welcome").textContent = "";
    $("logout").classList.add("hidden");
    showPage("login");
}


// ADMIN

async function loadAdmin() {
    try {
        const r = await api("/api/admin/dashboard");
        const c = r.counts;

        $("admin-stats").innerHTML =
            stat("Students",c.students)+
            stat("Faculty",c.faculty)+
            stat("Classrooms",c.rooms)+
            stat("Present",c.present)+
            stat("Absent",c.absent);

        $("student-list").innerHTML = r.students.map(s=>`
            <tr><td>${safe(s.name)}</td><td>${safe(s.usn)}</td>
            <td>${safe(s.branch)}</td><td>${safe(s.parent_phone)}</td></tr>
        `).join("") || "<tr><td colspan='4'>No students.</td></tr>";

        $("faculty-list").innerHTML = r.faculty.map(f=>`
            <tr><td>${safe(f.name)}</td><td>${safe(f.username)}</td></tr>
        `).join("") || "<tr><td colspan='2'>No faculty.</td></tr>";

        $("room-list").innerHTML = r.rooms.map(x=>`
            <p class="room">${safe(x.room_no)} — ${safe(x.room_name)}</p>
        `).join("");

        $("admin-records").innerHTML = r.records.map(x=>`
            <tr><td>${safe(x.name)}</td><td>${safe(x.usn)}</td>
            <td>${safe(x.subject)}</td><td>${safe(x.room_no)}</td>
            <td>${safe(x.status)}</td><td>${safe(x.started_at)}</td></tr>
        `).join("") || "<tr><td colspan='6'>No records yet.</td></tr>";

        drawChart(c.present,c.absent);
    } catch(e) {
        alert(e.message);
    }
}

async function createStudent(e) {
    e.preventDefault();
    try {
        const r = await api("/api/admin/students","POST",{
            name:$("s-name").value,
            usn:$("s-usn").value,
            password:$("s-pass").value,
            branch:$("s-branch").value,
            phone:$("s-phone").value,
            parent_phone:$("p-phone").value
        });
        message("student-msg",r.message+" Login USN: "+r.username);
        $("student-form").reset();
        await loadAdmin();
    } catch(e) {
        message("student-msg",e.message,true);
    }
}

async function createFaculty(e) {
    e.preventDefault();
    try {
        const r = await api("/api/admin/faculty","POST",{
            name:$("f-name").value,
            username:$("f-user").value,
            password:$("f-pass").value
        });
        message("faculty-msg",r.message);
        $("faculty-form").reset();
        await loadAdmin();
    } catch(e) {
        message("faculty-msg",e.message,true);
    }
}

async function createRoom(e) {
    e.preventDefault();
    try {
        const r = await api("/api/admin/rooms","POST",{
            room_no:$("room-no").value,
            room_name:$("room-name").value
        });
        message("room-msg",r.message);
        $("room-form").reset();
        await loadAdmin();
    } catch(e) {
        message("room-msg",e.message,true);
    }
}


// AI DASHBOARD

function drawChart(present,absent) {
    if (!window.Chart) return;
    if (chart) chart.destroy();

    chart = new Chart($("attendance-chart"),{
        type:"doughnut",
        data:{
            labels:["Present","Absent"],
            datasets:[{data:[present,absent]}]
        },
        options:{responsive:true}
    });
}

async function runAI() {
    $("ai-status").textContent = "Running local machine learning models...";
    try {
        const r = await api("/api/ai/insights");

        $("ai-status").textContent =
            r.risk.model_status + ": " + r.risk.message;

        $("risk-list").innerHTML =
            r.risk.students.map(x=>`
                <tr>
                    <td>${safe(x.name)}</td>
                    <td>${safe(x.attendance_rate)}%</td>
                    <td>${safe(x.risk_percent)}%</td>
                    <td><span class="risk ${safe(x.risk.toLowerCase())}">${safe(x.risk)}</span></td>
                </tr>
            `).join("") ||
            `<tr><td colspan="4">${safe(r.risk.message)}</td></tr>`;

        $("anomaly-list").innerHTML =
            `<p>${safe(r.anomalies.message)}</p>`+
            (r.anomalies.students.map(x=>`
                <p class="warning">${safe(x.name)} — ${safe(x.reason)}</p>
            `).join("") || "<p>No unusual patterns flagged.</p>");
    } catch(e) {
        $("ai-status").textContent = e.message;
    }
}

async function askAssistant(e) {
    e.preventDefault();
    $("assistant-answer").textContent = "Thinking...";
    try {
        const r = await api("/api/ai/assistant","POST",{
            question:$("assistant-question").value
        });
        $("assistant-answer").textContent = r.answer;
    } catch(e) {
        $("assistant-answer").textContent = e.message;
    }
}


// FACULTY

async function loadFaculty() {
    try {
        const r = await api("/api/faculty/dashboard");
        $("room-select").innerHTML =
            `<option value="">Select classroom</option>`+
            r.rooms.map(x=>`
                <option value="${x.id}">${safe(x.room_no)} - ${safe(x.room_name)}</option>
            `).join("");

        if (r.active) {
            activeSession = r.active.id;
            $("active-info").textContent =
                r.active.subject+" | "+r.active.room_no;
            $("active-box").classList.remove("hidden");
            await refreshSession();
        } else {
            activeSession = null;
            $("active-box").classList.add("hidden");
        }
    } catch(e) {
        alert(e.message);
    }
}

async function startSession(e) {
    e.preventDefault();
    try {
        const r = await api("/api/faculty/start","POST",{
            subject:$("subject").value,
            room_id:$("room-select").value
        });
        activeSession = r.session_id;
        $("active-info").textContent = $("subject").value;
        $("qr").src =
            "https://api.qrserver.com/v1/create-qr-code/?size=280x280&data="+
            encodeURIComponent(r.qr_url);
        $("active-box").classList.remove("hidden");
        message("faculty-start-msg","Attendance session started.");
        await refreshSession();
    } catch(e) {
        message("faculty-start-msg",e.message,true);
    }
}

async function refreshSession() {
    if (!activeSession) return;
    try {
        const r = await api("/api/faculty/session/"+activeSession);
        $("live-counts").textContent =
            "Present: "+r.counts.present+" | Absent: "+r.counts.absent;
    } catch(e) {
        $("live-counts").textContent = e.message;
    }
}

async function closeSession() {
    if (!activeSession) return;
    if (!confirm("Close attendance and mark remaining students absent?")) return;

    try {
        const r = await api("/api/faculty/close/"+activeSession,"POST",{});
        message("close-msg",r.message+
            " Present: "+r.present+" | Absent: "+r.absent);
        activeSession = null;
        $("active-box").classList.add("hidden");
    } catch(e) {
        message("close-msg",e.message,true);
    }
}


// STUDENT

async function loadStudent() {
    try {
        const r = await api("/api/student/dashboard");
        $("student-stats").innerHTML =
            stat("Present",r.stats.present)+stat("Absent",r.stats.absent);

        $("student-history").innerHTML = r.history.map(x=>`
            <tr><td>${safe(x.subject)}</td><td>${safe(x.room_no)}</td>
            <td>${safe(x.status)}</td><td>${safe(x.started_at)}</td></tr>
        `).join("") || "<tr><td colspan='4'>No attendance history.</td></tr>";
    } catch(e) {
        alert(e.message);
    }
}


// QR SCANNER

async function startScanner() {
    try {
        if (!window.Html5Qrcode) throw new Error("Scanner library did not load.");
        if (!window.isSecureContext) throw new Error("Camera requires HTTPS or localhost.");

        if (!scanner) scanner = new Html5Qrcode("reader");
        if (scanning) return;

        await scanner.start(
            {facingMode:"environment"},
            {fps:10,qrbox:{width:230,height:230}},
            async decoded => {
                try {
                    const url = new URL(decoded);
                    const match = url.pathname.match(/\/qr\/(\d+)/);
                    const token = url.searchParams.get("token");

                    if (!match || !token) throw new Error("Invalid QR code.");

                    const r = await api("/api/mark","POST",{
                        session_id:Number(match[1]),token
                    });
                    message("scan-msg",r.message);
                    await stopScanner();
                    await loadStudent();
                } catch(e) {
                    message("scan-msg",e.message,true);
                }
            }
        );
        scanning = true;
        message("scan-msg","Camera started. Scan the faculty QR.");
    } catch(e) {
        message("scan-msg",e.message,true);
    }
}

async function stopScanner() {
    if (scanner && scanning) {
        await scanner.stop();
        scanning = false;
    }
}


// STARTUP

document.addEventListener("DOMContentLoaded",async()=>{
    $("login-form").addEventListener("submit",login);
    $("student-form").addEventListener("submit",createStudent);
    $("faculty-form").addEventListener("submit",createFaculty);
    $("room-form").addEventListener("submit",createRoom);
    $("assistant-form").addEventListener("submit",askAssistant);
    $("start-form").addEventListener("submit",startSession);

    $("load-ai").addEventListener("click",runAI);
    $("refresh-session").addEventListener("click",refreshSession);
    $("close-attendance").addEventListener("click",closeSession);
    $("start-scanner").addEventListener("click",startScanner);
    $("stop-scanner").addEventListener("click",stopScanner);
    $("logout").addEventListener("click",logout);

    try {
        const r = await api("/api/me");
        if (!r.logged_in) return;

        $("welcome").textContent = r.name;
        $("logout").classList.remove("hidden");

        if (r.role==="admin") {
            showPage("admin");
            await loadAdmin();
        } else if (r.role==="faculty") {
            showPage("faculty");
            await loadFaculty();
        } else {
            showPage("student");
            await loadStudent();
        }
    } catch(e) {
        console.log(e.message);
    }
});
