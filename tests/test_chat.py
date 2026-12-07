import json
from types import SimpleNamespace as NS

import pytest
import httpx
from flask import Flask
from openai import AuthenticationError

from chat_routes import chat, limiter
from services.chat_service import ChatService, NO_ANSWER
from services.chat_state import ChatState, ConversationBusy


class FakeService:
    calls = []

    def __init__(self, config):
        pass

    def answer(self, message, history):
        self.calls.append((message, list(history)))
        return {"answer": "Подготовьте аттестат.", "sources": [{"title": "SDU", "url": "https://sdu.edu.kz/ru/admission/"}], "updated_at": "2026-10-18T10:00:00Z"}


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-only", CHAT_STATE_PATH=tmp_path / "chat.db", CHAT_SERVICE_FACTORY=FakeService,
                      RATELIMIT_STORAGE_URI="memory://", MAX_CONTENT_LENGTH=16384)
    limiter.init_app(app)
    limiter.reset()
    app.register_blueprint(chat)
    FakeService.calls = []
    return app


def headers(client):
    return {"X-CSRF-Token": client.get("/api/chat/session").json["csrf_token"]}


def test_chat_validation_and_csrf(app):
    client = app.test_client()
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 403
    auth = headers(client)
    assert client.post("/api/chat", json={"message": " "}, headers=auth).status_code == 400
    assert client.post("/api/chat", json={"message": ["wrong"]}, headers=auth).status_code == 400
    assert client.post("/api/chat", json={"message": "x" * 2001}, headers=auth).status_code == 400
    assert client.post("/api/chat", data="text", headers=auth).status_code == 415
    assert not FakeService.calls


def test_conversations_are_isolated_and_reset(app):
    a, b = app.test_client(), app.test_client()
    ha, hb = headers(a), headers(b)
    assert a.post("/api/chat", json={"message": "Документы?"}, headers=ha).status_code == 200
    assert a.get("/api/chat/session").json["messages"][1]["sources"]
    assert b.get("/api/chat/session").json["messages"] == []
    a.post("/api/chat", json={"message": "А после колледжа?"}, headers=ha)
    assert FakeService.calls[-1][1][0]["content"] == "Документы?"
    assert b.post("/api/chat", json={"message": "test"}, headers=ha).status_code == 403
    assert a.post("/api/chat/reset", headers=ha).status_code == 200
    assert a.get("/api/chat/session").json["messages"] == []


def test_cross_site_request_is_blocked(app):
    c = app.test_client()
    auth = {**headers(c), "Origin": "https://evil.test"}
    assert c.post("/api/chat", json={"message": "Hi"}, headers=auth).status_code == 403


def test_non_ascii_csrf_is_rejected_without_provider_call(app):
    client = app.test_client()
    headers(client)
    response = client.post('/api/chat', json={'message': 'Документы?'},
                           headers={'X-CSRF-Token': 'caf\u00e9'})
    assert response.status_code == 403 and response.is_json
    assert not FakeService.calls


def test_rate_limit_returns_json(app):
    c = app.test_client()
    auth = headers(c)
    for _ in range(6):
        assert c.post("/api/chat", json={"message": "Документы?"}, headers=auth).status_code == 200
    response = c.post("/api/chat", json={"message": "Документы?"}, headers=auth)
    assert response.status_code == 429 and response.is_json


def test_failed_provider_releases_conversation_without_saving_error(app):
    class Broken(FakeService):
        def answer(self, message, history):
            raise RuntimeError("provider internal detail must not escape")
    app.config["CHAT_SERVICE_FACTORY"] = Broken
    c = app.test_client()
    auth = headers(c)
    result = c.post("/api/chat", json={"message": "Документы?"}, headers=auth)
    assert result.status_code == 500
    assert "internal" not in result.get_data(as_text=True)
    app.config["CHAT_SERVICE_FACTORY"] = FakeService
    assert c.post("/api/chat", json={"message": "Документы?"}, headers=auth).status_code == 200
    assert FakeService.calls[-1][1] == []


@pytest.mark.parametrize("code", ["expired_secret_key", "invalid_api_key"])
def test_authentication_failure_preserves_history_and_does_not_expose_credentials(app, caplog, code):
    secret = "test-secret-do-not-log"

    class Unauthorized(FakeService):
        def answer(self, message, history):
            raise AuthenticationError(
                f"Rejected key: {secret}",
                response=httpx.Response(401, request=httpx.Request("POST", "https://api.openai.com/v1/responses")),
                body={"code": code, "message": f"Rejected key: {secret}"},
            )

    client = app.test_client()
    auth = headers(client)
    assert client.post("/api/chat", json={"message": "Документы?"}, headers=auth).status_code == 200
    previous = client.get("/api/chat/session").json["messages"]
    app.config["CHAT_SERVICE_FACTORY"] = Unauthorized

    response = client.post("/api/chat", json={"message": "А грант?"}, headers=auth)
    assert response.status_code == 503
    assert "Сообщите администратору" in response.json["error"]
    assert "Попробуйте позже" not in response.json["error"]
    assert secret not in response.get_data(as_text=True) + caplog.text
    assert "OPENAI_API_KEY" not in response.get_data(as_text=True)
    assert "authentication failed (401;" in caplog.text
    assert "Replace OPENAI_API_KEY" in caplog.text
    if code == "expired_secret_key":
        assert code in caplog.text
    assert client.get("/api/chat/session").json["messages"] == previous

    # A restored provider can immediately continue the same conversation.
    app.config["CHAT_SERVICE_FACTORY"] = FakeService
    assert client.post("/api/chat", json={"message": "А грант?"}, headers=auth).status_code == 200
    assert FakeService.calls[-1][1] == previous


def test_concurrent_conversation_and_history_bound(tmp_path):
    store = ChatState(tmp_path / "state.db")
    assert store.acquire("a") == []
    with pytest.raises(ConversationBusy):
        store.acquire("a")
    store.release("a", [{"role": "user", "content": str(i)} for i in range(20)])
    assert len(store.read("a")) == 12
    assert store.acquire("a")[0]["content"] == "8"


def test_retention_extends_after_answer_and_expired_rows_are_cleaned_on_request(tmp_path, monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr("services.chat_state.time.time", lambda: now)
    store = ChatState(tmp_path / "retention.db")
    pair = [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Answer"}]
    store.acquire("browser")
    store.release("browser", pair)
    now += 23 * 3600
    history = store.acquire("browser")
    store.release("browser", history + pair)
    now += 2 * 3600
    assert len(store.read("browser")) == 4  # 25 hours since creation, 2 since last answer.
    now += 22 * 3600 + 1
    assert store.read("browser") == []
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM chats WHERE id='browser'").fetchone()[0] == 1
    store.acquire("another-browser")
    store.release("another-browser")
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM chats WHERE id='browser'").fetchone()[0] == 0


@pytest.mark.parametrize("file_id,expected", [("file-known", "Ответ из файла"), ("file-unknown", NO_ANSWER)])
def test_only_registered_citations_allow_factual_answers(tmp_path, file_id, expected):
    active = {"vector_store_id": "vs-test", "updated_at": "2026-10-18", "documents": [
        {"id": "d1", "file_id": "file-known", "title": "SDU", "url": "https://sdu.edu.kz/ru/admission/", "academic_years": []}]}
    (tmp_path / "active.json").write_text(json.dumps(active))
    response = NS(status="completed", output_text="Ответ из файла", output=[NS(type="message", content=[NS(annotations=[NS(type="file_citation", file_id=file_id)])])])
    recorded = {}
    def create(**kwargs):
        recorded.update(kwargs)
        return response
    service = ChatService({"KNOWLEDGE_DIR": tmp_path, "OPENAI_API_KEY": "test-only", "OPENAI_MODEL": "test-model"}, client=NS(responses=NS(create=create)))
    result = service.answer("Документы?", [{"role": "assistant", "content": "history", "sources": []}])
    assert result["answer"] == expected
    assert recorded["store"] is False
    assert recorded["tool_choice"] == {"type": "file_search"}
    assert "sources" not in recorded["input"][0]


def test_future_year_without_source_cannot_return_old_scores(tmp_path):
    active = {"vector_store_id": "vs-test", "updated_at": "2026-10-19", "documents": [
        {"id": "d1", "file_id": "file-known", "title": "SDU", "url": "https://sdu.edu.kz/ru/admission/",
         "academic_years": ["2024-2025"]}]}
    (tmp_path / "active.json").write_text(json.dumps(active))
    def unexpected_call(**kwargs):
        raise AssertionError("Old scores must not be generated for an unsupported future year")
    service = ChatService({"KNOWLEDGE_DIR": tmp_path, "OPENAI_API_KEY": "test-only", "OPENAI_MODEL": "test-model"},
                          client=NS(responses=NS(create=unexpected_call)))
    result = service.answer("Какой проходной балл на грант в 2099 году?", [])
    assert "2099" in result["answer"]
    assert "нет подтверждённых сведений" in result["answer"]
    assert "120" not in result["answer"]
