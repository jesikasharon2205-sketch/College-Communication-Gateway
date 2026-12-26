
from flask import Flask, render_template, request, redirect, url_for
import sqlite3
from datetime import date, datetime

app = Flask(__name__)

DATABASE = "college.db"
ATTENDANCE_LIMIT = 75


# DATABASE CONNECTION
def get_db_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


# CREATE DATABASE TABLES
def create_database():

    connection = get_db_connection()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            register_no TEXT UNIQUE NOT NULL,
            department TEXT NOT NULL,
            year INTEGER NOT NULL,
            semester INTEGER NOT NULL,
            student_phone TEXT NOT NULL,
            parent_phone TEXT NOT NULL,
            email TEXT NOT NULL
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            attendance_date TEXT NOT NULL,
            status TEXT NOT NULL,
            UNIQUE(student_id, attendance_date),
            FOREIGN KEY(student_id) REFERENCES students(id)
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_key TEXT NOT NULL UNIQUE,
            student_id INTEGER NOT NULL,
            recipient TEXT NOT NULL,
            channel TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            FOREIGN KEY(student_id) REFERENCES students(id)
        )
    """)

    connection.commit()
    connection.close()


# DASHBOARD
@app.route("/")
def home():

    connection = get_db_connection()

    total_students = connection.execute(
        "SELECT COUNT(*) FROM students"
    ).fetchone()[0]

    total_alerts = connection.execute(
        "SELECT COUNT(*) FROM notifications"
    ).fetchone()[0]

    connection.close()

    return render_template(
        "dashboard.html",
        total_students=total_students,
        total_alerts=total_alerts
    )


# STUDENT MANAGEMENT
@app.route("/students", methods=["GET", "POST"])
def students():

    connection = get_db_connection()

    if request.method == "POST":

        try:
            connection.execute("""
                INSERT INTO students
                (name, register_no, department, year,
                 semester, student_phone, parent_phone, email)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request.form["name"].strip(),
                request.form["register_no"].strip(),
                request.form["department"].strip(),
                request.form["year"],
                request.form["semester"],
                request.form["student_phone"].strip(),
                request.form["parent_phone"].strip(),
                request.form["email"].strip()
            ))

            connection.commit()

        except sqlite3.IntegrityError:
            connection.close()
            return "Register number already exists!"

        connection.close()
        return redirect(url_for("students"))

    student_list = connection.execute(
        "SELECT * FROM students ORDER BY id DESC"
    ).fetchall()

    connection.close()

    return render_template(
        "students.html",
        students=student_list
    )


# CALCULATE ATTENDANCE
def calculate_attendance(connection, student_id):

    result = connection.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'Present' THEN 1 ELSE 0 END) AS present
        FROM attendance
        WHERE student_id = ?
    """, (student_id,)).fetchone()

    total = result["total"]
    present = result["present"] or 0

    if total == 0:
        return 0

    return round((present / total) * 100, 2)


# GENERATE AUTOMATIC LOW ATTENDANCE ALERT
def generate_attendance_alert(connection, student, percentage):

    if percentage >= ATTENDANCE_LIMIT:
        return

    month = date.today().strftime("%Y-%m")
    student_id = student["id"]

    message = (
        f"Dear {student['name']}, your attendance is "
        f"{percentage}%, which is below the required "
        f"{ATTENDANCE_LIMIT}%. Please contact your class advisor."
    )

    recipients = [
        "Student",
        "Parent"
    ]

    channels = [
        "SMS",
        "WhatsApp",
        "Email"
    ]

    for recipient in recipients:

        for channel in channels:

            event_key = (
                f"attendance-{student_id}-{month}-"
                f"{recipient}-{channel}"
            )

            connection.execute("""
                INSERT OR IGNORE INTO notifications
                (event_key, student_id, recipient, channel,
                 message, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                event_key,
                student_id,
                recipient,
                channel,
                message,
                "Pending",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))

    connection.commit()


# ATTENDANCE MANAGEMENT
@app.route("/attendance", methods=["GET", "POST"])
def attendance():

    connection = get_db_connection()

    if request.method == "POST":

        student_id = request.form["student_id"]
        attendance_date = request.form["attendance_date"]
        status = request.form["status"]

        if status not in ["Present", "Absent"]:
            connection.close()
            return "Invalid attendance status", 400

        student = connection.execute(
            "SELECT * FROM students WHERE id = ?",
            (student_id,)
        ).fetchone()

        if student is None:
            connection.close()
            return "Student not found", 404

        connection.execute("""
            INSERT INTO attendance
            (student_id, attendance_date, status)
            VALUES (?, ?, ?)
            ON CONFLICT(student_id, attendance_date)
            DO UPDATE SET status = excluded.status
        """, (student_id, attendance_date, status))

        connection.commit()

        percentage = calculate_attendance(
            connection, student_id
        )

        generate_attendance_alert(
            connection, student, percentage
        )

        connection.close()

        return redirect(url_for("attendance"))

    student_list = connection.execute(
        "SELECT * FROM students ORDER BY name"
    ).fetchall()

    records = connection.execute("""
        SELECT
            s.id, s.name, s.register_no,
            COUNT(a.id) AS total_days,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END)
            AS present_days
        FROM students s
        LEFT JOIN attendance a ON s.id = a.student_id
        GROUP BY s.id
        ORDER BY s.name
    """).fetchall()

    connection.close()

    attendance_data = []

    for student in records:

        total = student["total_days"]
        present = student["present_days"] or 0

        percentage = (
            round((present / total) * 100, 2)
            if total > 0 else 0
        )

        attendance_data.append({
            "name": student["name"],
            "register_no": student["register_no"],
            "total": total,
            "present": present,
            "percentage": percentage,
            "low": total > 0 and percentage < ATTENDANCE_LIMIT
        })

    return render_template(
        "attendance.html",
        students=student_list,
        records=attendance_data,
        today=date.today().isoformat()
    )


# NOTIFICATION HISTORY
@app.route("/notifications")
def notifications():

    connection = get_db_connection()

    alert_list = connection.execute("""
        SELECT
            notifications.*,
            students.name,
            students.register_no
        FROM notifications
        JOIN students
        ON notifications.student_id = students.id
        ORDER BY notifications.id DESC
    """).fetchall()

    connection.close()

    return render_template(
        "notifications.html",
        notifications=alert_list
    )


if __name__ == "__main__":

    create_database()

    app.run(debug=True)
