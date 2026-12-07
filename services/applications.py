"""Application rules shared by applicant and officer routes (PostgreSQL)."""
from pathlib import Path

DOCUMENT_TYPES = {
    'identity': 'Удостоверение личности / паспорт',
    'certificate': 'Аттестат',
    'ent': 'Сертификат ЕНТ',
    'photo': 'Фото 3×4',
    'medical': 'Медицинская справка (086-У)',
}
REQUIRED_APPLICATION_DOC_TYPES = ['identity', 'certificate', 'ent']
STATUS_LABELS = {
    'Draft': 'Черновик', 'Submitted': 'Отправлена',
    'Under Review': 'На рассмотрении', 'Accepted': 'Принята', 'Rejected': 'Отклонена',
}
NEXT_STEPS = {
    'Draft': 'Прикрепите документы, проверьте данные и отправьте заявку.',
    'Submitted': 'Заявка доступна сотруднику приёмной комиссии. Ожидайте рассмотрения; повторно отправлять её не нужно.',
    'Under Review': 'Комиссия рассматривает заявку. Следите за обновлениями на этой странице.',
    'Accepted': 'Заявка принята. Уточните дальнейшее оформление в приёмной комиссии.',
    'Rejected': 'Заявка отклонена. Уточните причину и возможные дальнейшие действия в приёмной комиссии.',
}
FINANCING_LABELS = {'grant': 'Грант', 'paid': 'Платное обучение', 'both': 'Оба варианта'}


def lock_applicant(cur, user_id):
    """Serialize submission and all attachment/file mutations for this owner.

    The transaction-scoped lock also covers files reused across applications.
    Every mutating route must acquire this lock before reading application state.
    """
    cur.execute('SELECT pg_advisory_xact_lock(%s, %s)', (846211, user_id))


def fetch_application(cur, application_id, user_id=None):
    where = 'a.id = %s'
    args = [application_id]
    if user_id is not None:
        where += ' AND a.user_id = %s'
        args.append(user_id)
    cur.execute('''SELECT a.*, p.name AS program_name, p.code AS program_code,
                          u.username AS applicant_name
                   FROM applications a JOIN programs p ON p.id = a.program_id
                   JOIN users u ON u.id = a.user_id WHERE ''' + where, args)
    return cur.fetchone()


def attached_documents(cur, application):
    cur.execute('''SELECT d.* FROM documents d
        WHERE d.user_id = %s AND (d.application_id = %s OR EXISTS (
            SELECT 1 FROM application_document_links l
            WHERE l.application_id = %s AND l.document_id = d.id))
        ORDER BY d.uploaded_at DESC, d.id DESC''',
        (application['user_id'], application['id'], application['id']))
    return cur.fetchall()


def file_available(document, folder):
    root = Path(folder).resolve()
    path = root / document['stored_filename']
    try:
        return (path.resolve().parent == root and not path.is_symlink()
                and path.is_file() and path.stat().st_size == document['file_size'])
    except OSError:
        return False


def submission_checklist(documents, folder):
    return [dict(type=kind, name=DOCUMENT_TYPES[kind], uploaded=any(
        d['doc_type'] == kind and d['status'] != 'rejected' and file_available(d, folder)
        for d in documents)) for kind in REQUIRED_APPLICATION_DOC_TYPES]


def submission_errors(application, checklist):
    errors = []
    score = application['ent_score']
    if score is None or not 0 <= score <= 140:
        errors.append('Укажите балл ЕНТ от 0 до 140.')
    if not application['profile_subjects']:
        errors.append('Укажите профильные предметы ЕНТ.')
    if application['financing_plan'] not in FINANCING_LABELS:
        errors.append('Выберите вариант финансирования.')
    errors.extend('Прикрепите доступный файл: ' + item['name'] + '.'
                  for item in checklist if not item['uploaded'])
    return errors


def document_is_locked(cur, document_id):
    cur.execute('''SELECT EXISTS (
        SELECT 1 FROM applications a
        WHERE a.status <> 'Draft' AND (
            EXISTS (SELECT 1 FROM application_document_links l
                    WHERE l.application_id = a.id AND l.document_id = %s)
            OR EXISTS (SELECT 1 FROM documents d
                       WHERE d.id = %s AND d.application_id = a.id))) AS locked''',
        (document_id, document_id))
    row = cur.fetchone()
    return row['locked'] if isinstance(row, dict) else row[0]
