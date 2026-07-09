"""Sécurité de l'API : auth, IDOR, upload, token agent.

L'environnement de test est fixé AVANT l'import de api.py/security.py
(DEMO_MODE=0 : configuration de production).
"""
import importlib
import io
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

SERVICE_KEY = "cle-canal-test"
AGENT_TOKEN = "token-agent-test"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    os.environ.update({
        "DEMO_MODE": "0",
        "SERVICE_API_KEYS": SERVICE_KEY,
        "AGENT_TOKEN": AGENT_TOKEN,
        "SESSION_SECRET": "secret-de-test",
    })
    import security
    importlib.reload(security)
    import api
    importlib.reload(api)

    # Isolation : état temporaire + faux LLM (aucun appel réseau)
    from assistant.engine import ZamaAssistant
    from assistant.handoff import HandoffManager
    from tests.conftest import FakeProvider

    tmp = tmp_path_factory.mktemp("state")
    api.ai = ZamaAssistant(provider=FakeProvider(),
                           user_db_path=tmp / "absent.db",
                           state_db_path=tmp / "state.sqlite")
    api.hm = HandoffManager(tmp / "state.sqlite")
    api.ai.handoff = api.hm

    from fastapi.testclient import TestClient
    return TestClient(api.app)


# ---------- IDOR : le user_id n'est jamais accepté sans preuve ----------

def test_chat_sans_auth_refuse(client):
    r = client.post("/api/chat", json={"user_id": "22670000001", "message": "mon solde ?"})
    assert r.status_code == 401


def test_updates_sans_auth_refuse(client):
    assert client.get("/api/updates?user_id=22670000001").status_code == 401


def test_mauvaise_cle_service_refusee(client):
    r = client.post("/api/chat", headers={"X-API-Key": "fausse-cle"},
                    json={"user_id": "22670000001", "message": "bonjour"})
    assert r.status_code == 401


def test_canal_de_confiance_ok(client):
    r = client.post("/api/chat", headers={"X-API-Key": SERVICE_KEY},
                    json={"user_id": "22670000001", "message": "bonjour"})
    assert r.status_code == 200
    assert r.json()["state"] == "bot"


# ---------- Sessions web signées ----------

def test_session_web_ok(client):
    token = client.post("/api/session").json()["token"]
    r = client.post("/api/chat", json={"session_token": token, "message": "bonjour"})
    assert r.status_code == 200


def test_session_forgee_refusee(client):
    r = client.post("/api/chat",
                    json={"session_token": "web-hack.deadbeef", "message": "bonjour"})
    assert r.status_code == 401


def test_stats_agent(client):
    token = client.post("/api/session").json()["token"]
    client.post("/api/chat", json={"session_token": token,
                                   "message": "je veux parler à un agent"})
    s = client.get("/api/agent/stats",
                   headers={"X-Agent-Token": AGENT_TOKEN}).json()
    assert s["tickets"]["open"] >= 1
    assert "per_day" in s and "origins" in s
    assert s["active_conversations"] >= 0


def test_stats_sans_token_refuse(client):
    assert client.get("/api/agent/stats").status_code == 401


def test_history_restaure_la_conversation(client):
    token = client.post("/api/session").json()["token"]
    client.post("/api/chat", json={"session_token": token, "message": "bonjour l'assistant"})
    j = client.get(f"/api/history?session_token={token}").json()
    assert any(m["role"] == "user" and "bonjour l'assistant" in m["body"]
               for m in j["messages"])


def test_history_sans_auth_refuse(client):
    assert client.get("/api/history?user_id=22670000001").status_code == 401


def test_session_ne_donne_pas_un_numero(client):
    # une session web produit un user_id web-... : jamais un numéro client
    j = client.post("/api/session").json()
    assert j["user_id"].startswith("web-")


# ---------- Upload : vraie limite de taille ----------

def test_upload_trop_gros_refuse_413(client):
    token = client.post("/api/session").json()["token"]
    big = io.BytesIO(b"x" * (11 * 1024 * 1024))  # 11 Mo
    r = client.post("/api/upload", data={"session_token": token},
                    files={"file": ("recu.png", big, "image/png")})
    assert r.status_code == 413


def test_upload_extension_interdite(client):
    token = client.post("/api/session").json()["token"]
    r = client.post("/api/upload", data={"session_token": token},
                    files={"file": ("virus.exe", io.BytesIO(b"x"), "application/x-exe")})
    assert r.status_code == 400


def test_upload_valide_escalade(client):
    token = client.post("/api/session").json()["token"]
    r = client.post("/api/upload", data={"session_token": token},
                    files={"file": ("recu.png", io.BytesIO(b"png"), "image/png")})
    assert r.status_code == 200
    assert r.json()["state"] == "waiting"  # pièce jointe -> ticket agent


# ---------- Console agent ----------

def test_agent_sans_token_refuse(client):
    assert client.get("/api/agent/tickets").status_code == 401
    assert client.get("/api/agent/tickets",
                      headers={"X-Agent-Token": "mauvais"}).status_code == 401


def test_flux_agent_complet(client):
    # le client demande un humain via un canal de confiance
    client.post("/api/chat", headers={"X-API-Key": SERVICE_KEY},
                json={"user_id": "22670000002", "message": "je veux parler à un agent humain"})
    H = {"X-Agent-Token": AGENT_TOKEN}
    tickets = client.get("/api/agent/tickets", headers=H).json()
    assert any(t["user_id"] == "22670000002" for t in tickets)

    client.post("/api/agent/take", headers=H, json={"user_id": "22670000002"})
    client.post("/api/agent/reply", headers=H,
                json={"user_id": "22670000002", "body": "Bonjour, un agent ici."})

    # le canal récupère la réponse agent
    r = client.get("/api/updates?user_id=22670000002",
                   headers={"X-API-Key": SERVICE_KEY}).json()
    assert r["state"] == "human"
    assert any("agent ici" in m["body"] for m in r["agent_messages"])

    client.post("/api/agent/close", headers=H, json={"user_id": "22670000002"})
    r = client.get("/api/updates?user_id=22670000002",
                   headers={"X-API-Key": SERVICE_KEY}).json()
    assert r["state"] == "bot"
