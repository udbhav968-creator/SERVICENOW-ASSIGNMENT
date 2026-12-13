"""Role-based access for the API, mirroring the ServiceNow roles in servicenow/schema/tables.json.

Tokens come from NEXUS_TOKENS, comma-separated `token=role[:department][:name]`, for example:
    NEXUS_TOKENS="cm-secret=case_manager::Priya,fin-secret=staff:fin:Ravi,admin-secret=admin"
Secure by default: with NEXUS_TOKENS unset, every staff endpoint answers 401, unless NEXUS_OPEN_DEMO=1
is set explicitly, in which case every caller is an admin (for local demos only). /health says which mode.

Roles
  admin         everything, including simulate/reset and the ServiceNow sync
  case_manager  all cases, actions, verdicts on flags, the queue, the evaluation
  staff         cases that have passed through their own department; can share context and send check-ins
Students never hold a staff token: they use the per-case tracking link (see /api/track).
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

# Declared as a security scheme so the interactive docs (/docs) show an "Authorize" button.
_bearer = HTTPBearer(auto_error=False, description="Staff token from NEXUS_TOKENS")

ROLES = ("admin", "case_manager", "staff")


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    dept: str = ""

    def at_least(self, *roles: str) -> bool:
        return self.role == "admin" or self.role in roles


def _parse(spec: str) -> dict[str, Principal]:
    out: dict[str, Principal] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        token, _, rest = item.partition("=")
        parts = rest.split(":")
        role = parts[0]
        if not token or role not in ROLES:
            raise ValueError(f"bad NEXUS_TOKENS entry: {item!r}")
        dept = parts[1] if len(parts) > 1 else ""
        name = parts[2] if len(parts) > 2 and parts[2] else f"{role}{'/' + dept if dept else ''}"
        out[token] = Principal(name, role, dept)
    return out


def auth_enabled() -> bool:
    return bool(os.environ.get("NEXUS_TOKENS", "").strip())


def open_demo() -> bool:
    return not auth_enabled() and os.environ.get("NEXUS_OPEN_DEMO") == "1"


def mode() -> str:
    return "tokens" if auth_enabled() else "open-demo" if open_demo() else "locked"


def current_principal(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if open_demo():
        return Principal("demo", "admin")
    if not auth_enabled():
        raise HTTPException(401, "No staff tokens configured. Set NEXUS_TOKENS, or NEXUS_OPEN_DEMO=1 for a local demo.")
    table = _parse(os.environ["NEXUS_TOKENS"])
    token = (creds.credentials if creds else "").strip()
    for known, p in table.items():
        if token and secrets.compare_digest(known, token):
            return p
    raise HTTPException(401, "missing or unknown bearer token", headers={"WWW-Authenticate": "Bearer"})


def require(p: Principal, *roles: str) -> None:
    if not p.at_least(*roles):
        raise HTTPException(403, f"role '{p.role}' cannot do this")
