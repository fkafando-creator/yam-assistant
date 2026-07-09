# Déploiement Yam Assistant

## Option A — Démo en ligne gratuite : Hugging Face Spaces (~10 min)

Parfait pour montrer le bot à l'équipe avec un simple lien, avant le test interne.

1. Créer un compte sur https://huggingface.co puis **New Space** → SDK : **Docker**,
   visibilité : **Private** (l'équipe seulement) ou Public.
2. Pousser le contenu du dossier `zama-assistant` dans le Space (interface web
   "Files" → upload, ou `git push`). Le `Dockerfile` est déjà compatible
   (le Space définit `PORT=7860`, l'image l'utilise automatiquement).
3. Dans **Settings → Variables and secrets** du Space, ajouter :
   - `LLM_PROVIDER` = `gemini` (secret `GEMINI_API_KEY` = clé gratuite
     https://aistudio.google.com) — **le Qwen local ne tourne pas sur le Space** :
     pas de GPU sur le tier gratuit, donc pour la démo en ligne on passe par le
     free tier Gemini. En interne, on garde Qwen/Ollama gratuit.
   - `AGENT_TOKEN` = un token fort (console agent)
   - `DEMO_MODE` = `1` (pour montrer la personnalisation client)
   - `SESSION_SECRET` = chaîne aléatoire longue
4. Le chat est en ligne : `https://VOTRE-SPACE.hf.space` (console : `/agent`).

⚠️ Limites du Space gratuit — c'est une **vitrine de démo**, pas la production :
- stockage **éphémère** : tickets, historiques et pièces jointes repartent de zéro
  à chaque redémarrage du Space ;
- pas de yam.db (personnalisation limitée à ce que contient l'image) ;
- le Space s'endort après ~48 h d'inactivité (se réveille au premier visiteur).

## Option B — Machine autonome (test interne & production)

## Ce qu'il faut demander (specs serveur)

**Option pilote (recommandée pour commencer)** — n'importe quelle machine dédiée :

| Composant | Minimum | Confortable |
|---|---|---|
| GPU | NVIDIA 8 Go VRAM (RTX 3060/4060) | RTX 4070+ 12 Go |
| RAM | 16 Go | 32 Go |
| Disque | 30 Go libres (SSD) | 100 Go |
| OS | Ubuntu 22.04+ ou Windows 11 + Docker | Ubuntu Server |
| Réseau | IP fixe sur le LAN, port 8000 ouvert | — |

Sans GPU : possible en CPU avec `qwen3:4b` (réponses ~20-40 s — acceptable pilote, pas production).

**Option production** : le serveur Huawei Atlas existant (NPU Ascend, serving via MindIE,
même API OpenAI-compatible → seule la variable `LOCAL_BASE_URL` change). Zéro achat.

## Installation (une seule fois, ~15 min)

```bash
# 1. Docker + (si GPU) nvidia-container-toolkit
# 2. Copier le dossier zama-assistant sur le serveur, puis :
cd zama-assistant
# décommenter le bloc GPU dans docker-compose.yml si GPU présent
docker compose up -d --build
docker compose exec ollama ollama pull qwen3:8b
```

## Accès — "tout le monde avec le lien"

- Chat client : `http://IP_DU_SERVEUR:8000` — chaque visiteur a sa propre session
- Console agents : `http://IP_DU_SERVEUR:8000/agent` (token : variable `AGENT_TOKEN`)
- Intégration site web existant (2 min) : `<iframe src="http://IP_DU_SERVEUR:8000/" style="width:400px;height:600px;border:0"></iframe>`
- App customer / agent / merchant, bot WhatsApp, ERP : chaque backend reçoit sa clé
  (`SERVICE_API_KEYS` du .env) et appelle
  `POST http://IP_DU_SERVEUR:8000/api/chat` avec le header `X-API-Key: sa-clé` et
  `{"user_id": "<numéro vérifié>", "message": "..."}` — une seule API pour tous les canaux.

Exposition sur internet (hors LAN) : reverse proxy HTTPS (Caddy/Nginx) devant le port 8000
+ nom de domaine (ex. `assistant.zamapay.com`). À faire AVANT toute ouverture publique.

## Sécurité avant production

- Changer `AGENT_TOKEN` dans docker-compose.yml
- HTTPS obligatoire si accessible hors LAN
- La base clients (yam.db) reste en lecture seule ; l'IA tourne sur site : aucune donnée ne sort
- Sauvegarder le volume `./data` (tickets + pièces jointes)

## Mise à jour de la base de connaissances

Déposer/modifier les `.md` dans `assistant/knowledge/` puis `docker compose restart yam-assistant`.
