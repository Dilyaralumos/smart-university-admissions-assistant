"""Public chat API. The OpenAI key never leaves the server."""
import hmac
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request, session
from flask_limiter import Limiter
from flask_limiter.errors import RateLimitExceeded
from flask_limiter.util import get_remote_address
from openai import APIError, APITimeoutError, AuthenticationError, RateLimitError
from werkzeug.exceptions import RequestEntityTooLarge

from services.chat_service import ChatService, ChatUnavailable
from services.chat_state import ChatState, ConversationBusy

chat = Blueprint("chat", __name__, url_prefix="/api/chat")
limiter = Limiter(key_func=get_remote_address, default_limits=[])


def state():
    return ChatState(current_app.config["CHAT_STATE_PATH"])


def error(message, status):
    return jsonify(error=message), status


def valid_request():
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return False
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return False
    expected = session.get("chat_csrf", "")
    supplied = request.headers.get("X-CSRF-Token", "")
    return bool(expected) and supplied.isascii() and hmac.compare_digest(expected, supplied)


@chat.get("/session")
@limiter.limit("60 per minute")
def chat_session():
    session.setdefault("chat_id", secrets.token_urlsafe(24))
    session.setdefault("chat_csrf", secrets.token_urlsafe(32))
    response = jsonify(csrf_token=session["chat_csrf"], messages=state().read(session["chat_id"]))
    response.headers["Cache-Control"] = "no-store"
    return response


@chat.post("")
@limiter.limit("6 per minute; 60 per hour")
def send_message():
    if not valid_request():
        return error("Сессия истекла. Обновите страницу и попробуйте снова.", 403)
    if not request.is_json:
        return error("Ожидается сообщение в формате JSON.", 415)
    body = request.get_json(silent=True)
    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 2000:
        return error("Введите вопрос длиной от 1 до 2000 символов.", 400)
    message = message.strip()
    storage, conversation_id = state(), session["chat_id"]
    try:
        history = storage.acquire(conversation_id)
    except ConversationBusy:
        return error("Предыдущий ответ ещё готовится. Подождите немного.", 409)
    messages_to_save = None
    try:
        factory = current_app.config.get("CHAT_SERVICE_FACTORY", ChatService)
        result = factory(current_app.config).answer(message, history)
        messages_to_save = [*history, {"role": "user", "content": message},
                           {"role": "assistant", "content": result["answer"],
                            "sources": result["sources"], "updated_at": result["updated_at"]}]
        return jsonify(result)
    except ChatUnavailable as exc:
        return error(str(exc), 503)
    except AuthenticationError as exc:
        # Log only a known error code: provider messages may contain credentials.
        reason = "expired_secret_key" if exc.code == "expired_secret_key" else "invalid_credentials"
        current_app.logger.error(
            "Chat provider authentication failed (401; %s). "
            "Replace OPENAI_API_KEY in .env and restart Flask.", reason,
        )
        return error("Помощник недоступен: требуется восстановить подключение к сервису ответов. "
                     "Сообщите администратору сайта.", 503)
    except APITimeoutError:
        return error("Ответ занял слишком много времени. Попробуйте ещё раз.", 504)
    except RateLimitError:
        return error("Помощник временно достиг лимита запросов. Попробуйте позже.", 503)
    except APIError as exc:
        current_app.logger.warning("Chat provider error: %s", type(exc).__name__)
        return error("Сервис ответов временно недоступен. Попробуйте позже.", 503)
    except Exception as exc:
        current_app.logger.error("Chat error: %s", type(exc).__name__)
        return error("Не удалось подготовить ответ. Попробуйте позже.", 500)
    finally:
        storage.release(conversation_id, messages_to_save)


@chat.post("/reset")
@limiter.limit("20 per minute")
def reset_chat():
    if not valid_request():
        return error("Сессия истекла. Обновите страницу.", 403)
    session["chat_id"] = secrets.token_urlsafe(24)
    return jsonify(ok=True)


@chat.errorhandler(RateLimitExceeded)
def too_many_requests(_exc):
    return error("Слишком много запросов. Подождите минуту и попробуйте снова.", 429)


@chat.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    return error("Сообщение слишком большое.", 413)
