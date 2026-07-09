---
title: Yam Assistant
emoji: 💬
colorFrom: yellow
colorTo: red
sdk: docker
app_port: 8000
pinned: false
---

# zama-assistant

Assistant IA conversationnel pour **Yam by ZamaPay** — **service central unique**,
branchable dans toutes les plateformes (app customer, app agent, app merchant,
bot WhatsApp, ERP, USSD...) via deux contrats :

```python
# En librairie Python (même process, ex: yam-bot)
from assistant import ZamaAssistant
bot = ZamaAssistant()
bot.reply(user_id, message)   # -> str | None (None = agent humain en charge)
bot.reset(user_id)            # efface l'historique
```

```http
# En service HTTP (toutes les autres plateformes)
POST /api/chat   {"user_id": "...", "message": "..."}   + header X-API-Key
```

## Démarrage (100 % local, gratuit)

```bash
pip install -r requirements.txt
copy .env.example .env
ollama pull qwen3:8b          # modèle local (LLM_PROVIDER=local, défaut)
python cli.py                 # test terminal
python -m uvicorn api:app --host 0.0.0.0 --port 8000
#   -> http://localhost:8000/        chat client
#   -> http://localhost:8000/agent   console agent (token = AGENT_TOKEN du .env)
```

Alternative cloud : `LLM_PROVIDER=gemini` + clé https://aistudio.google.com (free tier).

## Architecture

```
[app customer] [app agent] [app merchant] [bot WhatsApp] [ERP]
      │ X-API-Key + user_id vérifié par le canal
      ▼                              [chat web public]
   API FastAPI (api.py)  ◄───────────  session signée /api/session
      │
ZamaAssistant.reply()
   ├─ garde-fou PIN/OTP (regex, bloqué AVANT le LLM)
   ├─ anti-injection balise <AGENT>, message borné à 2000 caractères
   ├─ historique par user (SQLite — survit aux redémarrages, multi-worker OK)
   ├─ KB FTS5 (knowledge/*.md) : 4 passages pertinents seulement dans le prompt
   ├─ contexte client yam.db (lecture seule) : solde, KYC, 5 dernières tx
   └─ LLM : Qwen local (Ollama/vLLM) ou Gemini + system prompt EME
             └─ escalade humaine : regex explicite OU balise <AGENT> émise par l'IA
```

## Sécurité (voir `security.py`)

| Menace | Protection |
|---|---|
| Lire le solde d'autrui en forgeant `user_id` (IDOR) | `user_id` jamais accepté du client : clé de service (canaux) ou session web signée HMAC (`web-...`, sans collision avec les numéros) |
| Saturation du LLM / de l'API | Rate limiting par IP (chat 20/min, upload 5/min, updates 60/min) |
| Upload géant (disque plein) | Vraie limite 10 Mo (lecture par blocs, 413 au-delà) |
| Token agent deviné | Pas de valeur par défaut : `AGENT_TOKEN` du .env ou aléatoire au démarrage ; comparaison à temps constant |
| Appels depuis des sites tiers | CORS fermé par défaut (`ALLOWED_ORIGINS` pour ouvrir) |
| Client qui tape `<AGENT>` | Balise retirée des messages entrants |

`DEMO_MODE=1` (test interne) autorise `/?user=22670000001` sans clé pour montrer
la personnalisation à l'équipe. **Mettre à 0 avant toute exposition externe.**

- **Conformité EME** : jamais de demande de PIN, pas d'invention de statut/frais,
  aucune opération exécutée, escalade humaine sur réclamation.
- **Base de connaissances** : `assistant/knowledge/*.md` — le bot ne répond QUE
  sur ce contenu ; les placeholders `[À COMPLÉTER]` sont filtrés en sortie.

## Tests

```bash
python -m pytest tests/ -q
```

## Intégration d'un canal (2 minutes)

1. Générer une clé : `python -c "import secrets; print(secrets.token_urlsafe(24))"`
   et l'ajouter à `SERVICE_API_KEYS` du .env (une clé par canal, séparées par virgules).
2. Le backend du canal appelle `POST /api/chat` avec `X-API-Key: <clé>` et le
   `user_id` (numéro) qu'il a déjà authentifié.
3. Réponses agent : poller `GET /api/updates?user_id=...&after=<dernier id>`
   (même header) et pousser au client via le canal (ex: API Meta pour WhatsApp).

Exemples : `whatsapp_example.py` (webhook), `cli.py` (terminal), `chat_web.py` (Streamlit).

## Production (après le test interne)

- `DEMO_MODE=0`, `AGENT_TOKEN` + `SERVICE_API_KEYS` + `SESSION_SECRET` définis.
- HTTPS via reverse-proxy (nginx/caddy) — les clés transitent en clair sinon.
- Multi-instance : rate limiter partagé (Redis ou nginx `limit_req`) ; l'état
  (historique, tickets) est déjà en SQLite WAL, migrer vers Postgres/Redis si
  plusieurs serveurs.
- Évolutions : RAG vectoriel si la FAQ grossit, comptes agents individuels,
  accès lecture aux transactions via l'API DigiPay.
