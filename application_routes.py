"""Application submission, status decisions, and officer program management."""
from contextlib import closing
from functools import wraps
from math import ceil
import re

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for, send_from_directory
from psycopg2.extras import RealDictCursor

from services.applications import (
    DOCUMENT_TYPES, FINANCING_LABELS, NEXT_STEPS, STATUS_LABELS,
    attached_documents, fetch_application, file_available, lock_applicant,
    submission_checklist, submission_errors,
)
from services.catalog import SUBJECTS_BY_CODE, subject_label
from services.program_choices import MAX_SELECTIONS, MULTI_FIELDS, SINGLE_CHOICES, encode_terms, program_choices, selected_terms
from services.navigation import breadcrumb_items

STATUS_TRANSITIONS = {
    'Submitted': {'Under Review'},
    'Under Review': {'Accepted', 'Rejected'},
}
PROGRAM_TEXT_FIELDS = {
    'degree': 80, 'duration': 100, 'language': 120,
    'description': 8000, 'directions': 4000, 'skills': 4000,
    'career': 4000, 'disciplines': 4000,
}
PROGRAM_FIELD_LABELS = {
    'code': 'Код программы', 'name': 'Название', 'ects': 'Кредиты ECTS',
    'grant_score': 'Балл для гранта', 'paid_score': 'Балл для платного обучения',
    'degree': 'Степень', 'duration': 'Срок обучения', 'language': 'Язык обучения',
    'description': 'Краткое описание', 'directions': 'Направления', 'skills': 'Навыки',
    'career': 'Карьерные возможности', 'disciplines': 'Дисциплины',
}
PROGRAM_REQUIRED_FIELDS = ('code', 'name', 'degree', 'duration', 'language',
                           'ects', 'grant_score', 'paid_score', 'description')
PROGRAM_CODE_PATTERN = r'[A-Za-z0-9]{1,7}'


def _search_condition(columns, search):
    # C-locale PostgreSQL databases do not case-fold Cyrillic with ILIKE.
    # Fold Russian/Kazakh explicitly so local and hosted databases agree.
    upper = 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯӘҒҚҢӨҰҮҺІ'
    lower = upper.lower()
    pattern = '%' + search.lower().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
    condition = ' OR '.join(f"translate({column}, '{upper}', '{lower}') ILIKE %s ESCAPE '!'" for column in columns)
    return '(' + condition + ')', [pattern] * len(columns)


def _program_values(form):
    values = {'code': form.get('code', '').strip(), 'name': form.get('name', '').strip()}
    values.update({key: form.get(key, '').strip() for key in PROGRAM_TEXT_FIELDS if key not in MULTI_FIELDS})
    values.update({key: list(dict.fromkeys(item.strip() for item in form.getlist(key) if item.strip()))
                   for key in MULTI_FIELDS})
    for key in ('ects', 'grant_score', 'paid_score'):
        values[key] = form.get(key, '').strip()
    return values


def _validate_program(cur, values, program_id=None, choices=None):
    errors = []
    for key in MULTI_FIELDS:
        if len(values[key]) > MAX_SELECTIONS:
            errors.append(f'Поле «{PROGRAM_FIELD_LABELS[key]}»: выберите не больше {MAX_SELECTIONS} вариантов.')
    for key in PROGRAM_REQUIRED_FIELDS:
        if not values[key]:
            errors.append(f'Поле «{PROGRAM_FIELD_LABELS[key]}» обязательно для заполнения.')
    if values['code'] and not re.fullmatch(PROGRAM_CODE_PATTERN, values['code']):
        errors.append('Код: от 1 до 7 латинских букв и цифр, без пробелов, дефисов и других символов.')
    if len(values['name']) > 200:
        errors.append('Название программы должно быть короче 200 символов.')
    for key, maximum in PROGRAM_TEXT_FIELDS.items():
        if len(encode_terms(values[key]) if key in MULTI_FIELDS else values[key]) > maximum:
            errors.append(f'Поле «{PROGRAM_FIELD_LABELS[key]}» должно быть короче {maximum} символов.')
    for key, label, minimum, maximum in (
        ('ects', 'Кредиты ECTS', 1, 500),
        ('grant_score', 'Балл для гранта', 0, 140),
        ('paid_score', 'Балл для платного обучения', 0, 140),
    ):
        value = values[key]
        if value and (not value.isascii() or not value.isdigit() or len(value) > 3
                       or not minimum <= int(value) <= maximum):
            errors.append(f'Поле «{label}»: укажите целое число от {minimum} до {maximum}.')
    for key in (*SINGLE_CHOICES, *MULTI_FIELDS):
        selected = values[key] if key in MULTI_FIELDS else [values[key]]
        if any(value and value not in choices[key] for value in selected):
            label = PROGRAM_FIELD_LABELS.get(key, 'Кредиты ECTS')
            errors.append(f'Поле «{label}»: выберите значение из списка.')
    if values['code'] and re.fullmatch(PROGRAM_CODE_PATTERN, values['code']):
        cur.execute('SELECT pg_advisory_xact_lock(846212, hashtext(LOWER(%s)))', (values['code'],))
        query = 'SELECT EXISTS (SELECT 1 FROM programs WHERE LOWER(code) = LOWER(%s)'
        params = [values['code']]
        if program_id is not None:
            query += ' AND id <> %s'
            params.append(program_id)
        cur.execute(query + ')', params)
        duplicate = cur.fetchone()
        if duplicate and (duplicate['exists'] if isinstance(duplicate, dict) else duplicate[0]):
            errors.append('Программа с таким кодом уже есть в каталоге.')
    return errors


def _program_db_values(values):
    return [values['code'], values['name'], values['degree'] or None, values['duration'] or None,
            int(values['ects']) if values['ects'] else None,
            int(values['grant_score']) if values['grant_score'] else None,
            int(values['paid_score']) if values['paid_score'] else None,
            values['language'] or None, values['description'] or None,
            *(encode_terms(values[key]) or None for key in MULTI_FIELDS)]


def _officer_queue_params(args):
    """Keep only validated queue filters; never accept a client-provided return URL."""
    search = args.get('q', '').strip()
    status = args.get('status_filter', '') if request.method == 'POST' else args.get('status', '')
    if len(search) > 100:
        abort(400, description='Поисковый запрос не должен быть длиннее 100 символов.')
    if status and status not in set(STATUS_LABELS) - {'Draft'}:
        abort(400, description='Выберите статус из списка.')
    try:
        page = int(args.get('page', '1'))
    except ValueError:
        abort(400, description='Неверный номер страницы.')
    if not 1 <= page <= 100000:
        abort(400, description='Неверный номер страницы.')
    return {**({'q': search} if search else {}), **({'status': status} if status else {}),
            **({'page': page} if page > 1 else {})}


def register_application_routes(app, connect, login_required, check_csrf):
    review = Blueprint('review', __name__)
    app.jinja_env.globals['breadcrumb_items'] = breadcrumb_items
    app.jinja_env.globals['program_selection_limit'] = MAX_SELECTIONS

    @review.before_request
    def program_form_limit():
        if request.method == 'POST' and request.endpoint in {
            'review.officer_program_create', 'review.officer_program_edit'
        }:
            # Allow all text fields, including percent-encoded UTF-8. Keep the
            # smaller default body limit for chat and other forms.
            request.max_content_length = 384 * 1024

    def officer_required(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            # Session role is only a navigation hint. Authorization is checked in
            # PostgreSQL on EVERY request, including downloads and revoked roles.
            with closing(connect()) as conn, conn.cursor() as cur:
                cur.execute('SELECT role FROM users WHERE id = %s', (session['user_id'],))
                row = cur.fetchone()
            if not row or row[0] != 'officer':
                abort(403, description='Этот раздел доступен только сотруднику приёмной комиссии.')
            return view(*args, **kwargs)
        return wrapped

    @review.context_processor
    def labels():
        return dict(application_statuses=STATUS_LABELS, financing_labels=FINANCING_LABELS,
                    document_types=DOCUMENT_TYPES, next_steps=NEXT_STEPS)

    @review.route('/applications/<int:application_id>/submit', methods=['GET', 'POST'])
    @login_required
    def submit(application_id):
        if request.method == 'POST':
            check_csrf()
        with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            if request.method == 'POST':
                lock_applicant(cur, session['user_id'])
            application = fetch_application(cur, application_id, session['user_id'])
            if application is None:
                abort(404)
            if application['status'] != 'Draft':
                # A retry or two clicks never duplicate the submission/event.
                return redirect(url_for('review.status', application_id=application_id))
            documents = attached_documents(cur, application)
            checklist = submission_checklist(documents, app.config['UPLOAD_FOLDER'])
            errors = submission_errors(application, checklist)
            if request.method == 'POST':
                if request.form.get('confirm') != 'yes':
                    errors.append('Подтвердите, что проверили данные и документы.')
                if not errors:
                    cur.execute('''UPDATE applications SET status = 'Submitted',
                        submitted_at = CURRENT_TIMESTAMP,
                        updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'UTC'
                        WHERE id = %s AND user_id = %s AND status = 'Draft' ''',
                        (application_id, session['user_id']))
                    cur.execute('''INSERT INTO application_status_events
                        (application_id, status, actor_id) VALUES (%s, 'Submitted', %s)''',
                        (application_id, session['user_id']))
                    flash('Заявка отправлена. Её можно отслеживать в разделе «Мои заявки».', 'success')
                    return redirect(url_for('review.status', application_id=application_id))
        return render_template('application_submit.html', application=application,
            checklist=checklist, documents=documents, errors=errors,
            active_nav='applications'), (400 if request.method == 'POST' else 200)

    @review.route('/applications/<int:application_id>/edit', methods=['GET', 'POST'])
    @login_required
    def edit(application_id):
        if request.method == 'POST':
            check_csrf()
        with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            if request.method == 'POST':
                lock_applicant(cur, session['user_id'])
            application = fetch_application(cur, application_id, session['user_id'])
            if application is None:
                abort(404)
            if application['status'] != 'Draft':
                abort(409, description='Отправленную заявку нельзя редактировать.')
            subject = SUBJECTS_BY_CODE.get(application['program_code'], 'not_specified')
            combinations = [dict(value=subject, label=subject_label(subject) if subject != 'not_specified'
                                 else 'Уточняется в приёмной комиссии')]
            values = {key: application[key] if application[key] is not None else ''
                      for key in ('ent_score', 'profile_subjects', 'financing_plan')}
            errors = []
            if request.method == 'POST':
                values = {key: request.form.get(key, '').strip() for key in values}
                score = values['ent_score']
                if len(score) > 3 or not score.isascii() or not score.isdigit() or not 0 <= int(score) <= 140:
                    errors.append('Введите корректный балл ЕНТ от 0 до 140.')
                if values['profile_subjects'] != subject:
                    errors.append('Выберите профильные предметы из доступных вариантов.')
                if values['financing_plan'] not in FINANCING_LABELS:
                    errors.append('Выберите форму финансирования.')
                if not errors:
                    cur.execute('''UPDATE applications SET ent_score = %s, profile_subjects = %s,
                        financing_plan = %s, updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'UTC'
                        WHERE id = %s AND user_id = %s AND status = 'Draft' ''',
                        (int(score), values['profile_subjects'], values['financing_plan'], application_id, session['user_id']))
                    flash('Данные черновика сохранены.', 'success')
                    return redirect(url_for('review.submit', application_id=application_id))
        return render_template('start_application.html', editing=True, application=application,
            program={'name': application['program_name'], 'code': application['program_code']},
            combinations=combinations, financing_options=FINANCING_LABELS, form_data=values,
            errors=errors, active_nav='applications'), (400 if errors else 200)

    @review.get('/applications/<int:application_id>/status')
    @login_required
    def status(application_id):
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            application = fetch_application(cur, application_id, session['user_id'])
            if application is None:
                abort(404)
            documents = attached_documents(cur, application)
            cur.execute('''SELECT status, occurred_at, note FROM application_status_events
                WHERE application_id = %s ORDER BY occurred_at, id''', (application_id,))
            events = cur.fetchall()
        decision_note = next((event['note'] for event in reversed(events)
                              if event['status'] == application['status']
                              and event['status'] in {'Accepted', 'Rejected'}), None)
        return render_template('application_status.html', application=application,
                               documents=documents, events=events, decision_note=decision_note,
                               active_nav='applications')

    @review.get('/officer')
    @officer_required
    def officer_home():
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('''SELECT COUNT(*) FILTER (WHERE status = 'Submitted') AS submitted,
                COUNT(*) FILTER (WHERE status = 'Under Review') AS in_review,
                COUNT(*) FILTER (WHERE status IN ('Accepted', 'Rejected')) AS completed,
                COUNT(*) FILTER (WHERE status <> 'Draft') AS total FROM applications''')
            application_counts = cur.fetchone()
            cur.execute('''SELECT COUNT(*) FILTER (WHERE is_active) AS active,
                COUNT(*) FILTER (WHERE NOT is_active) AS archived FROM programs''')
            program_counts = cur.fetchone()
        return render_template('officer_home.html', application_counts=application_counts,
                               program_counts=program_counts, active_nav='officer_home')

    @review.get('/officer/applications')
    @officer_required
    def officer_applications():
        queue_params = _officer_queue_params(request.args)
        status_filter = queue_params.get('status', '')
        search = queue_params.get('q', '')
        page = queue_params.get('page', 1)
        where, params = "a.status <> 'Draft'", []
        if status_filter:
            where += ' AND a.status = %s'
            params.append(status_filter)
        if search:
            if search.isascii() and search.isdigit() and len(search) <= 10:
                where += ' AND a.id = %s'
                params.append(int(search))
            else:
                condition, search_params = _search_condition(('p.name', 'p.code', 'u.username'), search)
                where += ' AND ' + condition
                params.extend(search_params)
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('''SELECT COUNT(*) AS total FROM applications a
                JOIN users u ON u.id = a.user_id JOIN programs p ON p.id = a.program_id
                WHERE ''' + where, params)
            total = cur.fetchone()['total']
            per_page = 4
            pages = max(1, ceil(total / per_page))
            page = min(page, pages)
            cur.execute('''SELECT a.id, a.status, a.submitted_at, a.created_at,
                u.username AS applicant_name, p.code AS program_code, p.name AS program_name
                FROM applications a JOIN users u ON u.id = a.user_id
                JOIN programs p ON p.id = a.program_id WHERE ''' + where + '''
                ORDER BY a.submitted_at DESC NULLS LAST, a.id DESC LIMIT %s OFFSET %s''',
                [*params, per_page, (page - 1) * per_page])
            applications = cur.fetchall()
        queue_params.pop('page', None)
        if page > 1:
            queue_params['page'] = page
        return render_template('officer_applications.html', applications=applications,
            status_filter=status_filter, search=search, page=page, pages=pages,
            total=total, queue_params=queue_params, active_nav='officer')

    @review.get('/officer/applications/<int:application_id>')
    @officer_required
    def officer_application(application_id):
        queue_params = _officer_queue_params(request.args)
        active_tab = request.args.get('tab', 'overview')
        if active_tab not in {'overview', 'history', 'documents'}:
            abort(404)
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            application = fetch_application(cur, application_id)
            if application is None or application['status'] == 'Draft':
                abort(404)
            documents = attached_documents(cur, application)
            for document in documents:
                document['available'] = file_available(document, app.config['UPLOAD_FOLDER'])
            cur.execute('''SELECT status, occurred_at, note FROM application_status_events
                WHERE application_id = %s ORDER BY occurred_at, id''', (application_id,))
            events = cur.fetchall()
        return render_template('officer_application.html', application=application,
                               documents=documents, events=events, active_tab=active_tab,
                               queue_params=queue_params, active_nav='officer')

    @review.post('/officer/applications/<int:application_id>/decision')
    @officer_required
    def decide_application(application_id):
        check_csrf()
        queue_params = _officer_queue_params(request.form)
        detail_url = url_for('review.officer_application', application_id=application_id, **queue_params)
        target_status = request.form.get('status', '').strip()
        note = request.form.get('note', '').strip()
        if len(note) > 500:
            flash('Комментарий должен быть не длиннее 500 символов.', 'error')
            return redirect(detail_url)
        with closing(connect()) as conn, conn, conn.cursor() as cur:
            cur.execute('SELECT status FROM applications WHERE id = %s FOR UPDATE', (application_id,))
            row = cur.fetchone()
            if row is None or row[0] == 'Draft':
                abort(404)
            allowed = STATUS_TRANSITIONS.get(row[0], set())
            if target_status not in allowed:
                flash('Этот переход статуса недоступен. Обновите страницу и проверьте заявку.', 'error')
                return redirect(detail_url)
            if target_status == 'Rejected' and not note:
                flash('При отклонении укажите причину для абитуриента.', 'error')
                return redirect(detail_url)
            cur.execute('''UPDATE applications SET status = %s,
                updated_at = CURRENT_TIMESTAMP AT TIME ZONE 'UTC' WHERE id = %s''',
                (target_status, application_id))
            cur.execute('''INSERT INTO application_status_events
                (application_id, status, actor_id, note) VALUES (%s, %s, %s, %s)''',
                (application_id, target_status, session['user_id'], note or None))
        flash('Статус заявки обновлён. Абитуриент увидит запись в истории.', 'success')
        return redirect(detail_url)

    @review.get('/officer/programs')
    @officer_required
    def officer_programs():
        search = request.args.get('q', '').strip()
        if len(search) > 100:
            abort(400, description='Поисковый запрос не должен быть длиннее 100 символов.')
        try:
            page = int(request.args.get('page', '1'))
        except (TypeError, ValueError):
            abort(400, description='Неверный номер страницы.')
        if not 1 <= page <= 100000:
            abort(400, description='Неверный номер страницы.')
        per_page = 4
        where, params = '', []
        if search:
            condition, params = _search_condition(('name', 'code'), search)
            where = ' WHERE ' + condition
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT COUNT(*) AS total FROM programs' + where, params)
            total = cur.fetchone()['total']
            pages = max(1, ceil(total / per_page))
            page = min(page, pages)
            cur.execute('SELECT id, code, name, degree, is_active FROM programs' + where +
                ' ORDER BY is_active DESC, name, id LIMIT %s OFFSET %s',
                [*params, per_page, (page - 1) * per_page])
            programs = cur.fetchall()
        return render_template('officer_programs.html', programs=programs,
            page=page, pages=pages, total=total, search=search, active_nav='officer')

    @review.route('/officer/programs/new', methods=['GET', 'POST'])
    @officer_required
    def officer_program_create():
        values = _program_values(request.form) if request.method == 'POST' else {
            'code': '', 'name': '', **{key: [] if key in MULTI_FIELDS else '' for key in PROGRAM_TEXT_FIELDS},
            'ects': '', 'grant_score': '', 'paid_score': ''}
        errors = []
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            choices = program_choices(cur)
        if request.method == 'POST':
            check_csrf()
            with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
                errors = _validate_program(cur, values, choices=choices)
                if not errors:
                    db_values = _program_db_values(values)
                    cur.execute('''INSERT INTO programs
                        (code, name, degree, duration, ects, grant_score, paid_score, language,
                         description, directions, skills, career, disciplines)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id''',
                        db_values)
                    program_id = cur.fetchone()['id']
                    flash('Программа добавлена в каталог.', 'success')
                    return redirect(url_for('review.officer_programs'))
        return render_template('officer_program_form.html', editing=False,
            values=values, choices=choices, errors=errors, active_nav='officer'), (400 if errors else 200)

    @review.route('/officer/programs/<int:program_id>/edit', methods=['GET', 'POST'])
    @officer_required
    def officer_program_edit(program_id):
        errors = []
        with closing(connect()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('''SELECT id, code, name, degree, duration, ects, grant_score, paid_score,
                language, description, directions, skills, career, disciplines, is_active
                FROM programs WHERE id = %s''', (program_id,))
            program = cur.fetchone()
            if program is None:
                abort(404)
            choices = program_choices(cur, program)
            values = _program_values(request.form) if request.method == 'POST' else {
                key: ('' if program[key] is None else str(program[key]))
                for key in ('code', 'name', *PROGRAM_TEXT_FIELDS, 'ects', 'grant_score', 'paid_score')}
            if request.method == 'GET':
                values.update({key: selected_terms(program[key], choices[key]) for key in MULTI_FIELDS})
            if request.method == 'POST':
                check_csrf()
                errors = _validate_program(cur, values, program_id, choices=choices)
                if not errors:
                    cur.execute('''UPDATE programs SET code = %s, name = %s, degree = %s, duration = %s,
                        ects = %s, grant_score = %s, paid_score = %s, language = %s, description = %s,
                        directions = %s, skills = %s, career = %s, disciplines = %s WHERE id = %s''',
                        [*_program_db_values(values), program_id])
                    flash('Данные программы сохранены.', 'success')
                    return redirect(url_for('review.officer_programs'))
        return render_template('officer_program_form.html', editing=True,
            values=values, choices=choices, program=program, errors=errors, active_nav='officer'), (400 if errors else 200)

    @review.post('/officer/programs/<int:program_id>/archive')
    @officer_required
    def officer_program_archive(program_id):
        check_csrf()
        with closing(connect()) as conn, conn, conn.cursor() as cur:
            cur.execute('UPDATE programs SET is_active = FALSE WHERE id = %s RETURNING id', (program_id,))
            if cur.fetchone() is None:
                abort(404)
        flash('Программа скрыта из каталога. История заявок сохранена.', 'success')
        return redirect(url_for('review.officer_programs'))

    @review.post('/officer/programs/<int:program_id>/restore')
    @officer_required
    def officer_program_restore(program_id):
        check_csrf()
        with closing(connect()) as conn, conn, conn.cursor() as cur:
            cur.execute('UPDATE programs SET is_active = TRUE WHERE id = %s RETURNING id', (program_id,))
            if cur.fetchone() is None:
                abort(404)
        flash('Программа снова опубликована в каталоге.', 'success')
        return redirect(url_for('review.officer_programs'))

    @review.get('/officer/applications/<int:application_id>/documents/<int:document_id>')
    @officer_required
    def officer_document(application_id, document_id):
        with closing(connect()) as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            application = fetch_application(cur, application_id)
            if application is None or application['status'] == 'Draft':
                abort(404)
            document = next((d for d in attached_documents(cur, application)
                             if d['id'] == document_id), None)
        if document is None or not file_available(document, app.config['UPLOAD_FOLDER']):
            abort(404)
        response = send_from_directory(app.config['UPLOAD_FOLDER'], document['stored_filename'],
            as_attachment=True, download_name=document['original_filename'], mimetype=document['content_type'])
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @review.after_request
    def private_pages(response):
        response.headers['Cache-Control'] = 'private, no-store'
        return response

    app.register_blueprint(review)
