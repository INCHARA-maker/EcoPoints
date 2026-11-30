
from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-this-key")

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ecopoints.db")


# ---------------- CASH REWARDS ----------------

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
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    con = get_db()

    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            item TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            location TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            estimated_cash REAL NOT NULL DEFAULT 0,
            cash_amount REAL NOT NULL DEFAULT 0,
            payment_status TEXT NOT NULL DEFAULT 'Not Paid',
            payment_date TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # Database migration for existing users and requests.
    columns = {
        row["name"]
        for row in con.execute("PRAGMA table_info(requests)").fetchall()
    }

    if "estimated_cash" not in columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN estimated_cash REAL NOT NULL DEFAULT 0
        """)

    if "cash_amount" not in columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN cash_amount REAL NOT NULL DEFAULT 0
        """)

    if "payment_status" not in columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN payment_status TEXT NOT NULL DEFAULT 'Not Paid'
        """)

    if "payment_date" not in columns:
        con.execute("""
            ALTER TABLE requests
            ADD COLUMN payment_date TEXT
        """)

    # Do not convert old points into cash.

    admin_user = con.execute(
        "SELECT id FROM users WHERE email=?",
        ("admin@ecopoints.com",)
    ).fetchone()

    if not admin_user:
        con.execute("""
            INSERT INTO users(name, email, password)
            VALUES (?, ?, ?)
        """, (
            "Eco Admin",
            "admin@ecopoints.com",
            generate_password_hash("Admin@123")
        ))

    con.commit()
    con.close()


# ---------------- AUTHENTICATION ----------------

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login to continue.")
            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("email") != "admin@ecopoints.com":
            flash("Admin access required.")
            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return wrapper


# ---------------- HOME ----------------

@app.route("/")
def home():
    con = get_db()

    total_items = con.execute("""
        SELECT COALESCE(SUM(quantity), 0)
        FROM requests
        WHERE status='Collected'
    """).fetchone()[0]

    total_users = con.execute("""
        SELECT COUNT(*)
        FROM users
        WHERE email != 'admin@ecopoints.com'
    """).fetchone()[0]

    con.close()

    return render_template(
        "index.html",
        total_items=total_items,
        total_users=total_users
    )


# ---------------- REGISTER ----------------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or len(password) < 8:
            flash("Enter your name, email and a password of at least 8 characters.")
            return redirect(url_for("register"))

        con = get_db()

        try:
            con.execute("""
                INSERT INTO users(name, email, password)
                VALUES (?, ?, ?)
            """, (
                name,
                email,
                generate_password_hash(password)
            ))

            con.commit()
            flash("Registration successful! Please login.")
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            flash("This email is already registered.")

        finally:
            con.close()

    return render_template("register.html")


# ---------------- LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        con = get_db()

        user = con.execute(
            "SELECT * FROM users WHERE email=?",
            (email,)
        ).fetchone()

        con.close()

        if user and check_password_hash(user["password"], password):

            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["email"] = user["email"]

            if email == "admin@ecopoints.com":
                return redirect(url_for("admin"))

            return redirect(url_for("dashboard"))

        flash("Incorrect email or password.")

    return render_template("login.html")


# ---------------- USER DASHBOARD ----------------

@app.route("/dashboard")
@login_required
def dashboard():

    if session["email"] == "admin@ecopoints.com":
        return redirect(url_for("admin"))

    con = get_db()

    user = con.execute("""
        SELECT id, name, email
        FROM users
        WHERE id=?
    """, (session["user_id"],)).fetchone()

    user_requests = con.execute("""
        SELECT *
        FROM requests
        WHERE user_id=?
        ORDER BY id DESC
    """, (session["user_id"],)).fetchall()

    collected_items = con.execute("""
        SELECT COALESCE(SUM(quantity), 0)
        FROM requests
        WHERE user_id=? AND status='Collected'
    """, (session["user_id"],)).fetchone()[0]

    # Cash received from confirmed payments.
    total_cash_received = con.execute("""
        SELECT COALESCE(SUM(cash_amount), 0)
        FROM requests
        WHERE user_id=? AND payment_status='Paid'
    """, (session["user_id"],)).fetchone()[0]

    # Estimated value of pending collection requests.
    pending_cash = con.execute("""
        SELECT COALESCE(SUM(estimated_cash), 0)
        FROM requests
        WHERE user_id=?
        AND status='Pending'
        AND payment_status='Not Paid'
    """, (session["user_id"],)).fetchone()[0]

    con.close()

    # Eco challenge.
    challenge_progress = collected_items
    challenge_goal = 3

    return render_template(
        "dashboard.html",
        user=user,
        requests=user_requests,
        collected_items=collected_items,
        total_cash_received=total_cash_received,
        pending_cash=pending_cash,
        challenge_progress=challenge_progress,
        challenge_goal=challenge_goal
    )


# ---------------- SUBMIT E-WASTE REQUEST ----------------

@app.route("/submit", methods=["GET", "POST"])
@login_required
def submit():

    if session["email"] == "admin@ecopoints.com":
        return redirect(url_for("admin"))

    if request.method == "POST":

        item = request.form.get("item", "").strip()
        location = request.form.get("location", "").strip()

        try:
            quantity = int(request.form.get("quantity", "0"))
        except (ValueError, TypeError):
            flash("Enter a valid quantity.")
            return redirect(url_for("submit"))

        if item not in ITEMS or not location or not 1 <= quantity <= 100:
            flash("Please enter valid details.")
            return redirect(url_for("submit"))

        estimated_cash = CASH_RATES[item] * quantity

        con = get_db()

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

        con.commit()
        con.close()

        flash("Your e-waste collection request has been submitted!")
        return redirect(url_for("dashboard"))

    return render_template(
        "submit.html",
        cash_rewards=CASH_RATES
    )


# ---------------- ADMIN DASHBOARD ----------------

@app.route("/admin")
@login_required
@admin_required
def admin():

    con = get_db()

    all_requests = con.execute("""
        SELECT requests.*, users.name, users.email
        FROM requests
        JOIN users ON requests.user_id=users.id
        ORDER BY requests.id DESC
    """).fetchall()

    stats = {
        "users": con.execute("""
            SELECT COUNT(*) FROM users
            WHERE email != 'admin@ecopoints.com'
        """).fetchone()[0],

        "requests": con.execute("""
            SELECT COUNT(*) FROM requests
        """).fetchone()[0],

        "pending": con.execute("""
            SELECT COUNT(*) FROM requests
            WHERE status='Pending'
        """).fetchone()[0],

        "collected": con.execute("""
            SELECT COUNT(*) FROM requests
            WHERE status='Collected'
        """).fetchone()[0],

        "paid": con.execute("""
            SELECT COALESCE(SUM(cash_amount), 0)
            FROM requests
            WHERE payment_status='Paid'
        """).fetchone()[0]
    }

    con.close()

    return render_template(
        "admin.html",
        requests=all_requests,
        stats=stats
    )


# ---------------- UPDATE COLLECTION STATUS ----------------

@app.route("/update/<int:request_id>/<action>", methods=["POST"])
@login_required
@admin_required
def update_request(request_id, action):

    if action not in ["Collected", "Rejected"]:
        flash("Invalid action.")
        return redirect(url_for("admin"))

    con = get_db()

    row = con.execute(
        "SELECT * FROM requests WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row:
        flash("Request not found.")

    elif row["status"] != "Pending":
        flash("This request has already been processed.")

    else:
        con.execute("""
            UPDATE requests
            SET status=?
            WHERE id=?
        """, (action, request_id))

        con.commit()
        flash("Collection status updated.")

    con.close()

    return redirect(url_for("admin"))


# ---------------- CONFIRM CASH PAYMENT ----------------

@app.route("/pay/<int:request_id>", methods=["POST"])
@login_required
@admin_required
def confirm_payment(request_id):

    try:
        amount = float(request.form.get("cash_amount", "0"))
    except (ValueError, TypeError):
        flash("Enter a valid cash amount.")
        return redirect(url_for("admin"))

    if not 0 < amount <= 1000000:
        flash("Enter a valid payment amount.")
        return redirect(url_for("admin"))

    con = get_db()

    row = con.execute(
        "SELECT * FROM requests WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row:
        flash("Request not found.")

    elif row["status"] != "Collected":
        flash("First mark the e-waste as collected.")

    elif row["payment_status"] == "Paid":
        flash("This payment has already been confirmed.")

    else:
        con.execute("""
            UPDATE requests
            SET cash_amount=?,
                payment_status='Paid',
                payment_date=datetime('now', 'localtime')
            WHERE id=?
        """, (amount, request_id))

        con.commit()
        flash("Cash payment recorded successfully.")

    con.close()

    return redirect(url_for("admin"))


# ---------------- LEADERBOARD ----------------

@app.route("/leaderboard")
def leaderboard():

    con = get_db()

    users = con.execute("""
        SELECT
            users.name,
            COALESCE(SUM(
                CASE
                    WHEN requests.payment_status='Paid'
                    THEN requests.cash_amount
                    ELSE 0
                END
            ), 0) AS cash_balance
        FROM users
        LEFT JOIN requests ON users.id=requests.user_id
        WHERE users.email != 'admin@ecopoints.com'
        GROUP BY users.id
        ORDER BY cash_balance DESC
        LIMIT 10
    """).fetchall()

    con.close()

    return render_template(
        "leaderboard.html",
        users=users
    )


# ---------------- LOGOUT ----------------

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# ---------------- HEALTH CHECK ----------------

@app.route("/healthz")
def healthz():
    try:
        con = get_db()
        con.execute("SELECT 1")
        con.close()
        return {"status": "ok"}, 200

    except sqlite3.Error:
        return {"status": "database error"}, 500


# ---------------- START ----------------

init_db()

if __name__ == "__main__":
    app.run(debug=True)
