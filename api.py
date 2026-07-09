"""Yam Assistant — service central.

UNE seule API pour toutes les plateformes ZamaPay (app customer, app agent,
app merchant, bot WhatsApp, ERP, USSD gateway...).

Authentification (voir security.py) :
  - Canal de confiance (backend d'app, bot, ERP) : header `X-API-Key`
    (clés dans SERVICE_API_KEYS du .env) + user_id déjà vérifié par le canal.
  - Chat web public : POST /api/session -> jeton signé, à renvoyer dans
    `session_token`. Le visiteur ne choisit jamais son user_id.
  - DEMO_MODE=1 (.env, test interne seulement) : user_id libre sans clé,
    pour montrer la personnalisation client à l'équipe.

Endpoints plateformes :
    POST /api/session -> {"user_id": "web-...", "token": "..."}
    POST /api/chat    {"session_token" | "user_id", "message"}
        -> {"reply": "...", "state": "bot|waiting|human"}  (reply=null si agent en charge)
    GET  /api/updates?session_token=...&after=0   (ou user_id=... + X-API-Key)
        -> {"state": "...", "agent_messages": [{id, body, at}]}
    POST /api/upload  (multipart: session_token|user_id, note, file)  max 10 Mo

Endpoints agents (header X-Agent-Token, valeur AGENT_TOKEN du .env) :
    GET  /api/agent/tickets      GET  /api/agent/conversation?user_id=...
    POST /api/agent/take|reply|close

Pages incluses (servies par la même app) :
    /        chat client public          /agent   console agent
Intégration site web existant : <iframe src="http://SERVEUR:8000/" ...></iframe>

Lancement : python -m uvicorn api:app --host 0.0.0.0 --port 8000
"""
import os
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

import security
from assistant import ZamaAssistant
from assistant.handoff import HandoffManager

UPLOAD_DIR = Path(__file__).parent / "data" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".pdf", ".webp"}
MAX_UPLOAD = 10 * 1024 * 1024  # 10 Mo

app = FastAPI(title="Yam Assistant API")

# CORS : uniquement les origines listées dans .env (ALLOWED_ORIGINS=https://app...,...).
# Les pages / et /agent sont servies par cette app (même origine : pas besoin de CORS),
# les backends de confiance appellent en serveur-à-serveur (CORS sans objet).
_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
if _origins:
    app.add_middleware(
        CORSMiddleware, allow_origins=_origins,
        allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-API-Key"],
    )

ai = ZamaAssistant()
hm = HandoffManager()


class ChatIn(BaseModel):
    message: str
    user_id: str | None = None        # canaux de confiance (X-API-Key) / démo
    session_token: str | None = None  # chat web public


class AgentAction(BaseModel):
    user_id: str
    body: str | None = None


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


# ---------- API plateformes ----------

@app.post("/api/session")
def session(request: Request):
    """Identité anonyme pour le chat web public (jeton signé)."""
    security.limiter.check(f"session:{_ip(request)}", limit=10)
    return security.new_session()


@app.post("/api/chat")
def chat(inp: ChatIn, request: Request, x_api_key: str = Header("")):
    security.limiter.check(f"chat:{_ip(request)}", limit=20)
    user_id = security.resolve_user(inp.user_id, inp.session_token, x_api_key)
    reply = ai.reply(user_id, inp.message)
    return {"reply": reply, "state": hm.state(user_id)}


@app.get("/api/history")
def history(request: Request, user_id: str | None = None,
            session_token: str | None = None, x_api_key: str = Header("")):
    """Historique de conversation — pour restaurer le chat au rechargement."""
    security.limiter.check(f"updates:{_ip(request)}", limit=60)
    uid = security.resolve_user(user_id, session_token, x_api_key)
    return {"messages": [{"role": r, "body": b} for r, b in ai.history.get(uid)]}


@app.get("/api/updates")
def updates(request: Request, user_id: str | None = None,
            session_token: str | None = None, after: int = 0,
            x_api_key: str = Header("")):
    security.limiter.check(f"updates:{_ip(request)}", limit=60)
    uid = security.resolve_user(user_id, session_token, x_api_key)
    msgs = [{"id": i, "body": b, "at": a} for i, b, a in hm.agent_replies(uid, after)]
    return {"state": hm.state(uid), "agent_messages": msgs}


@app.post("/api/upload")
def upload(request: Request, user_id: str = Form(None), session_token: str = Form(None),
           note: str = Form(""), file: UploadFile = File(...),
           x_api_key: str = Header("")):
    security.limiter.check(f"upload:{_ip(request)}", limit=5)
    uid = security.resolve_user(user_id, session_token, x_api_key)
    ext = Path(file.filename or "f").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"format non accepté ({ext}) — png, jpg, pdf, webp")
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    size = 0
    with dest.open("wb") as out:
        while chunk := file.file.read(64 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, "fichier trop volumineux (max 10 Mo)")
            out.write(chunk)
    # Une pièce jointe = dossier pour un agent : escalade automatique
    if not hm.is_escalated(uid):
        hm.escalate(uid, f"[pièce jointe] {note or file.filename}")
    hm.log_message(uid, "client", f"📎 {file.filename} — {note}".strip(" —"), file=dest.name)
    return {
        "reply": ("Document bien reçu ✅. Je l'ai transmis avec votre dossier à un agent "
                  "ZamaPay qui vous répondra ici. Vous pouvez ajouter des précisions."),
        "state": hm.state(uid),
    }


@app.get("/files/{name}")
def files(name: str):
    # Noms uuid4 hex (128 bits) : URL non devinable, servie aux agents.
    path = UPLOAD_DIR / Path(name).name
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path)


# ---------- API agents ----------

@app.get("/api/agent/tickets")
def tickets(x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    return [
        {"id": t, "user_id": u, "reason": r, "created_at": c,
         "taken": hm.agent_active(u)}
        for t, u, r, c in hm.pending()
    ]


@app.get("/api/agent/conversation")
def conversation(user_id: str, x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    return [{"sender": s, "body": b, "at": a, "file": f}
            for s, b, a, f in hm.conversation(user_id)]


@app.get("/api/agent/stats")
def agent_stats(x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    stats = hm.stats()
    stats["active_conversations"] = ai.history.active_users()
    return stats


@app.post("/api/agent/take")
def take(inp: AgentAction, x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    hm.take_over(inp.user_id)
    return {"state": hm.state(inp.user_id)}


@app.post("/api/agent/reply")
def agent_reply(inp: AgentAction, x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    hm.log_message(inp.user_id, "agent", inp.body or "")
    # Livraison : le chat web récupère via /api/updates (polling). Pour les
    # canaux push (WhatsApp...), le canal doit poller /api/updates côté backend
    # ou brancher ici l'envoi via son API (Meta Cloud API, etc.).
    return {"state": hm.state(inp.user_id)}


@app.post("/api/agent/close")
def close(inp: AgentAction, x_agent_token: str = Header("")):
    security.check_agent_token(x_agent_token)
    hm.resume(inp.user_id)
    return {"state": "bot"}


# ---------- Pages web ----------

@app.get("/", response_class=HTMLResponse)
def chat_page():
    return (Path(__file__).parent / "web" / "chat.html").read_text(encoding="utf-8")


@app.get("/agent", response_class=HTMLResponse)
def agent_page():
    return (Path(__file__).parent / "web" / "agent.html").read_text(encoding="utf-8")
