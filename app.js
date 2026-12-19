
const $ = id => document.getElementById(id);

async function api(url, method="GET", body=null) {
    const options = {
        method,
        headers: {"Content-Type":"application/json"}
    };

    if(body) options.body = JSON.stringify(body);

    let response;

    try {
        response = await fetch(url, options);
    } catch(error) {
        throw new Error("Cannot connect to Flask. Open http://127.0.0.1:5000");
    }

    const data = await response.json();

    if(!response.ok) {
        throw new Error(data.error || "Request failed");
    }

    return data;
}

function message(id, text, error=false) {
    $(id).textContent = text;
    $(id).style.color = error ? "red" : "green";
}

function showPage(page) {
    ["login","admin","faculty","student"].forEach(p => {
        $(p+"-view").classList.add("hidden");
    });

    $(page+"-view").classList.remove("hidden");
}

async function login() {
    try {
        const d = await api("/api/login","POST",{
            role:$("role").value,
            username:$("username").value.trim(),
            password:$("password").value
        });

        $("welcome").textContent = "Welcome "+d.name;
        $("logout").classList.remove("hidden");

        if(d.role==="admin") {
            showPage("admin");
            await loadAdmin();
        }

        if(d.role==="faculty") {
            showPage("faculty");
            await loadFaculty();
        }

        if(d.role==="student") {
            showPage("student");
            await loadStudent();
        }

    } catch(e) {
        message("login-msg",e.message,true);
    }
}

async function logout() {
    await api("/api/logout","POST",{});
    $("logout").classList.add("hidden");
    $("welcome").textContent="";
    showPage("login");
}

async function createStudent() {
    try {
        const d = await api("/api/admin/students","POST",{
            name:$("s-name").value,
            usn:$("s-usn").value,
            password:$("s-pass").value,
            branch:$("s-branch").value,
            phone:$("s-phone").value,
            parent_phone:$("p-phone").value
        });

        message("student-msg",d.message);
        await loadAdmin();

    } catch(e) {
        message("student-msg",e.message,true);
    }
}

async function createFaculty() {
    try {
        const d = await api("/api/admin/faculty","POST",{
            name:$("f-name").value,
            username:$("f-user").value,
            password:$("f-pass").value
        });

        message("faculty-msg",d.message);

    } catch(e) {
        message("faculty-msg",e.message,true);
    }
}

async function createRoom() {
    try {
        const d = await api("/api/admin/rooms","POST",{
            room_no:$("room-no").value,
            room_name:$("room-name").value
        });

        message("room-msg",d.message);
        await loadAdmin();

    } catch(e) {
        message("room-msg",e.message,true);
    }
}

async function loadAdmin() {
    try {
        const d = await api("/api/admin/dashboard");

        $("admin-stats").innerHTML =
            `Students: ${d.counts.students} |
             Rooms: ${d.counts.rooms} |
             Present: ${d.counts.present} |
             Absent: ${d.counts.absent}`;

        $("student-list").innerHTML = d.students.map(s =>
            `<p>${s.name} — ${s.usn} — ${s.branch || ""}</p>`
        ).join("");

        $("admin-records").innerHTML = d.records.map(r =>
            `<p>${r.name} — ${r.usn} — ${r.subject} — ${r.status}</p>`
        ).join("");

    } catch(e) {
        alert(e.message);
    }
}

async function loadFaculty() {
    try {
        const d = await api("/api/faculty/dashboard");

        $("room-select").innerHTML = d.rooms.map(r =>
            `<option value="${r.id}">${r.room_no} - ${r.room_name}</option>`
        ).join("");

        if(d.active) {
            activeSession = d.active.id;
            $("active-box").classList.remove("hidden");
        }

    } catch(e) {
        alert(e.message);
    }
}

let activeSession = null;

async function startAttendance() {
    try {
        const d = await api("/api/faculty/start","POST",{
            subject:$("subject").value,
            room_id:$("room-select").value
        });

        activeSession = d.session_id;

        $("active-box").classList.remove("hidden");
        $("active-info").textContent =
            "Session "+d.session_id+" - "+$("subject").value;

        $("qr").src =
            "https://api.qrserver.com/v1/create-qr-code/?size=250x250&data="+
            encodeURIComponent(d.mark_url);

        message("faculty-msg","Attendance started successfully");

    } catch(e) {
        message("faculty-msg",e.message,true);
    }
}

async function closeAttendance() {
    try {
        const d = await api(
            "/api/faculty/close/"+activeSession,
            "POST",
            {}
        );

        message("faculty-msg",d.message);
        $("active-box").classList.add("hidden");
        activeSession = null;

    } catch(e) {
        message("faculty-msg",e.message,true);
    }
}

async function loadStudent() {
    const d = await api("/api/student/dashboard");

    $("student-stats").textContent =
        "Present: "+d.stats.present+
        " | Absent: "+d.stats.absent;

    $("student-history").innerHTML = d.history.map(r =>
        `<p>${r.subject} | ${r.room_no} | ${r.status}</p>`
    ).join("");
}

let scanner = null;

async function startScanner() {
    try {
        if(!window.Html5Qrcode) {
            throw new Error("Scanner library not loaded");
        }

        if(!scanner) {
            scanner = new Html5Qrcode("reader");
        }

        await scanner.start(
            {facingMode:"environment"},
            {fps:10,qrbox:220},
            async decoded => {
                try {
                    const u = new URL(decoded);
                    const match = u.pathname.match(/qr\/(\d+)/);
                    const token = u.searchParams.get("token");

                    if(!match || !token) {
                        throw new Error("Invalid attendance QR");
                    }

                    const d = await api("/api/mark","POST",{
                        session_id:Number(match[1]),
                        token:token
                    });

                    message("scan-msg",d.message);
                    await stopScanner();
                    await loadStudent();

                } catch(e) {
                    message("scan-msg",e.message,true);
                }
            }
        );

    } catch(e) {
        message("scan-msg",e.message,true);
    }
}

async function stopScanner() {
    if(scanner && scanner.isScanning) {
        await scanner.stop();
    }
}

window.addEventListener("DOMContentLoaded",async()=>{
    try {
        const d = await api("/api/me");

        if(d.logged_in) {
            $("welcome").textContent = "Welcome "+d.name;
            $("logout").classList.remove("hidden");

            if(d.role==="admin") {
                showPage("admin");
                await loadAdmin();
            } else if(d.role==="faculty") {
                showPage("faculty");
                await loadFaculty();
            } else {
                showPage("student");
                await loadStudent();
            }
        }
    } catch(e) {}
});
