from flask import Flask, render_template, request, flash, redirect, url_for
import psycopg2
import os
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "admission-system-secret-key"
load_dotenv()

def get_db_connection():
    connection = psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        sslmode="require"
    )
    return connection

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        iin = request.form["iin"].strip()
        username = request.form["username"].strip()
        password = request.form["password"]

        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            """
            select password
            from users
            where iin = %s and username = %s
            """,
            (iin, username)
        )

        user = cur.fetchone()

        cur.close()
        conn.close()

        if user and check_password_hash(user[0], password):

            flash("Login successful!", "success")

            return redirect(url_for("home_page"))

        flash("Invalid IIN, username or password", "error")

    return render_template("login.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        iin = request.form["iin"].strip()
        username = request.form["username"].strip()
        password = request.form["password"]

        if not iin.isdigit() or len(iin) != 12:
            flash("ИИН должен содержать 12 цифр", "error")
            return redirect(url_for("signup"))

        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            "select id from users where username = %s or iin = %s",
            (username, iin)
        )

        existing_user = cur.fetchone()

        if existing_user:
            cur.execute(
                "select id from users where username = %s",
                (username,)
            )

            if cur.fetchone():
                flash("This username is already taken", "error")
            else:
                flash("This IIN is already registered", "error")

            cur.close()
            conn.close()

            return redirect(url_for("signup"))

        hashed_password = generate_password_hash(password)

        cur.execute(
            """
            insert into users (iin, username, password)
            values (%s, %s, %s)
            """,
            (iin, username, hashed_password)
        )

        conn.commit()

        cur.close()
        conn.close()

        flash("Registration successful!", "success")

        return redirect(url_for("home_page"))

    return render_template("signup.html")

@app.route("/home")
def home_page():
    return render_template("home.html")


@app.route("/programs")
def programs():
    return render_template("programs.html")

@app.route("/preference-quiz")
def preference_quiz():
    return render_template("preference_quiz.html")


@app.route("/search")
def search_programs():

    query = request.args.get("query", "").strip()

    connection = get_db_connection()
    cursor = connection.cursor()

    cursor.execute(
        """
        select code, name
        from programs
        where lower(code || ' ' || name) like lower(%s)
        order by name
        limit 8
        """,
        (f"%{query}%",)
    )

    programs = cursor.fetchall()

    cursor.close()
    connection.close()

    return {
        "programs": [
            {
                "code": program[0],
                "name": program[1]
            }
            for program in programs
        ]
    }


if __name__ == "__main__":

    # connection = get_db_connection()

    # print("PostgreSQL connected successfully!")

    # connection.close()

    app.run(debug=True)