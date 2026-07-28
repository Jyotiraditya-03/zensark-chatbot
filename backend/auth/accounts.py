# ============================================================
# auth/accounts.py - Internal (chatbot-only) login credentials
#
# Deliberately NOT the employee's real Zoho password - Zoho's OAuth API
# has no password-grant endpoint to validate that against, and prompting
# for a corporate SSO password on a third-party page is a phishing
# pattern. This is a separate credential the app owns, set once via
# "claim your account" and tied to a Zoho-directory email (auth/directory.py)
# so it can only be created for a real employee, not an arbitrary address.
#
# In-memory for this phase, matching every other store in this app
# (sessions, Token Vault) - see their docstrings for the accepted-tradeoff
# rationale. A restart means employees claim again, not a data loss.
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

import bcrypt

sys.path.append(str(Path(__file__).parent.parent))
from config import INTERNAL_LOGIN_BCRYPT_ROUNDS

MIN_PASSWORD_LENGTH = 10


class AccountError(Exception):
    pass


@dataclass
class InternalAccount:
    email: str
    password_hash: bytes
    claimed_at: float


class InternalAccountStore:
    def __init__(self) -> None:
        self._by_email: Dict[str, InternalAccount] = {}
        self._lock = Lock()

    def is_claimed(self, email: str) -> bool:
        with self._lock:
            return email.strip().lower() in self._by_email

    def claim(self, email: str, password: str) -> None:
        """First-time setup: create this employee's chatbot-only password.

        Caller MUST already have verified `email` exists in the synced
        Zoho employee directory before calling this - this store has no
        concept of who's a real employee, only who's already claimed.
        """
        email = email.strip().lower()
        if len(password) < MIN_PASSWORD_LENGTH:
            raise AccountError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")

        with self._lock:
            if email in self._by_email:
                raise AccountError("This account has already been claimed.")
            self._by_email[email] = InternalAccount(
                email=email,
                password_hash=bcrypt.hashpw(
                    password.encode(), bcrypt.gensalt(rounds=INTERNAL_LOGIN_BCRYPT_ROUNDS)
                ),
                claimed_at=time.time(),
            )

    def verify(self, email: str, password: str) -> bool:
        with self._lock:
            account = self._by_email.get(email.strip().lower())
        if account is None:
            return False
        return bcrypt.checkpw(password.encode(), account.password_hash)


# Singleton, mirroring token_vault / admin_connection / employee_directory.
internal_accounts = InternalAccountStore()
