"""Sign up, sign in, sign out and reset a password.

Passwords are stored only as Argon2id hashes, so nobody can read them from the database.
Being signed in means holding a random token in a cookie that page scripts cannot read. The
database keeps only a hash of that token and deletes it on sign-out.
"""
import hashlib
import re
import secrets
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from .config import SESSION_DAYS
from .database import connect

hasher = PasswordHasher()                             # argon2-cffi uses Argon2id by default
GUEST_EMAIL = "guest@this-computer"
RESET_MINUTES = 15
_attempts = defaultdict(deque)


class AccountProblem(Exception):
    """Raised with a message that can be shown to the user as it is."""


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def slow_down(key, most=8, seconds=300):
    """Stop password guessing: at most eight tries in five minutes for one email address."""
    now, tries = time.time(), _attempts[key]
    while tries and tries[0] < now - seconds:
        tries.popleft()
    if len(tries) >= most:
        raise AccountProblem("Too many tries. Wait five minutes, then try again.")
    tries.append(now)


def _check_password(password):
    if len(password) < 8:
        raise AccountProblem("Use a password with at least 8 characters.")


def sign_up(name, email, password):
    name, email = name.strip(), email.strip().lower()
    if not name:
        raise AccountProblem("Enter your name.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise AccountProblem("Enter a complete email address, such as name@example.com.")
    _check_password(password)
    with connect() as db:
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise AccountProblem("There is already an account with this email address. Sign in instead.")
        user_id = db.execute("INSERT INTO users (name, email, password_hash) VALUES (?,?,?)",
                             (name[:80], email, hasher.hash(password))).lastrowid
    return start_session(user_id)


def sign_in(email, password):
    email = email.strip().lower()
    slow_down("sign-in " + email)
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    try:
        # Check something even when the email is unknown, so both cases take the same time.
        hasher.verify(user["password_hash"] if user else _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        user = None
    if not user:
        raise AccountProblem("The email address or password is not right.")
    _attempts.pop("sign-in " + email, None)
    return start_session(user["id"])


_DUMMY_HASH = hasher.hash(secrets.token_hex(8))


def guest():
    """A ready-made account for trying the app on this computer. It has no password, so it cannot sign in any other way."""
    with connect() as db:
        user = db.execute("SELECT id FROM users WHERE email = ?", (GUEST_EMAIL,)).fetchone()
        user_id = user["id"] if user else db.execute("INSERT INTO users (name, email, password_hash) VALUES ('Guest', ?, '-')",
                                                     (GUEST_EMAIL,)).lastrowid
    return start_session(user_id)


def start_session(user_id):
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
        db.execute("INSERT INTO sessions (token_hash, user_id, expires) VALUES (?,?,?)",
                   (_hash(token), user_id, time.time() + SESSION_DAYS * 86400))
    return token


def who_is(token):
    """The signed-in user for this cookie, or None."""
    if not token:
        return None
    with connect() as db:
        row = db.execute("""SELECT users.id, users.name, users.email FROM sessions JOIN users ON users.id = user_id
                            WHERE token_hash = ? AND expires > ?""", (_hash(token), time.time())).fetchone()
    return dict(row) if row else None


def sign_out(token):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token or ""),))


def forgot_password(email):
    """Make a one-time code. This version runs on your own computer, so the code appears in the black
    terminal window. A version on the internet would send it by email instead."""
    email = email.strip().lower()
    slow_down("forgot " + email, most=4)
    with connect() as db:
        user = db.execute("SELECT id FROM users WHERE email = ? AND password_hash != '-'", (email,)).fetchone()
        if user:
            code = f"{secrets.randbelow(10**8):08d}"
            db.execute("INSERT OR REPLACE INTO reset_codes (user_id, code_hash, expires) VALUES (?,?,?)",
                       (user["id"], _hash(code), time.time() + RESET_MINUTES * 60))
            print(f"\n  Password reset code for {email}: {code}  (works for {RESET_MINUTES} minutes)\n", flush=True)


def reset_password(email, code, password):
    email = email.strip().lower()
    slow_down("reset " + email)
    _check_password(password)
    with connect() as db:
        row = db.execute("""SELECT user_id FROM reset_codes JOIN users ON users.id = user_id
                            WHERE email = ? AND code_hash = ? AND expires > ?""", (email, _hash(code.strip()), time.time())).fetchone()
        if not row:
            raise AccountProblem("That code is not right, or it is more than 15 minutes old.")
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hasher.hash(password), row["user_id"]))
        db.execute("DELETE FROM reset_codes WHERE user_id = ?", (row["user_id"],))
        db.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))      # sign out everywhere
    return start_session(row["user_id"])
