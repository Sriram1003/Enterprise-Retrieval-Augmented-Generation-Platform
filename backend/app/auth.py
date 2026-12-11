"""Cognito access-token verification. No development bypass or token-selected URLs."""
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
import re
import time

import httpx
import jwt
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.identity import Membership, User

bearer = HTTPBearer(auto_error=False)


class TokenVerifier:
    def __init__(self, issuer: str, client_id: str, scopes: set[str]):
        self.issuer, self.client_id, self.scopes = issuer, client_id, scopes
        self.keys = {}
        self.expires = 0.0
        self.last_refresh = float("-inf")
        self.lock = Lock()

    def fetch_keys(self):
        # Issuer is operator configuration; headers such as jku/x5u are never used.
        with httpx.Client(timeout=5, follow_redirects=False) as client:
            with client.stream("GET", self.issuer + "/.well-known/jwks.json") as response:
                response.raise_for_status()
                body = bytearray()
                for part in response.iter_bytes():
                    body.extend(part)
                    if len(body) > 128 * 1024:
                        raise ValueError("JWKS too large")
        import json
        return json.loads(body)["keys"]

    def verify(self, token: str) -> dict:
        if not (re.fullmatch(r"https://cognito-idp\.[a-z0-9-]+\.amazonaws\.com/[A-Za-z0-9_-]+", self.issuer)
                and self.client_id and self.scopes):
            raise HTTPException(503, "Authentication is not configured")
        try:
            if len(token) > 16384:
                raise ValueError("Token too large")
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid or len(kid) > 256:
                raise ValueError("Invalid header")
            with self.lock:
                now = time.monotonic()
                if now >= self.expires or kid not in self.keys:
                    if now - self.last_refresh >= 10:
                        self.last_refresh = now
                        raw_keys = self.fetch_keys()
                        if not isinstance(raw_keys, list) or len(raw_keys) > 32:
                            raise ValueError("Invalid key set")
                        keys = {key["kid"]: jwt.PyJWK.from_dict(key).key for key in raw_keys
                                if key.get("kty") == "RSA" and key.get("use", "sig") == "sig"
                                and key.get("alg", "RS256") == "RS256"}
                        self.keys, self.expires = keys, now + 300
                if now >= self.expires or kid not in self.keys:
                    raise ValueError("Key unavailable")
                key = self.keys[kid]
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer,
                                options={"verify_aud": False, "require": ["exp", "iat", "sub", "iss", "token_use", "client_id", "scope"]})
            if (claims["token_use"] != "access" or claims["client_id"] != self.client_id
                    or not isinstance(claims["sub"], str) or not claims["sub"] or len(claims["sub"]) > 255
                    or not isinstance(claims["scope"], str)):
                raise ValueError("Invalid claims")
            if not self.scopes.issubset(set(claims["scope"].split())):
                raise HTTPException(403, "Insufficient scope")
            return claims
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"}) from None


@lru_cache
def get_verifier():
    settings = get_settings()
    return TokenVerifier(settings.auth_issuer, settings.auth_client_id, set(settings.auth_required_scopes.split()))


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if credentials is None:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    claims = get_verifier().verify(credentials.credentials)
    user = db.query(User).filter_by(issuer=claims["iss"], subject=claims["sub"]).first()
    if user is None:
        user = User(issuer=claims["iss"], subject=claims["sub"])
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter_by(issuer=claims["iss"], subject=claims["sub"]).one()
    from app.protection import user_budget
    user_budget(user.id, request)
    return user


@dataclass(frozen=True)
class WorkspaceAccess:
    user_id: int
    workspace_id: int

    def require(self, db: Session):
        if not db.query(Membership).filter_by(user_id=self.user_id, workspace_id=self.workspace_id).first():
            raise HTTPException(403, "Workspace access denied")


def workspace_access(user: User = Depends(current_user), db: Session = Depends(get_db),
                     x_workspace_id: int | None = Header(default=None)) -> WorkspaceAccess:
    if x_workspace_id is None or x_workspace_id < 1:
        raise HTTPException(403, "Select an authorized workspace")
    access = WorkspaceAccess(user.id, x_workspace_id)
    access.require(db)
    return access
