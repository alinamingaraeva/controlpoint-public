import hashlib
import hmac
import os
import secrets
import time


DEMO_ACCOUNTS = (
    ("director@demo.local", "Мария Соколова", "manager"),
    ("ivanova@demo.local", "Анна Иванова", "employee"),
    ("petrov@demo.local", "Илья Петров", "employee"),
    ("admin@demo.local", "Алексей Орлов", "admin"),
)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1)
    return f"{salt}:{digest.hex()}"


def check_password(password, encoded):
    return hmac.compare_digest(hash_password(password, encoded.split(":")[0]), encoded)


class Sessions:
    def __init__(self):
        configured = os.getenv("CONTROLPOINT_SECRET")
        self.secret = configured.encode() if configured else secrets.token_bytes(32)
        if len(self.secret) < 32:
            raise ValueError("CONTROLPOINT_SECRET должен содержать минимум 32 байта")

    def sign(self, value):
        return hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()

    def issue(self, user_id, password_hash):
        value = f"{user_id}.{int(time.time()) + 8 * 3600}.{self.sign(password_hash)}"
        return f"{value}.{self.sign(value)}"

    def read(self, token):
        if not token:
            return None
        try:
            value, signature = token.rsplit(".", 1)
            if not hmac.compare_digest(self.sign(value), signature):
                return None
            user_id, expiration, version = value.split(".")
            return (int(user_id), version) if int(expiration) > time.time() else None
        except ValueError:
            return None
