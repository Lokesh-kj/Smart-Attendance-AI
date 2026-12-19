
import numpy as np
from sklearn.ensemble import RandomForestClassifier, IsolationForest


def risk_label(rate):
    if rate < 65:
        return "High"
    if rate < 80:
        return "Medium"
    return "Low"


def build_student_features(records):
    """
    records: list of dictionaries containing student_id and status.
    Returns student attendance statistics.
    """
    grouped = {}

    for record in records:
        sid = record["student_id"]
        grouped.setdefault(sid, []).append(record["status"])

    features = {}

    for sid, statuses in grouped.items():
        total = len(statuses)
        present = sum(x == "Present" for x in statuses)
        absent = total - present
        rate = (present / total * 100) if total else 0

        consecutive_absences = 0
        for status in reversed(statuses):
            if status == "Absent":
                consecutive_absences += 1
            else:
                break

        features[sid] = {
            "total": total,
            "present": present,
            "absent": absent,
            "rate": round(rate, 2),
            "consecutive_absences": consecutive_absences
        }

    return features


def predict_attendance_risk(records):
    """
    Learns from historical student-session records.
    It does not invent a prediction when there is not enough data.
    """
    stats = build_student_features(records)

    training_x = []
    training_y = []

    # Build chronological historical examples for each student.
    grouped = {}
    for record in records:
        grouped.setdefault(record["student_id"], []).append(record["status"])

    for statuses in grouped.values():
        previous = []
        for status in statuses:
            if len(previous) >= 2:
                total = len(previous)
                present = previous.count("Present")
                rate = present / total * 100
                recent_rate = previous[-5:].count("Present") / min(5, total) * 100

                training_x.append([
                    rate,
                    recent_rate,
                    total,
                    previous[-3:].count("Absent"),
                    len(previous)
                ])
                training_y.append(1 if status == "Absent" else 0)

            previous.append(status)

    if len(training_y) < 20 or len(set(training_y)) < 2:
        return {
            "model_status": "Collecting training data",
            "message": "At least 20 historical examples with both present and absent outcomes are required.",
            "students": []
        }

    model = RandomForestClassifier(
        n_estimators=150,
        max_depth=6,
        random_state=42,
        class_weight="balanced"
    )
    model.fit(np.array(training_x), np.array(training_y))

    predictions = []

    for sid, item in stats.items():
        if item["total"] < 2:
            continue

        recent_statuses = grouped[sid]
        recent_rate = (
            recent_statuses[-5:].count("Present")
            / min(5, len(recent_statuses)) * 100
        )

        sample = [[
            item["rate"],
            recent_rate,
            item["total"],
            item["consecutive_absences"],
            item["total"]
        ]]

        risk = float(model.predict_proba(sample)[0][
            list(model.classes_).index(1)
        ]) * 100

        predictions.append({
            "student_id": sid,
            "attendance_rate": item["rate"],
            "risk_percent": round(risk, 1),
            "risk": "High" if risk >= 70 else (
                "Medium" if risk >= 40 else "Low"
            )
        })

    return {
        "model_status": "Trained",
        "message": "Predictions are estimates from historical attendance, not certainty.",
        "students": sorted(
            predictions,
            key=lambda x: x["risk_percent"],
            reverse=True
        )
    }


def detect_anomalies(records):
    stats = build_student_features(records)

    if len(stats) < 10:
        return {
            "model_status": "Collecting data",
            "message": "At least 10 students with attendance records are needed.",
            "students": []
        }

    student_ids = list(stats.keys())

    x = np.array([
        [
            stats[sid]["rate"],
            stats[sid]["total"],
            stats[sid]["consecutive_absences"],
            stats[sid]["absent"]
        ]
        for sid in student_ids
    ])

    model = IsolationForest(
        contamination=0.15,
        random_state=42
    )
    labels = model.fit_predict(x)

    results = []

    for index, sid in enumerate(student_ids):
        if labels[index] == -1:
            results.append({
                "student_id": sid,
                "attendance_rate": stats[sid]["rate"],
                "reason": "Unusual attendance pattern; manual review recommended."
            })

    return {
        "model_status": "Analyzed",
        "message": "Anomaly flags are not proof of fraud or misconduct.",
        "students": results
    }


def attendance_assistant(question, students, records):
    q = question.lower().strip()

    if not q:
        return "Please enter an attendance question."

    present = sum(r["status"] == "Present" for r in records)
    absent = sum(r["status"] == "Absent" for r in records)

    if "how many" in q and ("student" in q or "total" in q):
        return f"There are {len(students)} registered students."

    if "absent" in q:
        return f"There are {absent} absent attendance records in the available report."

    if "present" in q:
        return f"There are {present} present attendance records in the available report."

    if "low" in q or "risk" in q:
        low = []
        grouped = build_student_features(records)

        for student in students:
            item = grouped.get(student["id"])
            if item and item["rate"] < 75:
                low.append(
                    f'{student["name"]} ({student["usn"]}): {item["rate"]}%'
                )

        return (
            "Students below 75% attendance: " + "; ".join(low)
            if low else "No students below 75% in the available records."
        )

    return (
        "I can answer questions about total students, present records, "
        "absent records and students with low attendance."
    )
