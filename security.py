"""Sécurité de l'API Yam Assistant.

Deux façons légitimes d'identifier un client — le client ne choisit JAMAIS
lui-même son user_id (sinon n'importe qui lirait le solde d'autrui) :

1. Canal de confiance (app customer/agent/merchant, bot WhatsApp, ERP...) :
   le backend du canal a déjà authentifié l'utilisateur. Il appelle l'API
   avec le header `X-API-Key` (une clé par canal, SERVICE_API_KEYS dans .env)
   et fournit le user_id vérifié.

2. Chat web public (page / servie par l'API) : le navigateur demande d'abord
   `POST /api/session` -> jeton signé HMAC lié à un user_id anonyme
   `web-xxxxxxxx`. Ce user_id ne peut pas entrer en collision avec un numéro
   de téléphone, donc aucun accès aux données yam.db.

DEMO_MODE=1 (test interne uniquement) autorise en plus un user_id libre sans
clé — pour montrer la personnalisation (client seedé) à l'équipe. À laisser
à 0 dès que l'API est exposée hors du réseau interne.
"""
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from dotenv import load_dotenv
from fastapi import HTTPException

# Ce module est importé avant assistant/engine.py : charger le .env ici
# pour que AGENT_TOKEN, SERVICE_API_KEYS, DEMO_MODE... soient bien lus.
load_dotenv(Path(__file__).parent / ".env")

# --- Secrets & configuration -------------------------------------------------

# Signature des sessions web. Si absent du .env : aléatoire à chaque démarrage
# (les sessions web repartent de zéro au redémarrage — acceptable en test).
SESSION_SECRET = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)

# Clés des canaux de confiance : SERVICE_API_KEYS=cle-app-customer,cle-erp,...
SERVICE_API_KEYS = frozenset(
    k.strip() for k in os.environ.get("SERVICE_API_KEYS", "").split(",") if k.strip()
)

DEMO_MODE = os.environ.get("DEMO_MODE", "0").lower() in ("1", "true", "yes")

# Token de la console agent : jamais de valeur par défaut devinable.
AGENT_TOKEN = os.environ.get("AGENT_TOKEN")
if not AGENT_TOKEN:
    AGENT_TOKEN = secrets.token_urlsafe(24)
    print(f"[security] AGENT_TOKEN non défini dans .env — token généré pour cette "
          f"session : {AGENT_TOKEN}")


def check_agent_token(token: str) -> None:
    """Console agent — comparaison à temps constant."""
    if not hmac.compare_digest(token or "", AGENT_TOKEN):
        raise HTTPException(401, "token agent invalide")


def _is_service_key(key: str) -> bool:
    return any(hmac.compare_digest(key, k) for k in SERVICE_API_KEYS)


# --- Sessions web signées ----------------------------------------------------

def _sign(user_id: str) -> str:
    return hmac.new(SESSION_SECRET.encode(), user_id.encode(), hashlib.sha256).hexdigest()


def new_session() -> dict:
    """Crée une identité web anonyme : {'user_id': 'web-...', 'token': '...'}"""
    user_id = f"web-{secrets.token_hex(6)}"
    return {"user_id": user_id, "token": f"{user_id}.{_sign(user_id)}"}


def verify_session(token: str) -> str | None:
    """Jeton -> user_id si la signature est valide, sinon None."""
    user_id, _, sig = (token or "").rpartition(".")
    if user_id.startswith("web-") and hmac.compare_digest(sig, _sign(user_id)):
        return user_id
    return None


def resolve_user(user_id: str | None, session_token: str | None, api_key: str | None) -> str:
    """Détermine le user_id légitime de la requête, ou lève 401.

    Priorité : canal de confiance (X-API-Key) > session web > DEMO_MODE.
    """
    if api_key and _is_service_key(api_key):
        if not user_id:
            raise HTTPException(400, "user_id requis avec une clé de service")
        return user_id
    if session_token:
        resolved = verify_session(session_token)
        if resolved:
            return resolved
        raise HTTPException(401, "session invalide ou expirée — rappelez /api/session")
    if user_id and DEMO_MODE:
        return user_id
    raise HTTPException(
        401,
        "authentification requise : X-API-Key (canal de confiance) "
        "ou session_token (POST /api/session)",
    )


# --- Rate limiting (en mémoire, par IP) ---------------------------------------

class RateLimiter:
    """Fenêtre glissante simple : suffisant pour un service mono-instance.

    En multi-instance, remplacer par un limiteur partagé (Redis) ou le
    faire au niveau du reverse-proxy (nginx limit_req).
    """

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: int = 60) -> None:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - window_s:
                hits.popleft()
            if len(hits) >= limit:
                raise HTTPException(429, "trop de requêtes — réessayez dans un instant")
            hits.append(now)


limiter = RateLimiter()
