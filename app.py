from flask import (
    Flask,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    session
)
import os
import psycopg2
import psycopg2.extras

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash


# =========================================================
# APP CONFIGURATION
# =========================================================

load_dotenv(override=True)

app = Flask(__name__)
app.secret_key = "admission-system-secret-key"


# =========================================================
# DATABASE CONNECTION
# =========================================================


def get_db_connection():
    connection = psycopg2.connect(
        host="ep-restless-hall-b33gjcv0-pooler.c-4.ap-southeast-1.aws.neon.tech",
        port=5432,
        database="neondb",
        user="neondb_owner",
        password="npg_xlCP7Ugk2HBJ"
    )
    return connection

@app.route("/test-db")
def test_db():

    try:
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute("SELECT 1;")
        result = cur.fetchone()

        cur.close()
        conn.close()

        return f"Database connection works: {result}"

    except Exception as e:
        return f"Database error: {e}"

# =========================================================
# PREFERENCE QUIZ RECOMMENDATION ENGINE
# =========================================================

def calculate_recommendations(quiz):

    program_profiles = {

        "Computer Science": {

            "interests": [
                "Technology and IT",
                "Mathematics and Data"
            ],

            "subjects": [
                "Mathematics",
                "Informatics",
                "Physics"
            ],

            "activities": [
                "Programming",
                "Data Analysis",
                "Research"
            ],

            "careers": [
                "Technology",
                "Career Opportunities",
                "International Career",
                "Research"
            ]
        },


        "Software Engineering": {

            "interests": [
                "Technology and IT"
            ],

            "subjects": [
                "Mathematics",
                "Informatics"
            ],

            "activities": [
                "Programming"
            ],

            "careers": [
                "Technology",
                "Career Opportunities",
                "International Career"
            ]
        },


        "Information Systems": {

            "interests": [
                "Technology and IT",
                "Business and Finance"
            ],

            "subjects": [
                "Mathematics",
                "Informatics",
                "Economics and Business"
            ],

            "activities": [
                "Programming",
                "Data Analysis",
                "Business"
            ],

            "careers": [
                "Technology",
                "Career Opportunities",
                "Leadership"
            ]
        },


        "Statistics and Data Science": {

            "interests": [
                "Mathematics and Data",
                "Technology and IT"
            ],

            "subjects": [
                "Mathematics",
                "Informatics",
                "Physics"
            ],

            "activities": [
                "Data Analysis",
                "Research",
                "Programming"
            ],

            "careers": [
                "Research",
                "Technology",
                "Career Opportunities"
            ]
        },


        "Mathematical and Computer Modelling": {

            "interests": [
                "Mathematics and Data",
                "Technology and IT",
                "Science"
            ],

            "subjects": [
                "Mathematics",
                "Physics",
                "Informatics"
            ],

            "activities": [
                "Research",
                "Data Analysis",
                "Programming"
            ],

            "careers": [
                "Research",
                "Technology"
            ]
        },


        "Multimedia Science": {

            "interests": [
                "Technology and IT",
                "Media and Journalism"
            ],

            "subjects": [
                "Informatics"
            ],

            "activities": [
                "Creative Work",
                "Programming"
            ],

            "careers": [
                "Creativity",
                "Technology"
            ]
        },


        "Finance": {

            "interests": [
                "Business and Finance",
                "Mathematics and Data"
            ],

            "subjects": [
                "Mathematics",
                "Economics and Business"
            ],

            "activities": [
                "Data Analysis",
                "Business"
            ],

            "careers": [
                "Career Opportunities",
                "Leadership",
                "International Career"
            ]
        },


        "Management": {

            "interests": [
                "Business and Finance"
            ],

            "subjects": [
                "Economics and Business"
            ],

            "activities": [
                "Business",
                "Working with People"
            ],

            "careers": [
                "Leadership",
                "Career Opportunities",
                "International Career"
            ]
        },


        "International Relations": {

            "interests": [
                "Law and International Relations",
                "Languages and Communication"
            ],

            "subjects": [
                "History",
                "English",
                "Languages and Literature"
            ],

            "activities": [
                "Writing",
                "Working with People"
            ],

            "careers": [
                "International Career"
            ]
        },


        "Applied Psychology": {

            "interests": [
                "Education and Psychology"
            ],

            "subjects": [
                "Biology"
            ],

            "activities": [
                "Working with People"
            ],

            "careers": [
                "Helping People"
            ]
        }

    }


    recommendations = []


    for program_name, profile in program_profiles.items():

        score = 0


        # Main interest
        if quiz["interest_area"] in profile["interests"]:
            score += 35


        # Favorite subjects
        matched_subjects = (
            set(quiz["favorite_subjects"])
            &
            set(profile["subjects"])
        )

        if matched_subjects:

            score += min(
                25,
                len(matched_subjects) * 10
            )


        # Preferred activity
        if quiz["preferred_activity"] in profile["activities"]:
            score += 20


        # Career priority
        if quiz["career_priority"] in profile["careers"]:
            score += 15


        # Financing preference
        if quiz["financing_plan"] in [
            "grant",
            "scholarship",
            "not_sure"
        ]:
            score += 5


        recommendations.append({

            "name": program_name,

            "score": min(score, 100)

        })


    recommendations.sort(
        key=lambda x: x["score"],
        reverse=True
    )


    return recommendations[:5]


# =========================================================
# ENT HELPERS
# =========================================================

def get_subject_combinations():

    connection = get_db_connection()

    cursor = connection.cursor()


    cursor.execute(
        """
        SELECT DISTINCT
            subject_1,
            subject_2

        FROM program_requirements

        ORDER BY
            subject_1,
            subject_2
        """
    )


    combinations = cursor.fetchall()


    cursor.close()
    connection.close()


    return combinations


def get_display_combinations():

    combinations = get_subject_combinations()


    subject_display = {

        "Mathematics": "Математика",

        "Informatics": "Информатика",

        "Physics": "Физика",

        "Chemistry": "Химия",

        "Biology": "Биология",

        "Geography": "География",

        "Fundamentals of Law": "Основы права",

        "World History": "Всемирная история",

        "English": "Английский язык"
    }


    display_combinations = []


    for subject_1, subject_2 in combinations:

        display_combinations.append({

            "value":
                f"{subject_1}|{subject_2}",

            "label":
                f"{subject_display.get(subject_1, subject_1)}"
                f" — "
                f"{subject_display.get(subject_2, subject_2)}"
        })


    return display_combinations

def get_program_groups():

    conn = get_db_connection()

    cur = conn.cursor(
        cursor_factory=psycopg2.extras.RealDictCursor
    )

    cur.execute("""
        SELECT
            r.subject_1,
            r.subject_2,

            p.id,
            p.code,
            p.name,
            p.description,
            p.degree,
            p.duration,
            p.ects,
            p.grant_score,
            p.paid_score,
            p.language,
            p.directions,
            p.skills,
            p.career,
            p.disciplines

        FROM program_requirements r

        JOIN programs p
            ON p.id = r.program_id
    """)

    rows = cur.fetchall()

    cur.close()
    conn.close()


    # =====================================================
    # НУЖНЫЙ ПОРЯДОК ГРУПП И ПРОГРАММ
    # =====================================================

    structure = [

        {
            "subject_1": "Mathematics",
            "subject_2": "Informatics",
            "label": "Математика — Информатика",
            "program_codes": [
                "6B06101",
                "6B06102",
                "6B06103",
                "6B06104",
                "6B01504",
                "6B06105"
            ]
        },

        {
    "subject_1": "Mathematics",
    "subject_2": "Physics",
    "label": "Математика — Физика",
    "program_codes": [
        "6B05401",
        "6B01503",
        "6B01501",
        "6B05402"
    ]
},

        {
            "subject_1": "Chemistry",
            "subject_2": "Biology",
            "label": "Химия — Биология",
            "program_codes": [
                "6B01506",
                "6B01505"
            ]
        },

        {
            "subject_1": "Biology",
            "subject_2": "Geography",
            "label": "Биология — География",
            "program_codes": [
                "6B01101",
                "6B01301"
            ]
        },

        {
            "subject_1": "Fundamentals of Law",
            "subject_2": "World History",
            "label": "Основы права — Всемирная история",
            "program_codes": [
                "6B04201",
                "6B04202",
                "6B04203"
            ]
        },

        {
            "subject_1": "Mathematics",
            "subject_2": "Geography",
            "label": "Математика — География",
            "program_codes": [
                "6B04104",
                "6B04103",
                "6B04101",
                "6B04105",
                "6B04102"
            ]
        },

        {
            "subject_1": "English",
            "subject_2": "World History",
            "label": "Английский язык — Всемирная история",
            "program_codes": [
                "6B01702",
                "6B01703",
                "6B02302",
                "6B03101"
            ]
        },

        {
            "subject_1": "World History",
            "subject_2": "Geography",
            "label": "Всемирная история — География",
            "program_codes": [
                "6B01601"
            ]
        },

        {
            "subject_1": "Creative Exam",
            "subject_2": None,
            "label": "Творческий экзамен",
            "program_codes": [
                "6B03205"
            ]
        }
    ]


    # =====================================================
    # СОЗДАЁМ СЛОВАРЬ ПРОГРАММ ПО CODE
    # =====================================================

    programs_by_code = {}

    for row in rows:

        code = row["code"]

        # Не добавляем одну программу несколько раз
        if code not in programs_by_code:

            programs_by_code[code] = {
                "id": row["id"],
                "code": row["code"],
                "name": row["name"],
                "description": row["description"],
                "degree": row["degree"],
                "duration": row["duration"],
                "ects": row["ects"],
                "grant_score": row["grant_score"],
                "paid_score": row["paid_score"],
                "language": row["language"],
                "directions": row["directions"],
                "skills": row["skills"],
                "career": row["career"],
                "disciplines": row["disciplines"]
            }


    # =====================================================
    # СОБИРАЕМ ГРУППЫ В НУЖНОМ ПОРЯДКЕ
    # =====================================================

    result = []


    for group in structure:

        group_programs = []


        for code in group["program_codes"]:

            if code in programs_by_code:

                group_programs.append(
                    programs_by_code[code]
                )


        result.append({
            "label": group["label"],
            "programs": group_programs
        })


    return result


# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():

    return render_template("index.html")


@app.route("/home")
def home_page():

    return render_template("home.html")


# =========================================================
# LOGIN
# =========================================================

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
            SELECT
                id,
                password

            FROM users

            WHERE
                iin = %s
                AND username = %s
            """,
            (
                iin,
                username
            )
        )


        user = cur.fetchone()


        cur.close()
        conn.close()


        if (
            user
            and
            check_password_hash(
                user[1],
                password
            )
        ):

            session["user_id"] = user[0]
            session["username"] = username


            flash(
                "Login successful!",
                "success"
            )


            return redirect(
                url_for("home_page")
            )


        flash(
            "Invalid IIN, username or password",
            "error"
        )


    return render_template(
        "login.html"
    )


# =========================================================
# SIGN UP
# =========================================================

@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        iin = request.form["iin"].strip()
        username = request.form["username"].strip()
        password = request.form["password"]

        # Проверка ИИН
        if not iin.isdigit() or len(iin) != 12:

            flash(
                "ИИН должен содержать 12 цифр",
                "error"
            )

            return redirect(
                url_for("signup")
            )

        # Подключение к базе
        conn = get_db_connection()
        cur = conn.cursor()

        # Проверяем, существует ли пользователь
        cur.execute(
            """
            SELECT id
            FROM users
            WHERE username = %s OR iin = %s
            """,
            (
                username,
                iin
            )
        )

        existing_user = cur.fetchone()

        if existing_user:

            cur.execute(
                """
                SELECT id
                FROM users
                WHERE username = %s
                """,
                (username,)
            )

            if cur.fetchone():

                flash(
                    "Это имя пользователя уже занято",
                    "error"
                )

            else:

                flash(
                    "Пользователь с таким ИИН уже зарегистрирован",
                    "error"
                )

            cur.close()
            conn.close()

            return redirect(
                url_for("signup")
            )

        # Хэшируем пароль
        hashed_password = generate_password_hash(
            password
        )

        # Создаём пользователя и сразу получаем его id
        cur.execute(
            """
            INSERT INTO users (
                iin,
                username,
                password
            )
            VALUES (
                %s,
                %s,
                %s
            )
            RETURNING id
            """,
            (
                iin,
                username,
                hashed_password
            )
        )

        new_user_id = cur.fetchone()[0]

        conn.commit()

        # Сразу авторизуем нового пользователя
        session["user_id"] = new_user_id
        session["username"] = username

        cur.close()
        conn.close()

        flash(
            "Регистрация прошла успешно!",
            "success"
        )

        return redirect(
            url_for("home_page")
        )

    return render_template(
        "signup.html"
    )
# =========================================================
# PROGRAMS PAGE
# =========================================================

@app.route("/programs")
def programs():

    program_groups = get_program_groups()

    combinations = get_display_combinations()

    return render_template(
        "programs.html",
        program_groups=program_groups,
        combinations=combinations,
        ent_results=[],
        search_performed=False
    )


# =========================================================
# SEARCH PROGRAMS BY NAME
# =========================================================

@app.route("/search")
def search_programs():

    query = request.args.get(
        "query",
        ""
    ).strip()

    # Если строка пустая
    if not query:
        return {
            "programs": []
        }

    connection = get_db_connection()

    cursor = connection.cursor()

    cursor.execute(
        """
        SELECT
            code,
            name

        FROM programs

        WHERE
            LOWER(code || ' ' || name)
            LIKE LOWER(%s)

        ORDER BY name

        LIMIT 8
        """,
        (
            f"%{query}%",
        )
    )

    programs_found = cursor.fetchall()

    cursor.close()
    connection.close()

    return {
        "programs": [
            {
                "code": program[0],
                "name": program[1]
            }
            for program in programs_found
        ]
    }
# =========================================================
# ENT PROGRAM SEARCH
# =========================================================

@app.route("/ent-search")
def ent_search():

    # -----------------------------------------
    # Получаем данные из формы
    # -----------------------------------------

    score = request.args.get(
        "score",
        type=int
    )

    combination = request.args.get(
        "combination",
        ""
    ).strip()


    # -----------------------------------------
    # Данные, которые нужны странице всегда
    # -----------------------------------------

    program_groups = get_program_groups()

    combinations = get_display_combinations()


    # -----------------------------------------
    # Разделяем профильные предметы
    # -----------------------------------------

    if "|" in combination:

        subject_1, subject_2 = combination.split(
            "|",
            1
        )

    else:

        subject_1 = ""
        subject_2 = ""


    # -----------------------------------------
    # Проверка данных
    # -----------------------------------------

    if score is None:

        return render_template(
            "programs.html",
            program_groups=program_groups,
            combinations=combinations,
            ent_results=[],
            search_performed=True,
            search_error="Введите балл ЕНТ."
        )


    if score < 0 or score > 140:

        return render_template(
            "programs.html",
            program_groups=program_groups,
            combinations=combinations,
            ent_results=[],
            search_performed=True,
            search_error="Балл ЕНТ должен быть от 0 до 140."
        )


    if not subject_1:

        return render_template(
            "programs.html",
            program_groups=program_groups,
            combinations=combinations,
            ent_results=[],
            search_performed=True,
            search_error="Выберите профильные предметы."
        )


    # -----------------------------------------
    # Подключаемся к базе
    # -----------------------------------------

    connection = get_db_connection()

    cursor = connection.cursor(
        cursor_factory=psycopg2.extras.RealDictCursor
    )


    # -----------------------------------------
    # Обычная комбинация из двух предметов
    # -----------------------------------------

    if subject_2 and subject_2 != "None":

        cursor.execute(
            """
            SELECT DISTINCT
                p.id,
                p.code,
                p.name,
                r.grant_min_score,
                r.paid_min_score

            FROM programs p

            JOIN program_requirements r
                ON p.id = r.program_id

            WHERE
                (
                    LOWER(r.subject_1) = LOWER(%s)
                    AND
                    LOWER(r.subject_2) = LOWER(%s)
                )

                OR

                (
                    LOWER(r.subject_1) = LOWER(%s)
                    AND
                    LOWER(r.subject_2) = LOWER(%s)
                )

            ORDER BY p.name
            """,
            (
                subject_1,
                subject_2,
                subject_2,
                subject_1
            )
        )


    # -----------------------------------------
    # Например Creative Exam,
    # если второго предмета нет
    # -----------------------------------------

    else:

        cursor.execute(
            """
            SELECT DISTINCT
                p.id,
                p.code,
                p.name,
                r.grant_min_score,
                r.paid_min_score

            FROM programs p

            JOIN program_requirements r
                ON p.id = r.program_id

            WHERE
                LOWER(r.subject_1) = LOWER(%s)
                AND (
                    r.subject_2 IS NULL
                    OR r.subject_2 = ''
                )

            ORDER BY p.name
            """,
            (
                subject_1,
            )
        )


    found_programs = cursor.fetchall()

    cursor.close()
    connection.close()


    # -----------------------------------------
    # Определяем результат для каждой программы
    # -----------------------------------------

    ent_results = []


    for program in found_programs:

        grant_min_score = program["grant_min_score"]
        paid_min_score = program["paid_min_score"]


        # Проходит на грант
        if (
            grant_min_score is not None
            and score >= grant_min_score
        ):

            status = "eligible_grant"

            message = (
                "Вы проходите по минимальному баллу на грант"
            )


        # Проходит на платное
        elif (
            paid_min_score is not None
            and score >= paid_min_score
        ):

            status = "eligible_paid"

            message = (
                "Вы проходите на платное обучение"
            )


        # Балла недостаточно
        else:

            status = "below_requirement"

            message = (
                "Вашего балла недостаточно"
            )


        ent_results.append(
            {
                "id": program["id"],
                "code": program["code"],
                "name": program["name"],
                "grant_min_score": grant_min_score,
                "paid_min_score": paid_min_score,
                "status": status,
                "message": message
            }
        )


    # -----------------------------------------
    # Сортировка результатов
    # -----------------------------------------

    status_order = {
        "eligible_grant": 1,
        "eligible_paid": 2,
        "below_requirement": 3
    }


    ent_results.sort(
        key=lambda program: (
            status_order[
                program["status"]
            ],

            program["grant_min_score"]
            if program["grant_min_score"] is not None
            else 999
        )
    )


    # -----------------------------------------
    # Возвращаем ту же страницу programs.html
    # -----------------------------------------

    return render_template(
    "programs.html",
    program_groups=program_groups,
    combinations=combinations,
    ent_results=ent_results,
    search_score=score,
    selected_combination=combination,
    search_performed=True
)


# =========================================================
# START APPLICATION
# =========================================================

@app.route(
    "/apply/<int:program_id>",
    methods=["GET", "POST"]
)
def start_application(program_id):

    if not session.get("user_id"):

        flash(
            "Пожалуйста, войдите в аккаунт, чтобы подать заявку.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    user_id = session["user_id"]

    connection = get_db_connection()

    cursor = connection.cursor(
        cursor_factory=psycopg2.extras.RealDictCursor
    )

    cursor.execute(
        """
        SELECT
            id,
            code,
            name,
            degree,
            duration,
            language,
            grant_score,
            paid_score

        FROM programs

        WHERE id = %s
        """,
        (program_id,)
    )

    program = cursor.fetchone()

    if program is None:

        cursor.close()
        connection.close()

        return "Program not found", 404

    if request.method == "POST":

        cursor.execute(
            """
            SELECT id
            FROM applications
            WHERE user_id = %s
              AND program_id = %s
              AND status = 'Draft'
            """,
            (
                user_id,
                program_id
            )
        )

        existing_application = cursor.fetchone()

        if existing_application:

            application_id = existing_application["id"]

        else:

            cursor.execute(
                """
                INSERT INTO applications (
                    user_id,
                    program_id,
                    status
                )
                VALUES (
                    %s,
                    %s,
                    'Draft'
                )
                RETURNING id
                """,
                (
                    user_id,
                    program_id
                )
            )

            application_id = cursor.fetchone()["id"]

            connection.commit()

        cursor.close()
        connection.close()

        return redirect(
            url_for(
                "application_details",
                application_id=application_id
            )
        )

    cursor.close()
    connection.close()

    return render_template(
        "start_application.html",
        program=program
    )

# =========================================================
# APPLICATION DETAILS
# =========================================================

@app.route(
    "/application/<int:application_id>"
)
def application_details(application_id):

    if not session.get("user_id"):

        return redirect(
            url_for("login")
        )

    user_id = session["user_id"]

    connection = get_db_connection()

    cursor = connection.cursor(
        cursor_factory=psycopg2.extras.RealDictCursor
    )

    cursor.execute(
        """
        SELECT
            a.id,
            a.status,
            a.created_at,

            p.id AS program_id,
            p.code,
            p.name,
            p.degree,
            p.duration,
            p.language

        FROM applications a

        JOIN programs p
            ON p.id = a.program_id

        WHERE
            a.id = %s
            AND
            a.user_id = %s
        """,
        (
            application_id,
            user_id
        )
    )

    application = cursor.fetchone()

    cursor.close()
    connection.close()

    if application is None:

        return "Application not found", 404

    return render_template(
        "application_details.html",
        application=application
    )

# =========================================================
# PREFERENCE QUIZ
# =========================================================

@app.route(
    "/preference-quiz",
    methods=["GET", "POST"]
)
def preference_quiz():

    if request.method == "POST":

        interest_area = request.form.get(
            "interest_area"
        )


        favorite_subjects = (
            request.form.getlist(
                "favorite_subjects"
            )
        )


        preferred_activity = (
            request.form.get(
                "preferred_activity"
            )
        )


        career_priority = (
            request.form.get(
                "career_priority"
            )
        )


        financing_plan = (
            request.form.get(
                "financing_plan"
            )
        )


        budget = request.form.get(
            "budget"
        )


        if budget == "":

            budget = None

        elif budget is not None:

            budget = int(budget)


        user_id = session.get(
            "user_id"
        )


        connection = (
            get_db_connection()
        )

        cursor = connection.cursor()


        cursor.execute(
            """
            INSERT INTO preference_quiz (

                user_id,

                interest_area,

                favorite_subjects,

                preferred_activity,

                career_priority,

                financing_plan,

                budget
            )

            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s
            )

            RETURNING id
            """,
            (
                user_id,

                interest_area,

                favorite_subjects,

                preferred_activity,

                career_priority,

                financing_plan,

                budget
            )
        )


        quiz_id = (
            cursor.fetchone()[0]
        )


        connection.commit()


        cursor.close()
        connection.close()


        return redirect(
            url_for(
                "preference_quiz_result",
                quiz_id=quiz_id
            )
        )


    return render_template(
        "preference_quiz.html"
    )


# =========================================================
# PREFERENCE QUIZ RESULT
# =========================================================

@app.route(
    "/preference-quiz/result/<int:quiz_id>"
)
def preference_quiz_result(quiz_id):

    connection = (
        get_db_connection()
    )

    cursor = connection.cursor()


    cursor.execute(
        """
        SELECT
            interest_area,
            favorite_subjects,
            preferred_activity,
            career_priority,
            financing_plan,
            budget

        FROM preference_quiz

        WHERE id = %s
        """,
        (
            quiz_id,
        )
    )


    result = cursor.fetchone()


    cursor.close()
    connection.close()


    if result is None:

        return (
            "Quiz result not found",
            404
        )


    quiz = {

        "interest_area":
            result[0],

        "favorite_subjects":
            result[1],

        "preferred_activity":
            result[2],

        "career_priority":
            result[3],

        "financing_plan":
            result[4],

        "budget":
            result[5]

    }


    recommendations = (
        calculate_recommendations(
            quiz
        )
    )


    return render_template(

        "preference_quiz_result.html",

        quiz=quiz,

        recommendations=recommendations

    )
@app.route("/logout")
def logout():

    session.clear()

    return redirect(
        url_for("home")
    )

# =========================================================
# RUN APPLICATION
# =========================================================

if __name__ == "__main__":

    app.run(debug=True)