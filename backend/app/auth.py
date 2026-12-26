from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Clock, Database
from app.errors import DomainError, unauthorized
from app.models import AuthSession, Cart, RateBucket, User
from app.schemas import (
    UNSPECIFIED_EVAL_BUDGET_MINOR,
    Credentials,
    EvalProfileInput,
    EvalToken,
    Profile,
    ProfileInput,
    ProfileUpdate,
    SessionTokens,
    Signup,
    minor,
)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Identity:
    user_id: str
    session_id: str


class Auth:
    def __init__(self, db: Database, settings: Settings, clock: Clock):
        self.db = db
        self.settings = settings
        self.clock = clock
        self.passwords = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
        self._dummy_hash: str | None = None

    @property
    def dummy_hash(self) -> str:
        if self._dummy_hash is None:
            self._dummy_hash = self.passwords.hash(token_urlsafe(32))
        return self._dummy_hash

    def _rate_in_session(
        self, session: Session, operation: str, key: str, limit: int
    ) -> None:
        minute = int(self.clock().timestamp()) // 60
        stmt = insert(RateBucket).values(
            key=digest(f"{operation}:{key}"), minute=minute, count=1
        )
        count = session.execute(
            stmt.on_conflict_do_update(
                index_elements=[RateBucket.key, RateBucket.minute],
                set_={"count": RateBucket.count + 1},
                where=RateBucket.count < limit,
            ).returning(RateBucket.count)
        ).scalar_one_or_none()
        if count is None:
            raise DomainError(
                "RATE_LIMITED",
                "Request limit reached. Try again shortly.",
                429,
                retryable=True,
            )

    def rate(self, operation: str, key: str, limit: int) -> None:
        with self.db.transaction() as session:
            self._rate_in_session(session, operation, key, limit)

    def issue(self, user: User, auth: AuthSession) -> tuple[str, str | None]:
        now = self.clock()
        access = token_urlsafe(32)
        refresh = None if user.evaluation else token_urlsafe(32)
        auth.access_digest = digest(access)
        auth.access_expires = now + timedelta(
            seconds=self.settings.eval_token_seconds
            if user.evaluation
            else self.settings.access_token_seconds
        )
        auth.refresh_digest = digest(refresh) if refresh else None
        if refresh and auth.refresh_expires is None:
            auth.refresh_expires = now + timedelta(
                seconds=self.settings.refresh_token_seconds
            )
        return access, refresh

    @staticmethod
    def set_profile(user: User, data: ProfileInput | EvalProfileInput) -> None:
        user.city = data.city
        user.diet = data.diet
        user.allergens = data.allergens
        user.budget_minor = (
            UNSPECIFIED_EVAL_BUDGET_MINOR if data.budget is None else minor(data.budget)
        )
        if isinstance(data, ProfileUpdate):
            user.address = data.address
            user.latitude = data.latitude
            user.longitude = data.longitude

    @staticmethod
    def profile(user: User) -> Profile:
        payload = {
            k: getattr(user, k)
            for k in (
                "id",
                "city",
                "diet",
                "allergens",
                "version",
                "evaluation",
                "address",
                "latitude",
                "longitude",
            )
        }
        from decimal import Decimal

        budget_value = (
            None
            if user.evaluation and user.budget_minor == UNSPECIFIED_EVAL_BUDGET_MINOR
            else Decimal(user.budget_minor) / 100
        )
        return Profile.model_validate({**payload, "budget": budget_value})

    def make_user(
        self,
        session: Session,
        data: ProfileInput | EvalProfileInput,
        *,
        evaluation: bool,
        email: str | None = None,
        password_hash: str | None = None,
    ) -> User:
        user = User(
            email=email,
            password_hash=password_hash,
            evaluation=evaluation,
            created_at=self.clock(),
        )
        self.set_profile(user, data)
        session.add(user)
        session.flush()
        session.add(Cart(user_id=user.id))
        return user

    def _new_session(self, session: Session, user: User) -> tuple[str, str | None]:
        auth = AuthSession(user_id=user.id)
        access, refresh = self.issue(user, auth)
        session.add(auth)
        return access, refresh

    def _session_tokens(self, access: str, refresh: str | None) -> SessionTokens:
        assert refresh is not None
        return SessionTokens(
            access_token=access,
            refresh_token=refresh,
            expires_in=self.settings.access_token_seconds,
        )

    def signup(self, data: Signup, ip: str) -> SessionTokens:
        self.rate("signup", ip, 5)
        hashed = self.passwords.hash(data.password.get_secret_value())
        try:
            with self.db.transaction() as session:
                user = self.make_user(
                    session,
                    data.profile,
                    email=data.email.casefold(),
                    password_hash=hashed,
                    evaluation=False,
                )
                return self._session_tokens(*self._new_session(session, user))
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", None) != "23505":
                raise
            raise DomainError(
                "ACCOUNT_CONFLICT", "Unable to create the account.", 409
            ) from None

    def login(self, data: Credentials, ip: str) -> SessionTokens:
        email = data.email.casefold()
        self.rate("login-ip", ip, 20)
        self.rate("login-account", email, 8)
        with self.db.transaction() as session:
            user = session.scalar(
                select(User).where(User.email == email, User.evaluation.is_(False))
            )
            hashed = (user.password_hash if user else None) or self.dummy_hash
            try:
                self.passwords.verify(hashed, data.password.get_secret_value())
            except VerificationError:
                raise unauthorized() from None
            if user is None:
                raise unauthorized()
            if self.passwords.check_needs_rehash(hashed):
                user.password_hash = self.passwords.hash(
                    data.password.get_secret_value()
                )
            return self._session_tokens(*self._new_session(session, user))

    def verify_login_user_id(self, email_raw: str, password_raw: str, ip: str) -> str:
        """Verify email/password for OAuth authorization without issuing tokens yet."""
        email = email_raw.strip().casefold()
        self.rate("login-ip", ip, 20)
        self.rate("login-account", email, 8)
        with self.db.transaction() as session:
            user = session.scalar(
                select(User).where(User.email == email, User.evaluation.is_(False))
            )
            hashed = (user.password_hash if user else None) or self.dummy_hash
            try:
                self.passwords.verify(hashed, password_raw)
            except VerificationError:
                raise unauthorized() from None
            if user is None:
                raise unauthorized()
            if self.passwords.check_needs_rehash(hashed):
                user.password_hash = self.passwords.hash(password_raw)
            return user.id

    def create_demo_user_id(self, data: EvalProfileInput, ip: str) -> str:
        """Create an isolated evaluation user for OAuth demo guest login."""
        if not self.settings.eval_enabled:
            raise DomainError(
                "NOT_FOUND", "Evaluation token issuance is disabled.", 404
            )
        self.rate("eval-ip", ip, self.settings.eval_per_minute)
        self.rate("eval-global", "global", self.settings.eval_global_per_minute)
        with self.db.transaction() as session:
            user = self.make_user(session, data, evaluation=True)
            return user.id

    def issue_oauth_tokens(
        self,
        user_id: str,
        *,
        code_digest: str | None = None,
        code_exp: int | None = None,
    ) -> tuple[str, str | None, int]:
        """Issue an AuthSession access/refresh pair after PKCE verification.

        When ``code_digest`` is provided, atomically records single-use consumption
        in the same PostgreSQL transaction using the code's immutable expiry minute
        so OAuth authorization codes cannot be replayed across minute boundaries
        and cannot be pruned early by ``maintenance.py`` (RFC 6749 section 4.1.2).
        """
        with self.db.transaction() as session:
            if code_digest:
                sentinel_key = f"oauthc:{code_digest[:56]}"
                exp_minute = (
                    int(code_exp) // 60
                    if code_exp is not None
                    else int(self.clock().timestamp()) // 60
                )
                inserted = session.execute(
                    insert(RateBucket)
                    .values(key=sentinel_key, minute=exp_minute, count=1)
                    .on_conflict_do_nothing(index_elements=["key", "minute"])
                    .returning(RateBucket.key)
                ).scalar_one_or_none()
                if inserted is None:
                    raise DomainError(
                        "INVALID_GRANT",
                        "Authorization code has already been used.",
                        400,
                    )
            user = session.get(User, user_id)
            if user is None:
                raise unauthorized()
            access, refresh = self._new_session(session, user)
            expires_in = (
                self.settings.eval_token_seconds
                if user.evaluation
                else self.settings.access_token_seconds
            )
            return access, refresh, expires_in

    def evaluation(self, data: EvalProfileInput, ip: str) -> EvalToken:
        if not self.settings.eval_enabled:
            raise DomainError(
                "NOT_FOUND", "Evaluation token issuance is disabled.", 404
            )
        self.rate("eval-ip", ip, self.settings.eval_per_minute)
        self.rate("eval-global", "global", self.settings.eval_global_per_minute)
        with self.db.transaction() as session:
            user = self.make_user(session, data, evaluation=True)
            return EvalToken(token=self._new_session(session, user)[0])

    def resolve(
        self,
        bearer: str | None,
        *,
        rate_operation: str | None = None,
        rate_limit: int | None = None,
    ) -> Identity:
        if not bearer or len(bearer) != 43 or not bearer.isascii():
            raise unauthorized()
        with self.db.transaction() as session:
            auth = session.scalar(
                select(AuthSession).where(
                    AuthSession.access_digest == digest(bearer),
                    AuthSession.revoked_at.is_(None),
                    AuthSession.access_expires > self.clock(),
                )
            )
            if auth is None:
                raise unauthorized()
            identity = Identity(auth.user_id, auth.id)
            if rate_operation is not None and rate_limit is not None:
                self._rate_in_session(
                    session, rate_operation, identity.user_id, rate_limit
                )
            return identity

    def refresh(self, token: str, ip: str) -> SessionTokens:
        self.rate("refresh", ip, 20)
        with self.db.transaction() as session:
            auth = session.scalar(
                select(AuthSession)
                .where(
                    AuthSession.refresh_digest == digest(token),
                    AuthSession.revoked_at.is_(None),
                    AuthSession.refresh_expires > self.clock(),
                )
                .with_for_update()
            )
            if auth is None:
                raise unauthorized()
            user = session.get(User, auth.user_id)
            if user is None or user.evaluation:
                raise unauthorized()
            return self._session_tokens(*self.issue(user, auth))

    def logout(self, identity: Identity) -> None:
        with self.db.transaction() as session:
            auth = session.get(AuthSession, identity.session_id, with_for_update=True)
            if auth and auth.user_id == identity.user_id:
                auth.revoked_at = self.clock()

    def get_profile(self, identity: Identity) -> Profile:
        with self.db.transaction() as session:
            return self.profile(owner(session, identity))

    def update_profile(self, identity: Identity, data: ProfileUpdate) -> Profile:
        with self.db.transaction() as session:
            user = owner(session, identity, lock=True)
            if user.evaluation:
                raise DomainError(
                    "EVAL_PROFILE_FIXED", "Evaluation profiles are immutable.", 403
                )
            self.set_profile(user, data)
            user.version += 1
            return self.profile(user)


def owner(session: Session, identity: Identity, *, lock: bool = False) -> User:
    user = session.get(
        User, identity.user_id, with_for_update={"key_share": True} if lock else None
    )
    if user is None:
        raise unauthorized()
    return user
