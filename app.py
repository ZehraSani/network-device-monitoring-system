import os
from flask import Flask, render_template, request, redirect, url_for, session
import sqlite3
import ipaddress
import time
import subprocess
from datetime import datetime

app = Flask(__name__)

app.secret_key = os.environ.get("FLASK_SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("FLASK_SECRET_KEY environment variable is not set")

DATABASE = "devices.db"


# =========================================================
# DATABASE
# =========================================================

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    # Enable foreign-key support
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


def init_db():

    conn = get_db()

    # -----------------------------------------------------
    # DEVICES TABLE
    # -----------------------------------------------------

    conn.execute("""
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            ip_address TEXT NOT NULL,
            device_type TEXT NOT NULL,
            status TEXT DEFAULT 'Unknown',
            response_time REAL DEFAULT 0,
            last_checked TEXT
        )
    """)

    # Check existing database columns
    columns = conn.execute(
        "PRAGMA table_info(devices)"
    ).fetchall()

    column_names = [
        column["name"] for column in columns
    ]

    # Add last_checked if old database doesn't have it
    if "last_checked" not in column_names:

        conn.execute(
            "ALTER TABLE devices ADD COLUMN last_checked TEXT"
        )

    # -----------------------------------------------------
    # MONITORING HISTORY TABLE
    # -----------------------------------------------------

    conn.execute("""
        CREATE TABLE IF NOT EXISTS monitoring_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            response_time REAL DEFAULT 0,
            checked_at TEXT NOT NULL,
            FOREIGN KEY (device_id)
                REFERENCES devices(id)
                ON DELETE CASCADE
        )
    """)

    conn.commit()
    conn.close()


# =========================================================
# DEVICE PING
# =========================================================

def check_device(ip_address):

    try:

        start_time = time.time()

        result = subprocess.run(
            [
                "ping",
                "-n",
                "1",
                "-w",
                "2000",
                ip_address
            ],
            capture_output=True,
            text=True
        )

        response_time = round(
            (time.time() - start_time) * 1000,
            2
        )

        output = result.stdout.lower()

        target_reply = (
            f"reply from {ip_address.lower()}"
        )

        # Device is online only when the actual
        # target IP replies
        if target_reply in output:

            if "destination host unreachable" not in output:

                return "Online", response_time

        return "Offline", 0

    except Exception:

        return "Offline", 0


# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():

    if "username" in session:

        return redirect(
            url_for("dashboard")
        )

    return redirect(
        url_for("login")
    )


# =========================================================
# LOGIN
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    error = None

    if request.method == "POST":

        username = request.form["username"]
        password = request.form["password"]

        if username == os.environ.get("ADMIN_USERNAME") and password == os.environ.get("ADMIN_PASSWORD"):

            session["username"] = username

            return redirect(
                url_for("dashboard")
            )

        error = "Invalid username or password."

    return render_template(
        "login.html",
        error=error
    )


# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    return redirect(
        url_for("login")
    )


# =========================================================
# DASHBOARD
# =========================================================

@app.route("/dashboard")
def dashboard():

    if "username" not in session:

        return redirect(
            url_for("login")
        )

    conn = get_db()

    devices = conn.execute(
        "SELECT * FROM devices ORDER BY id DESC"
    ).fetchall()

    conn.close()

    # -----------------------------------------------------
    # CALCULATE DEVICE COUNTS
    # -----------------------------------------------------

    total = len(devices)

    online = sum(
        1
        for device in devices
        if device["status"] == "Online"
    )

    offline = sum(
        1
        for device in devices
        if device["status"] == "Offline"
    )

    # -----------------------------------------------------
    # CALCULATE NETWORK HEALTH
    # -----------------------------------------------------

    if total > 0:

        health = round(
            (online / total) * 100
        )

    else:

        health = 0

    # -----------------------------------------------------
    # SEND ALL VALUES TO DASHBOARD
    # -----------------------------------------------------

    return render_template(
        "dashboard.html",
        devices=devices,
        total=total,
        online=online,
        offline=offline,
        health=health
    )


# =========================================================
# ADD DEVICE
# =========================================================

@app.route("/add", methods=["GET", "POST"])
def add_device():

    if "username" not in session:

        return redirect(
            url_for("login")
        )

    error = None

    if request.method == "POST":

        name = request.form["name"].strip()

        ip_address = request.form[
            "ip_address"
        ].strip()

        device_type = request.form[
            "device_type"
        ]

        # -------------------------------------------------
        # VALIDATE IP ADDRESS
        # -------------------------------------------------

        try:

            ipaddress.ip_address(
                ip_address
            )

        except ValueError:

            error = "Please enter a valid IP address."

            return render_template(
                "add_device.html",
                error=error
            )

        # -------------------------------------------------
        # CHECK DEVICE STATUS
        # -------------------------------------------------

        status, response_time = check_device(
            ip_address
        )

        # -------------------------------------------------
        # CURRENT DATE AND TIME
        # -------------------------------------------------

        last_checked = datetime.now().strftime(
            "%d %b %Y, %I:%M:%S %p"
        )

        history_time = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        # -------------------------------------------------
        # SAVE DEVICE
        # -------------------------------------------------

        conn = get_db()

        cursor = conn.execute("""
            INSERT INTO devices
            (
                name,
                ip_address,
                device_type,
                status,
                response_time,
                last_checked
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            name,
            ip_address,
            device_type,
            status,
            response_time,
            last_checked
        ))

        # Get the newly created device ID
        device_id = cursor.lastrowid

        # -------------------------------------------------
        # SAVE FIRST MONITORING RECORD
        # -------------------------------------------------

        conn.execute("""
            INSERT INTO monitoring_history
            (
                device_id,
                status,
                response_time,
                checked_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            device_id,
            status,
            response_time,
            history_time
        ))

        conn.commit()
        conn.close()

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "add_device.html",
        error=error
    )


# =========================================================
# REFRESH DEVICE STATUS
# =========================================================

@app.route("/refresh")
def refresh():

    if "username" not in session:

        return redirect(
            url_for("login")
        )

    conn = get_db()

    devices = conn.execute(
        "SELECT * FROM devices"
    ).fetchall()

    for device in devices:

        # -------------------------------------------------
        # CHECK DEVICE
        # -------------------------------------------------

        status, response_time = check_device(
            device["ip_address"]
        )

        # -------------------------------------------------
        # CURRENT TIME
        # -------------------------------------------------

        last_checked = datetime.now().strftime(
            "%d %b %Y, %I:%M:%S %p"
        )

        history_time = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        # -------------------------------------------------
        # UPDATE DEVICE
        # -------------------------------------------------

        conn.execute("""
            UPDATE devices
            SET
                status = ?,
                response_time = ?,
                last_checked = ?
            WHERE id = ?
        """, (
            status,
            response_time,
            last_checked,
            device["id"]
        ))

        # -------------------------------------------------
        # SAVE MONITORING HISTORY
        # -------------------------------------------------

        conn.execute("""
            INSERT INTO monitoring_history
            (
                device_id,
                status,
                response_time,
                checked_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            device["id"],
            status,
            response_time,
            history_time
        ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("dashboard")
    )


# =========================================================
# MONITORING HISTORY
# =========================================================

@app.route("/history")
def history():

    if "username" not in session:

        return redirect(
            url_for("login")
        )

    conn = get_db()

    # -----------------------------------------------------
    # GET ALL DEVICES
    # -----------------------------------------------------

    devices = conn.execute("""
        SELECT *
        FROM devices
        ORDER BY name
    """).fetchall()

    # -----------------------------------------------------
    # SELECT DEVICE
    # -----------------------------------------------------

    selected_id = request.args.get(
        "device_id",
        type=int
    )

    # If no device is selected,
    # select the first device
    if selected_id is None and devices:

        selected_id = devices[0]["id"]

    selected_device = None
    history_records = []

    # -----------------------------------------------------
    # GET SELECTED DEVICE
    # -----------------------------------------------------

    if selected_id is not None:

        selected_device = conn.execute("""
            SELECT *
            FROM devices
            WHERE id = ?
        """, (
            selected_id,
        )).fetchone()

        # -------------------------------------------------
        # GET MONITORING HISTORY
        # -------------------------------------------------

        history_records = conn.execute("""
            SELECT *
            FROM monitoring_history
            WHERE device_id = ?
            ORDER BY checked_at ASC
        """, (
            selected_id,
        )).fetchall()

    conn.close()

    # -----------------------------------------------------
    # PREPARE GRAPH DATA
    # -----------------------------------------------------

    labels = []

    response_times = []

    statuses = []

    for record in history_records:

        # Convert database time into readable time
        try:

            date_object = datetime.strptime(
                record["checked_at"],
                "%Y-%m-%d %H:%M:%S"
            )

            display_time = date_object.strftime(
                "%d %b %I:%M %p"
            )

        except ValueError:

            display_time = record["checked_at"]

        labels.append(display_time)

        response_times.append(
            record["response_time"]
        )

        statuses.append(
            record["status"]
        )

    # -----------------------------------------------------
    # SEND DATA TO HISTORY PAGE
    # -----------------------------------------------------

    return render_template(
        "history.html",
        devices=devices,
        selected_device=selected_device,
        history_records=history_records,
        labels=labels,
        response_times=response_times,
        statuses=statuses
    )


# =========================================================
# DELETE DEVICE
# =========================================================

@app.route("/delete/<int:device_id>")
def delete_device(device_id):

    if "username" not in session:

        return redirect(
            url_for("login")
        )

    conn = get_db()

    conn.execute(
        "DELETE FROM devices WHERE id = ?",
        (device_id,)
    )

    conn.commit()
    conn.close()

    return redirect(
        url_for("dashboard")
    )


# =========================================================
# RUN APPLICATION
# =========================================================

if __name__ == "__main__":
    app.run(debug=False)
