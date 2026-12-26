"""Подписанные токены (HMAC). Одинаковый модуль у всех сервисов: каждый проверяет токен сам."""
import base64, hashlib, hmac, json, os, time
from fastapi import Depends, Header, HTTPException

SECRET = os.getenv("AUTH_SECRET", "dev-secret-change-me").encode()


def make_token(uid: str, role: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"uid": uid, "role": role, "exp": int(time.time()) + 43200}).encode()).decode()
    return body + "." + hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()


def current_user(authorization: str = Header("")) -> dict:
    try:
        body, sign = authorization.removeprefix("Bearer ").split(".")
        if not hmac.compare_digest(sign, hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()):
            raise ValueError
        data = json.loads(base64.urlsafe_b64decode(body))
        if data["exp"] < time.time():
            raise ValueError
        return data
    except Exception:
        raise HTTPException(401, "Войдите в систему")


def admin_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Доступно только администратору")
    return user
