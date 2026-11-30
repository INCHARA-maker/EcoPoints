
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
import sqlite3
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

DATABASE = os.environ.get("DATABASE_PATH", "ecopoints.db")

# Cash reward rates in rupees per item
CASH_RATES = {
    "Mobile Phone": 50,
    "Laptop": 100,
    "Battery": 20,
    "Keyboard": 30,
    "Mouse": 15,
    "Monitor": 60,
    "Other": 10
}

ITEMS = list(CASH_RATES.keys())


# ---------------- DATABASE ----------------

def get_db():
    con = sqlite3.connect(DATABASE)
    con.row_factory = sqlite3.Row
    return con


def get_columns(con, table_name):
    return {
        row["name"]
        for row in con.execute(
            f"PRAGMA table_info({table_name})"
        ).fetchall()
    }


def init_db():
    con = get_db()

    # Users table
    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            points INTEGER DEFAULT 0,
            is_admin INTEGER DEFAULT 0
        )
    """)

    # Requests table
    con.execute("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            item TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            location TEXT NOT NULL,
            points INTEGER DEFAULT 0,
            status TEXT DEFAULT 'Pending',
            estimated_cash REAL NOT NULL DEFAULT 0,
            cash_amount REAL NOT NULL DEFAULT 0,
            payment_status TEXT NOT NULL DEFAULT 'Not Paid',
            payment_date TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # Add missing columns to an existing users table
    user_columns = get_columns(con, "users")

    if "is_admin" not in user_columns:
        con.execute("""
            ALTER TABLE users
            ADD COLUMN is_admin INTEGER DEFAULT 0
        """)

    # Add missing columns to an existing requests table
    request_columns = get_columns(con, "requests")

    if "estimated_cash" not in request_columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN estimated_cash REAL NOT NULL DEFAULT 0
        """)

    if "cash_amount" not in request_columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN cash_amount REAL NOT NULL DEFAULT 0
        """)

    if "payment_status" not in request_columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN payment_status TEXT NOT NULL DEFAULT 'Not Paid'
        """)

    if "payment_date" not in request_columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN payment_date TEXT
        """)

    # Create admin account if it does not already exist
    admin_email = "admin@ecopoints.com"
    admin = con.execute(
        "SELECT id FROM users WHERE email = ?",
        (admin_email,)
    ).fetchone()

    if admin is None:
        con.execute("""
            INSERT INTO users (name, email, password, is_admin)
            VALUES (?, ?, ?, 1)
        """, (
            "Admin",
            admin_email,
            generate_password_hash("Admin@123")
        ))
    else:
        con.execute(
            "UPDATE users SET is_admin = 1 WHERE email = ?",
            (admin_email,)
        )

    con.commit()
    con.close()


# ---------------- LOGIN PROTECTION ----------------

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "error")
            return redirect(url_for("login"))

        if not session.get("is_admin"):
            flash("Admin access required.", "error")
            return redirect(url_for("dashboard"))

        return f(*args, **kwargs)
    return wrapper


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- REGISTER ----------------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("Please fill all fields.", "error")
            return redirect(url_for("register"))

        con = get_db()

        existing_user = con.execute(
            "SELECT id FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        if existing_user:
            con.close()
            flash("Email already registered. Please login.", "error")
            return redirect(url_for("login"))

        columns = get_columns(con, "users")

        if "points" in columns:
            con.execute("""
                INSERT INTO users (name, email, password, points)
                VALUES (?, ?, ?, 0)
            """, (
                name,
                email,
                generate_password_hash(password)
            ))
        else:
            con.execute("""
                INSERT INTO users (name, email, password)
                VALUES (?, ?, ?)
            """, (
                name,
                email,
                generate_password_hash(password)
            ))

        con.commit()
        con.close()

        flash("Registration successful. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


# ---------------- LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        con = get_db()

        user = con.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,)
        ).fetchone()

        con.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["is_admin"] = bool(user["is_admin"])

            if session["is_admin"]:
                return redirect(url_for("admin"))

            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    return render_template("login.html")


# ---------------- USER DASHBOARD ----------------

@app.route("/dashboard")
@login_required
def dashboard():
    con = get_db()

    user = con.execute(
        "SELECT * FROM users WHERE id = ?",
        (session["user_id"],)
    ).fetchone()

    requests_list = con.execute("""
        SELECT *
        FROM requests
        WHERE user_id = ?
        ORDER BY id DESC
    """, (session["user_id"],)).fetchall()

    collected_items = con.execute("""
        SELECT COALESCE(SUM(quantity), 0)
        FROM requests
        WHERE user_id = ? AND status = 'Collected'
    """, (session["user_id"],)).fetchone()[0]

    total_cash_received = con.execute("""
        SELECT COALESCE(SUM(cash_amount), 0)
        FROM requests
        WHERE user_id = ? AND payment_status = 'Paid'
    """, (session["user_id"],)).fetchone()[0]

    pending_cash = con.execute("""
        SELECT COALESCE(SUM(estimated_cash), 0)
        FROM requests
        WHERE user_id = ?
        AND status = 'Pending'
        AND payment_status = 'Not Paid'
    """, (session["user_id"],)).fetchone()[0]

    con.close()

    challenge_goal = 3
    challenge_progress = min(collected_items, challenge_goal)

    return render_template(
        "dashboard.html",
        user=user,
        requests=requests_list,
        collected_items=collected_items,
        total_cash_received=total_cash_received,
        pending_cash=pending_cash,
        challenge_progress=challenge_progress,
        challenge_goal=challenge_goal
    )


# ---------------- SUBMIT RECYCLING REQUEST ----------------

@app.route("/submit", methods=["GET", "POST"])
@login_required
def submit():

    if request.method == "POST":
        item = request.form.get("item", "").strip()
        location = request.form.get("location", "").strip()

        try:
            quantity = int(request.form.get("quantity", 0))
        except (ValueError, TypeError):
            flash("Please enter a valid quantity.", "error")
            return redirect(url_for("submit"))

        if item not in CASH_RATES:
            flash("Please select a valid e-waste item.", "error")
            return redirect(url_for("submit"))

        if not location:
            flash("Please enter your location.", "error")
            return redirect(url_for("submit"))

        if quantity < 1 or quantity > 100:
            flash("Quantity must be between 1 and 100.", "error")
            return redirect(url_for("submit"))

        estimated_cash = CASH_RATES[item] * quantity

        con = get_db()

        # Support both old databases with a points column
        # and newer databases without a points column.
        request_columns = get_columns(con, "requests")

        if "points" in request_columns:
            con.execute("""
                INSERT INTO requests (
                    user_id,
                    item,
                    quantity,
                    location,
                    status,
                    points,
                    estimated_cash,
                    cash_amount,
                    payment_status
                )
                VALUES (?, ?, ?, ?, 'Pending', 0, ?, 0, 'Not Paid')
            """, (
                session["user_id"],
                item,
                quantity,
                location,
                estimated_cash
            ))

        else:
            con.execute("""
                INSERT INTO requests (
                    user_id,
                    item,
                    quantity,
                    location,
                    status,
                    estimated_cash,
                    cash_amount,
                    payment_status
                )
                VALUES (?, ?, ?, ?, 'Pending', ?, 0, 'Not Paid')
            """, (
                session["user_id"],
                item,
                quantity,
                location,
                estimated_cash
            ))

        con.commit()
        con.close()

        flash("Recycling request submitted successfully!", "success")
        return redirect(url_for("dashboard"))

    return render_template(
        "submit.html",
        cash_rewards=CASH_RATES
    )


# ---------------- ADMIN DASHBOARD ----------------

@app.route("/admin")
@admin_required
def admin():
    con = get_db()

    requests_list = con.execute("""
        SELECT
            requests.*,
            users.name AS name,
            users.name AS user_name,
            users.email AS email
        FROM requests
        JOIN users ON requests.user_id = users.id
        ORDER BY requests.id DESC
    """).fetchall()

    total_users = con.execute(
        "SELECT COUNT(*) FROM users WHERE is_admin = 0"
    ).fetchone()[0]

    total_requests = con.execute(
        "SELECT COUNT(*) FROM requests"
    ).fetchone()[0]

    pending_requests = con.execute("""
        SELECT COUNT(*) FROM requests WHERE status = 'Pending'
    """).fetchone()[0]

    collected_requests = con.execute("""
        SELECT COUNT(*) FROM requests WHERE status = 'Collected'
    """).fetchone()[0]

    paid_requests = con.execute("""
        SELECT COUNT(*) FROM requests WHERE payment_status = 'Paid'
    """).fetchone()[0]

    con.close()

    return render_template(
        "admin.html",
        requests=requests_list,
        total_users=total_users,
        total_requests=total_requests,
        pending_requests=pending_requests,
        collected_requests=collected_requests,
        paid_requests=paid_requests
    )


# ---------------- UPDATE REQUEST STATUS ----------------

@app.route("/update/<int:request_id>/<action>")
@admin_required
def update_request(request_id, action):
    if action not in ["Collected", "Rejected"]:
        flash("Invalid action.", "error")
        return redirect(url_for("admin"))

    con = get_db()

    record = con.execute(
        "SELECT id FROM requests WHERE id = ?",
        (request_id,)
    ).fetchone()

    if record is None:
        con.close()
        flash("Request not found.", "error")
        return redirect(url_for("admin"))

    con.execute("""
        UPDATE requests
        SET status = ?
        WHERE id = ?
    """, (action, request_id))

    con.commit()
    con.close()

    flash("Request status updated.", "success")
    return redirect(url_for("admin"))


# ---------------- CONFIRM CASH PAYMENT ----------------

@app.route("/pay/<int:request_id>", methods=["POST"])
@admin_required
def confirm_payment(request_id):
    try:
        cash_amount = float(request.form.get("cash_amount", 0))
    except (ValueError, TypeError):
        flash("Please enter a valid cash amount.", "error")
        return redirect(url_for("admin"))

    if cash_amount <= 0 or cash_amount > 1000000:
        flash("Enter a valid payment amount.", "error")
        return redirect(url_for("admin"))

    con = get_db()

    recycling_request = con.execute("""
        SELECT status, payment_status
        FROM requests
        WHERE id = ?
    """, (request_id,)).fetchone()

    if recycling_request is None:
        con.close()
        flash("Request not found.", "error")
        return redirect(url_for("admin"))

    if recycling_request["status"] != "Collected":
        con.close()
        flash("Only collected requests can be paid.", "error")
        return redirect(url_for("admin"))

    if recycling_request["payment_status"] == "Paid":
        con.close()
        flash("Payment has already been recorded.", "error")
        return redirect(url_for("admin"))

    payment_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    con.execute("""
        UPDATE requests
        SET cash_amount = ?,
            payment_status = 'Paid',
            payment_date = ?
        WHERE id = ?
    """, (cash_amount, payment_date, request_id))

    con.commit()
    con.close()

    flash("Cash payment recorded successfully.", "success")
    return redirect(url_for("admin"))


# ---------------- LEADERBOARD ----------------

@app.route("/leaderboard")
@login_required
def leaderboard():
    con = get_db()

    users = con.execute("""
        SELECT
            users.id,
            users.name,
            COALESCE(SUM(
                CASE
                    WHEN requests.payment_status = 'Paid'
                    THEN requests.cash_amount
                    ELSE 0
                END
            ), 0) AS total_cash
        FROM users
        LEFT JOIN requests ON users.id = requests.user_id
        WHERE users.is_admin = 0
        GROUP BY users.id, users.name
        ORDER BY total_cash DESC
    """).fetchall()

    con.close()

    return render_template(
        "leaderboard.html",
        users=users,
        leaderboard=users
    )


# ---------------- LOGOUT ----------------

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ---------------- HEALTH CHECK ----------------

@app.route("/healthz")
def healthz():
    return "OK", 200


# Initialize database when application starts
init_db()


if __name__ == "__main__":
    app.run(debug=True)
