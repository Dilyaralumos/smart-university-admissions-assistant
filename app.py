"""SDU admissions: browse, compare and explore programs with explicit filters."""
from contextlib import closing
from functools import wraps
from datetime import timezone
from math import ceil
from zoneinfo import ZoneInfo
import hmac
import os
import secrets
import uuid
from pathlib import Path
from urllib.parse import urlsplit
import psycopg2
import psycopg2.extras
from flask import Flask, abort, flash, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from chat_routes import chat, limiter
from config import Config
from services.catalog import AREAS, LANGUAGES, combinations_for, filter_programs, normalize_programs, score_note, subject_label
from services.applications import (
    DOCUMENT_TYPES, REQUIRED_APPLICATION_DOC_TYPES, document_is_locked,
    lock_applicant, file_available,
)
from application_routes import register_application_routes

app = Flask(__name__)
app.config.from_object(Config)
if not app.config['SECRET_KEY']:
    raise RuntimeError('Set SECRET_KEY in .env before starting Flask')
limiter.init_app(app)
app.register_blueprint(chat)
STEP_FIELDS = ['area', 'combination', 'language', 'score']
STEP_LABELS = ['Направление', 'Предметы ЕНТ', 'Язык обучения', 'Балл ЕНТ']


def get_db_connection():
    if not app.config['DATABASE_URL']:
        raise RuntimeError('Set DATABASE_URL in .env')
    return psycopg2.connect(app.config['DATABASE_URL'], connect_timeout=10)


def load_catalog():
    if app.config.get('CATALOG_LOADER'):
        return app.config['CATALOG_LOADER']()
    # Staff can publish/archive from any worker. Read the current catalog so
    # another process cannot keep serving an archived program for five minutes.
    with closing(get_db_connection()) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute('''SELECT p.id, p.code, p.name, p.description, p.degree, p.duration,
            p.ects, p.grant_score, p.paid_score, p.language, p.directions, p.skills,
            p.career, p.disciplines
            FROM programs p
            WHERE p.is_active IS TRUE
            ORDER BY p.code''')
        programs = normalize_programs(cur.fetchall())
    return programs


def csrf_token():
    if 'form_csrf' not in session:
        session['form_csrf'] = secrets.token_urlsafe(32)
    return session['form_csrf']


def check_csrf():
    expected = session.get('form_csrf', '')
    supplied = request.form.get('csrf_token', '')
    if not expected or not supplied.isascii() or not hmac.compare_digest(expected, supplied):
        abort(400, description='Страница устарела. Обновите её и попробуйте ещё раз.')


@app.context_processor
def shared_ui():
    return {'csrf_token': csrf_token, 'areas': AREAS, 'languages': LANGUAGES,
            'compare_codes': session.get('compare_codes', []), 'step_labels': STEP_LABELS}


def next_url(default):
    target = request.form.get('next', '')
    if target.startswith('/') and not target.startswith('//') and not urlsplit(target).netloc and '\\' not in target:
        return target
    return url_for(default)

FILE_RULES = {
    'pdf': ('application/pdf', b'%PDF-'),
    'jpg': ('image/jpeg', b'\xff\xd8\xff'),
    'jpeg': ('image/jpeg', b'\xff\xd8\xff'),
    'png': ('image/png', b'\x89PNG\r\n\x1a\n'),
}

DOCUMENT_STATUSES = {
    'pending': 'На проверке',
    'approved': 'Принят',
    'rejected': 'Отклонён',
}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('user_id'):
            flash('Войдите в аккаунт, чтобы открыть личный кабинет.', 'info')
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapped    

LOCAL_TZ = ZoneInfo('Asia/Almaty')


@app.template_filter('local_time')
def local_time(value):
    if value is None:
        return 'Не зафиксировано'
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ).strftime('%d.%m.%Y %H:%M')


@app.template_filter('subject_label')
def translated_subjects(value):
    return subject_label(value) if value and value != 'not_specified' else 'Не указаны в каталоге'


register_application_routes(app, lambda: get_db_connection(), login_required, check_csrf)

@app.route('/')
def home():
    if session.get('user_id') and session.get('role') == 'officer':
        return redirect(url_for('review.officer_home'))
    return render_template('home.html', active_nav='home')


@app.route('/home')
def home_page():
    return home()


@app.route('/admission')
def admission():
    return render_template('admission.html', active_nav='admission')


@app.route('/programs')
def programs():
    catalog = load_catalog()
    choices = {field: request.args.get(field, '').strip() for field in ('q', 'area', 'combination', 'language')}
    score_text = request.args.get('score', '').strip()
    score, error = None, None
    if score_text:
        if len(score_text) > 3 or not score_text.isascii() or not score_text.isdigit() or not 0 <= int(score_text) <= 140:
            error = 'Введите целое число от 0 до 140 или оставьте поле пустым.'
        else:
            score = int(score_text)
    results = [{**p, 'score_note': score_note(p, score)} for p in filter_programs(catalog, choices)]
    result_total = len(results)
    per_page = 4
    pages = max(1, ceil(result_total / per_page))
    try:
        page = int(request.args.get('page', '1'))
    except (TypeError, ValueError):
        abort(400, description='Неверный номер страницы.')
    page = max(1, min(page, pages))
    results = results[(page - 1) * per_page:page * per_page]
    return render_template('programs.html', active_nav='programs', programs=results, total=len(catalog),
                           result_total=result_total, page=page, pages=pages,
                           choices=choices, combinations=combinations_for(catalog), score_text=score_text,
                           search_error=error), (400 if error else 200)


@app.route('/programs/<code>')
def program_detail(code):
    program = next((p for p in load_catalog() if p['code'] == code), None)
    if program is None:
        abort(404)
    return render_template('program_detail.html', program=program, active_nav='programs')



# =============================================
# US-08 — Начать подачу заявки
# =============================================


# ==========================================
# US-08 — Начало подачи заявки
# ==========================================

@app.route('/programs/<code>/apply', methods=['GET', 'POST'])
@login_required
def start_application(code):

    # 1. Находим выбранную программу
    program = next(
        (p for p in load_catalog()
         if p['code'] == code),
        None
    )

    if program is None:
        abort(404)

    user_id = session['user_id']
    program_id = program['id']

    # 2. Проверяем существующую заявку
    with closing(get_db_connection()) as conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT id FROM programs
                WHERE id = %s AND code = %s AND is_active IS TRUE''', (program_id, code))
            if cur.fetchone() is None:
                abort(404)
            cur.execute("""
                SELECT id
                FROM applications
                WHERE user_id = %s
                  AND program_id = %s
            """, (user_id, program_id))

            existing = cur.fetchone()

    if existing:
        flash(
            'Вы уже начали подачу заявки '
            'на эту программу.',
            'info'
        )
        return redirect(url_for('my_applications'))

    # Возможные профильные предметы
    
    # Возможные профильные предметы
    combinations = [
        item for item in combinations_for([program])
    ]

    # Если профильные предметы не указаны
    if not combinations:
        combinations = [{
            'value': 'not_specified',
            'label': 'Уточняется в приёмной комиссии'
        }]



    financing_options = {
        'grant': 'Грант',
        'paid': 'Платное обучение',
        'both': 'Рассматриваю оба варианта'
    }

    errors = []
    form_data = {
        'ent_score': '',
        'profile_subjects': '',
        'financing_plan': ''
    }

    # 3. Обрабатываем отправленную форму
    if request.method == 'POST':

        check_csrf()

        form_data = {
            'ent_score': request.form.get(
                'ent_score', ''
            ).strip(),
            'profile_subjects': request.form.get(
                'profile_subjects', ''
            ).strip(),
            'financing_plan': request.form.get(
                'financing_plan', ''
            ).strip()
        }

        score_text = form_data['ent_score']
        subjects = form_data['profile_subjects']
        financing = form_data['financing_plan']

        # Проверка балла ЕНТ
        if (
            len(score_text) > 3
            or not score_text.isascii()
            or not score_text.isdigit()
            or not 0 <= int(score_text) <= 140
        ):
            errors.append(
                'Введите корректный балл ЕНТ от 0 до 140.'
            )

        # Проверка профильных предметов
        allowed_subjects = {
            item['value'] for item in combinations
        }

        if (
            not subjects
            or subjects not in allowed_subjects
        ):
            errors.append(
                'Выберите профильные предметы '
                'из доступных вариантов.'
            )

        # Проверка финансирования
        if financing not in financing_options:
            errors.append(
                'Выберите форму финансирования.'
            )

        # 4. Сохраняем только корректные данные
        if not errors:

            with closing(get_db_connection()) as conn:
                with conn.cursor() as cur:
                    # Recheck in the insertion transaction. Archiving must wait
                    # until this draft commits, or make this request fail.
                    cur.execute('''SELECT id FROM programs
                        WHERE id = %s AND code = %s AND is_active IS TRUE FOR SHARE''',
                        (program_id, code))
                    if cur.fetchone() is None:
                        abort(404)

                    cur.execute("""
                        INSERT INTO applications (
                            user_id,
                            program_id,
                            ent_score,
                            profile_subjects,
                            financing_plan,
                            status
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, 'Draft'
                        )
                        ON CONFLICT (user_id, program_id)
                        DO NOTHING
                        RETURNING id
                    """, (
                        user_id,
                        program_id,
                        int(score_text),
                        subjects,
                        financing
                    ))

                    result = cur.fetchone()
                    conn.commit()

            
            if result:
                application_id = result[0]

                flash(
                    'Черновик заявки создан. '
                    'Теперь подготовьте документы.',
                    'success'
                )

                return redirect(
                    url_for(
                        'application_detail',
                        application_id=application_id,
                        tab='checklist'
                    )
                )

            flash(
                'Заявка на эту программу уже существует.',
                'info'
            )

            return redirect(
                url_for('my_applications')
            )


    # 5. Показываем страницу с формой
    return render_template(
        'start_application.html',
        program=program,
        combinations=combinations,
        financing_options=financing_options,
        errors=errors,
        form_data=form_data,
        active_nav='programs'
    ), (400 if errors else 200)


# =============================================
# US-08 — Мои заявки
# =============================================

@app.route('/applications')
@login_required
def my_applications():

    user_id = session['user_id']
    try:
        page = int(request.args.get('page', '1'))
    except (TypeError, ValueError):
        abort(400, description='Неверный номер страницы.')
    if page < 1:
        abort(400, description='Неверный номер страницы.')

    with closing(get_db_connection()) as conn:
        with conn.cursor(
            cursor_factory=psycopg2.extras.RealDictCursor
        ) as cur:

            cur.execute('SELECT COUNT(*) AS total FROM applications WHERE user_id = %s', (user_id,))
            total = cur.fetchone()['total']
            per_page = 4
            pages = max(1, ceil(total / per_page))
            page = min(page, pages)

            cur.execute("""
                SELECT
                        a.id,
    a.program_id,
    p.name AS program_name,
    p.code AS program_code,
    a.ent_score,
    a.profile_subjects,
    a.financing_plan,
    a.status,
    a.created_at
                FROM applications a
                JOIN programs p
                    ON p.id = a.program_id
                WHERE a.user_id = %s
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT %s OFFSET %s
            """, (user_id, per_page, (page - 1) * per_page))

            applications = cur.fetchall()

    return render_template(
        'my_applications.html',
        applications=applications,
        page=page,
        pages=pages,
        total=total,
        active_nav='applications'
    )

# ==========================================
# US-08 / US-09 / US-10
# Общая страница оформления заявки
# ==========================================


@app.route('/applications/<int:application_id>')
@login_required
def application_detail(application_id):

    user_id = session['user_id']

    with closing(get_db_connection()) as conn:
        with conn.cursor(
            cursor_factory=psycopg2.extras.RealDictCursor
        ) as cur:

            # Получаем заявку пользователя
            cur.execute("""
                SELECT
                    a.id,
                    a.user_id,
                    a.program_id,
                    a.ent_score,
                    a.profile_subjects,
                    a.financing_plan,
                    a.status,
                    a.created_at,
                    p.name AS program_name,
                    p.code AS program_code
                FROM applications a
                JOIN programs p ON p.id = a.program_id
                WHERE a.id = %s
                  AND a.user_id = %s
            """, (application_id, user_id))

            application = cur.fetchone()

            if application is None:
                abort(404)

            if application['status'] != 'Draft':
                return redirect(url_for('review.status', application_id=application_id))

            # Документы, прикреплённые к заявке
            cur.execute("""
                SELECT
                    d.id,
                    d.doc_type,
                    d.original_filename,
                    d.status,
                    d.uploaded_at,
                    d.stored_filename,
                    d.file_size
                FROM documents d
                JOIN application_document_links l
                    ON l.document_id = d.id
                WHERE l.application_id = %s
                  AND d.user_id = %s
                ORDER BY d.uploaded_at DESC, d.id DESC
            """, (application_id, user_id))

            documents = cur.fetchall()

            # Все документы пользователя,
            # которые можно использовать повторно
            cur.execute("""
                SELECT
                    d.id,
                    d.doc_type,
                    d.original_filename,
                    d.status,
                    d.uploaded_at
                FROM documents d
                WHERE d.user_id = %s
                  AND d.doc_type = ANY(%s)
                  AND d.status <> 'rejected'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM application_document_links l
                      WHERE l.application_id = %s
                        AND l.document_id = d.id
                  )
                ORDER BY d.uploaded_at DESC, d.id DESC
            """, (
                user_id,
                REQUIRED_APPLICATION_DOC_TYPES,
                application_id
            ))

            available_documents = cur.fetchall()

    # Формируем чек-лист
    checklist = []

    for doc_type in REQUIRED_APPLICATION_DOC_TYPES:

        matching = [
            d for d in documents
            if d['doc_type'] == doc_type
            and d['status'] != 'rejected'
            and file_available(d, app.config['UPLOAD_FOLDER'])
        ]

        latest = matching[0] if matching else None

        checklist.append({
            'type': doc_type,
            'name': DOCUMENT_TYPES[doc_type],
            'uploaded': latest is not None,
            'document': latest
        })

    # Прогресс
    uploaded_count = sum(
        1 for item in checklist
        if item['uploaded']
    )

    total_count = len(checklist)

    progress = round(
        uploaded_count / total_count * 100
    ) if total_count else 0

    financing_labels = {
        'grant': 'Грант',
        'paid': 'Платное обучение',
        'both': 'Оба варианта'
    }

    return render_template(
        'application_detail.html',
        application=application,
        checklist=checklist,
        documents=documents,
        available_documents=available_documents,
        uploaded_count=uploaded_count,
        total_count=total_count,
        progress=progress,
        financing_labels=financing_labels,
        document_statuses=DOCUMENT_STATUSES,
        document_types=DOCUMENT_TYPES,
        active_nav='applications'
    )

# Прикрепить ранее загруженный документ к заявке

@app.post('/applications/<int:application_id>/attach-document')
@login_required
def attach_existing_document(application_id):

    check_csrf()

    user_id = session['user_id']

    try:
        document_id = int(
            request.form.get('document_id', '')
        )
    except (ValueError, TypeError):
        abort(400)

    with closing(get_db_connection()) as conn:
        with conn.cursor() as cur:

            lock_applicant(cur, user_id)

            # Проверяем, что заявка принадлежит
            # пользователю и ещё не отправлена
            cur.execute("""
                SELECT status
                FROM applications
                WHERE id = %s
                  AND user_id = %s
            """, (application_id, user_id))

            application = cur.fetchone()
            if application is None:
                abort(404)
            if application[0] != 'Draft':
                abort(409, description='Заявка уже отправлена. Изменить её документы нельзя.')

            # Проверяем документ и его владельца
            cur.execute("""
                SELECT doc_type
                FROM documents
                WHERE id = %s
                  AND user_id = %s
                  AND status <> 'rejected'
            """, (document_id, user_id))

            document = cur.fetchone()

            if document is None:
                abort(404)

            if document[0] not in REQUIRED_APPLICATION_DOC_TYPES:
                abort(400)

            # Прикрепляем без повторной загрузки файла
            cur.execute("""
                INSERT INTO application_document_links (
                    application_id,
                    document_id
                )
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
            """, (application_id, document_id))

            conn.commit()

    flash(
        'Документ прикреплён к заявке.',
        'success'
    )

    return redirect(
        url_for(
            'application_detail',
            application_id=application_id,
            tab='checklist'
        )
    )
  


@app.route('/search')
def search_programs():
    query = request.args.get('query', '').strip()
    matches = filter_programs(load_catalog(), {'q': query})[:8] if query else []
    return {'programs': [{'code': p['code'], 'name': p['name'], 'url': url_for('program_detail', code=p['code'])} for p in matches]}


@app.route('/ent-search')
def ent_search():
    return redirect(url_for('programs', combination=request.args.get('combination', '').replace('|None', ''),
                            score=request.args.get('score', '')))


@app.route('/compare')
def compare():
    codes = session.get('compare_codes', [])
    catalog = {p['code']: p for p in load_catalog()}
    chosen = [catalog[code] for code in codes if code in catalog]
    return render_template('compare.html', programs=chosen, active_nav='programs')


@app.post('/compare/<code>')
def compare_toggle(code):
    check_csrf()
    if code not in {p['code'] for p in load_catalog()}:
        abort(404)
    codes = list(session.get('compare_codes', []))
    if code in codes:
        codes.remove(code)
        flash('Программа убрана из сравнения.', 'success')
    elif len(codes) >= 3:
        flash('Можно сравнить до трёх программ. Уберите одну, чтобы добавить другую.', 'error')
    else:
        codes.append(code)
        flash('Программа добавлена в сравнение.', 'success')
    session['compare_codes'] = codes
    return redirect(next_url('compare'))


@app.route('/preference-quiz', methods=['GET', 'POST'])
def preference_quiz():
    if request.method == 'POST':
        check_csrf()
        if request.form.get('restart') == '1':
            session.pop('program_selection', None)
        return redirect(url_for('selection_step', step=1))
    answers = session.get('program_selection', {})
    resume = next((i + 1 for i, field in enumerate(STEP_FIELDS) if field not in answers), 4)
    return render_template('preference_quiz.html', active_nav='selection', answers=answers, resume=resume)


def step_options(step, catalog):
    if step == 1:
        return [{'value': key, 'label': value[0], 'description': value[1], 'symbol': value[2]} for key, value in AREAS.items()]
    if step == 2:
        return combinations_for(catalog)
    if step == 3:
        present = {language for p in catalog for language in p['language_codes']}
        return [{'value': key, 'label': label} for key, label in LANGUAGES.items() if key in present]
    return []


@app.route('/preference-quiz/step/<int:step>', methods=['GET', 'POST'])
def selection_step(step):
    if step not in range(1, 5):
        abort(404)
    answers = dict(session.get('program_selection', {}))
    for index in range(step - 1):
        if STEP_FIELDS[index] not in answers:
            return redirect(url_for('selection_step', step=index + 1))
    catalog = load_catalog()
    options = step_options(step, catalog)
    field, error = STEP_FIELDS[step - 1], None
    value = answers.get(field, '')
    if request.method == 'POST':
        check_csrf()
        value = request.form.get(field, '').strip()
        action = request.form.get('action', 'next')
        if step == 4:
            if action == 'skip':
                value = ''
            if value and (len(value) > 3 or not value.isascii() or not value.isdigit() or not 0 <= int(value) <= 140):
                error = 'Введите целое число от 0 до 140. Если балла ещё нет, пропустите этот шаг.'
        elif value not in {option['value'] for option in options} | {'any'}:
            error = 'Выберите один вариант. Если пока не знаете, выберите «Пока не определился».'
        if action == 'back':
            if not error:
                answers[field] = value
                session['program_selection'] = answers
            return redirect(url_for('selection_step', step=step - 1) if step > 1 else url_for('preference_quiz'))
        if not error:
            answers[field] = value
            session['program_selection'] = answers
            return redirect(url_for('selection_step', step=step + 1) if step < 4 else url_for('selection_result'))
    titles = ['Какие направления вам интересны?', 'Какие у вас профильные предметы?',
              'На каком языке хотите учиться?', 'Какой у вас балл ЕНТ?']
    hints = ['Выберите направление, которое хотите изучить. Его можно изменить позже.',
             'Покажем программы с этой комбинацией из каталога. Если предметы ещё не выбраны, оставим все варианты.',
             'Учтём языки, указанные в каталоге. Требования к уровню языка уточняются отдельно.',
             'Необязательный шаг. Сравним балл с ориентирами каталога, но не будем скрывать программы.']
    return render_template('selection_step.html', active_nav='selection', step=step, field=field,
                           title=titles[step - 1], hint=hints[step - 1], options=options, value=value, error=error), (400 if error else 200)


@app.route('/preference-quiz/result')
def selection_result():
    answers = session.get('program_selection', {})
    for i, field in enumerate(STEP_FIELDS):
        if field not in answers:
            return redirect(url_for('selection_step', step=i + 1))
    catalog = load_catalog()
    score = int(answers['score']) if answers['score'] else None
    results = [{**p, 'score_note': score_note(p, score)} for p in filter_programs(catalog, answers)]
    labels = []
    for step, field in enumerate(STEP_FIELDS, 1):
        value = answers[field]
        if field == 'score':
            label = value + ' баллов' if value else 'Балл пока не указан'
        else:
            label = next((o['label'] for o in step_options(step, catalog) if o['value'] == value), 'Без ограничения')
        labels.append({'step': step, 'title': STEP_LABELS[step - 1], 'label': label})
    return render_template('preference_quiz_result.html', active_nav='selection', programs=results, answers=answers, labels=labels)


@app.route('/preference-quiz/result/<int:quiz_id>')
def preference_quiz_result(quiz_id):
    flash('Подбор обновлён: теперь программы можно выбрать по условиям обучения, без теста личности.', 'info')
    return redirect(url_for('preference_quiz'))



@app.route('/documents/upload', methods=['GET', 'POST'])
@login_required
def upload_document():
    max_size = app.config['MAX_UPLOAD_SIZE']
    if request.method == 'POST':
        # Set BEFORE parsing multipart data. The 413 handler explains the limit.
        request.max_content_length = max_size + 64 * 1024
        check_csrf()
    application_id_text = (request.form.get('application_id') if request.method == 'POST'
                           else request.args.get('application_id'))
    application_id = None
    if application_id_text:
        try:
            application_id = int(application_id_text)
        except (ValueError, TypeError):
            abort(400)

    def check_draft(cur):
        if application_id is None:
            return
        cur.execute('SELECT status FROM applications WHERE id = %s AND user_id = %s',
                    (application_id, session['user_id']))
        row = cur.fetchone()
        if row is None:
            abort(404)
        if row[0] != 'Draft':
            abort(409, description='Заявка уже отправлена. Добавлять в неё файлы нельзя.')

    upload_document_types = ({key: DOCUMENT_TYPES[key] for key in REQUIRED_APPLICATION_DOC_TYPES}
                             if application_id is not None else DOCUMENT_TYPES)
    if application_id is not None:
        with closing(get_db_connection()) as conn, conn.cursor() as cur:
            check_draft(cur)
    if request.method == 'POST':
        doc_type = request.form.get('doc_type', '')
        file = request.files.get('file')
        problem, data, ext = None, b'', ''
        if doc_type not in upload_document_types:
            problem = 'Выберите тип документа.'
        elif not file or not file.filename:
            problem = 'Выберите файл для загрузки.'
        else:
            ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
            data = file.read(max_size + 1)
            if ext not in app.config['ALLOWED_UPLOAD_EXTENSIONS']:
                problem = 'Допустимы только файлы PDF, JPG и PNG.'
            elif not data:
                problem = 'Файл пустой.'
            elif len(data) > max_size:
                problem = f'Файл слишком большой. Максимум {max_size // (1024 * 1024)} МБ.'
            elif not data.startswith(FILE_RULES[ext][1]):
                problem = 'Содержимое файла не совпадает с его форматом.'
        if problem:
            flash(problem, 'error')
            return redirect(url_for('upload_document', application_id=application_id))

        folder = Path(app.config['UPLOAD_FOLDER'])
        folder.mkdir(parents=True, exist_ok=True)
        stored_name = f'{uuid.uuid4().hex}.{ext}'
        path = folder / stored_name
        try:
            with closing(get_db_connection()) as conn, conn, conn.cursor() as cur:
                lock_applicant(cur, session['user_id'])
                # Recheck inside the transaction: another tab may have submitted.
                check_draft(cur)
                path.write_bytes(data)
                path.chmod(0o600)
                cur.execute("""INSERT INTO documents
                    (user_id, application_id, doc_type, original_filename,
                     stored_filename, content_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                    (session['user_id'], application_id, doc_type, Path(file.filename).name[:255],
                     stored_name, FILE_RULES[ext][0], len(data)))
                document_id = cur.fetchone()[0]
                if application_id is not None:
                    cur.execute("""INSERT INTO application_document_links
                        (application_id, document_id) VALUES (%s, %s) ON CONFLICT DO NOTHING""",
                        (application_id, document_id))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        flash('Документ успешно загружен.', 'success')
        if application_id is not None:
            return redirect(url_for('application_detail', application_id=application_id, tab='checklist'))
        return redirect(url_for('my_documents'))
    return render_template('upload_document.html', active_nav='documents',
        document_types=upload_document_types, max_mb=max_size // (1024 * 1024), application_id=application_id)


@app.route('/documents')
@login_required
def my_documents():
    with closing(get_db_connection()) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute('''SELECT id, doc_type, original_filename, file_size, status, uploaded_at
                       FROM documents WHERE user_id = %s
                       ORDER BY uploaded_at DESC, id DESC''', (session['user_id'],))
        documents = cur.fetchall()
        for document in documents:
            document['locked'] = document_is_locked(cur, document['id'])
    return render_template('my_documents.html', active_nav='documents', documents=documents,
                           document_types=DOCUMENT_TYPES, statuses=DOCUMENT_STATUSES)                          

@app.route('/documents/<int:doc_id>/download')
@login_required
def download_document(doc_id):
    with closing(get_db_connection()) as conn, conn.cursor() as cur:
        cur.execute('''SELECT stored_filename, original_filename, content_type
                       FROM documents WHERE id = %s AND user_id = %s''',
                    (doc_id, session['user_id']))
        row = cur.fetchone()
    if row is None:
        abort(404)
    response = send_from_directory(app.config['UPLOAD_FOLDER'], row[0], mimetype=row[2],
                                   as_attachment=True, download_name=row[1])
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'private, no-store'
    return response

@app.post('/documents/<int:doc_id>/delete')
@login_required
def delete_document(doc_id):
    check_csrf()
    with closing(get_db_connection()) as conn, conn, conn.cursor() as cur:
        lock_applicant(cur, session['user_id'])
        cur.execute('SELECT stored_filename FROM documents WHERE id = %s AND user_id = %s',
                    (doc_id, session['user_id']))
        row = cur.fetchone()
        if row is None:
            abort(404)
        if document_is_locked(cur, doc_id):
            abort(409, description='Этот документ входит в отправленную заявку и защищён от удаления.')
        cur.execute('DELETE FROM documents WHERE id = %s AND user_id = %s', (doc_id, session['user_id']))
    (Path(app.config['UPLOAD_FOLDER']) / row[0]).unlink(missing_ok=True)
    flash('Документ удалён.', 'success')
    return redirect(url_for('my_documents'))


@app.route('/login', methods=['GET', 'POST'])
@limiter.limit('10 per minute', methods=['POST'])
def login():
    errors, values = {}, {}
    if request.method == 'POST':
        check_csrf()
        values = {'username': request.form.get('username', '').strip()}
        password = request.form.get('password', '')
        if not values['username']:
            errors['username'] = 'Введите имя пользователя.'
        if not password:
            errors['password'] = 'Введите пароль.'
        if not errors:
            with closing(get_db_connection()) as conn, conn.cursor() as cur:
                cur.execute('SELECT id, password, role FROM users WHERE username = %s', (values['username'],))
                user = cur.fetchone()
            if user and check_password_hash(user[1], password):
                session['user_id'], session['username'] = user[0], values['username']
                session['role'] = user[2]
                flash('Вы вошли в аккаунт.', 'success')
                return redirect(url_for('review.officer_home' if user[2] == 'officer' else 'home'))
            errors['form'] = 'Не удалось войти. Проверьте имя пользователя и пароль.'
    return render_template('login.html', errors=errors, values=values), (400 if errors else 200)


@app.route('/signup', methods=['GET', 'POST'])
@limiter.limit('5 per minute', methods=['POST'])
def signup():
    errors, values = {}, {}
    if request.method == 'POST':
        check_csrf()
        values = {key: request.form.get(key, '').strip() for key in ('iin', 'username')}
        password = request.form.get('password', '')
        if not values['iin'].isascii() or not values['iin'].isdigit() or len(values['iin']) != 12:
            errors['iin'] = 'ИИН должен содержать 12 цифр.'
        if not 3 <= len(values['username']) <= 50:
            errors['username'] = 'Введите от 3 до 50 символов.'
        if not 8 <= len(password) <= 128:
            errors['password'] = 'Пароль должен содержать от 8 до 128 символов.'
        if not errors:
            with closing(get_db_connection()) as conn, conn.cursor() as cur:
                cur.execute('SELECT id FROM users WHERE username = %s OR iin = %s', (values['username'], values['iin']))
                if cur.fetchone():
                    errors['form'] = 'Аккаунт с таким именем или ИИН уже существует. Попробуйте войти.'
                else:
                    cur.execute('INSERT INTO users (iin, username, password) VALUES (%s, %s, %s) RETURNING id',
                                (values['iin'], values['username'], generate_password_hash(password)))
                    user_id = cur.fetchone()[0]
                    conn.commit()
                    session['user_id'], session['username'] = user_id, values['username']
                    session['role'] = 'applicant'
                    flash('Аккаунт создан. Добро пожаловать!', 'success')
                    return redirect(url_for('home'))
    return render_template('signup.html', errors=errors, values=values), (400 if errors else 200)


@app.route('/logout')
def logout():
    session.pop('user_id', None)
    session.pop('username', None)
    session.pop('role', None)
    flash('Вы вышли из аккаунта.', 'success')
    return redirect(url_for('home'))


@app.route('/test-db')
def test_db():
    try:
        with closing(get_db_connection()) as conn, conn.cursor() as cur:
            cur.execute('SELECT 1')
        return 'Database connection works'
    except Exception:
        return 'Database unavailable', 503


@app.errorhandler(psycopg2.Error)
def database_unavailable(exc):
    app.logger.warning('Catalog database unavailable: %s', type(exc).__name__)
    return render_template('error.html', title='Данные временно недоступны',
                           message='Не удалось загрузить данные. Попробуйте обновить страницу через минуту. Главная страница и помощник остаются доступны.'), 503


@app.errorhandler(404)
def page_not_found(exc):
    return render_template('error.html', title='Эта страница не найдена', message='Возможно, ссылка устарела. Перейдите в каталог или начните подбор программы.'), 404


@app.errorhandler(400)
def bad_request(exc):
    return render_template('error.html', title='Не удалось отправить форму', message=exc.description), 400


@app.errorhandler(403)
@app.errorhandler(409)
def application_action_unavailable(exc):
    return render_template('error.html', title='Действие недоступно', message=exc.description), exc.code


@app.errorhandler(413)
def upload_too_large(exc):
    if request.endpoint != 'upload_document':
        return render_template('error.html', title='Форма слишком большая',
            message='Объём отправленных данных превышает допустимый. Сократите текст и повторите отправку.'), 413
    return render_template('error.html', title='Файл слишком большой',
        message=f"Максимальный размер файла — {app.config['MAX_UPLOAD_SIZE'] // (1024 * 1024)} МБ. Вернитесь к загрузке и выберите файл меньшего размера."), 413


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.getenv('PORT', '5001')), debug=os.getenv('FLASK_DEBUG', '0') == '1')
