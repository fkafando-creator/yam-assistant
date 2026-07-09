"""Moteur de l'assistant Yam — isolé, aucun couplage avec un canal.

v3 : multi-provider. Choix dans .env :
    LLM_PROVIDER=gemini   -> API Google (free tier, démo)
    LLM_PROVIDER=local    -> modèle local via API OpenAI-compatible
                             (Ollama, vLLM, MindIE sur Atlas...)
    LOCAL_BASE_URL=http://localhost:11434/v1
    LOCAL_MODEL=qwen3:8b

Le reste (KB FTS5, contexte client, handoff, garde-fous) est identique
quel que soit le provider.
"""
import logging
import os
import re
import threading
from pathlib import Path

logger = logging.getLogger("zama-assistant")

from dotenv import load_dotenv

from .handoff import HandoffManager, STATE_DB, connect_state_db
from .kb import KnowledgeBase
from .prompts import SYSTEM_PROMPT, HANDOFF_MESSAGE
from .user_context import UserContextProvider

load_dotenv(Path(__file__).parent.parent / ".env")

PIN_PATTERN = re.compile(r"(?:pin|code)\D{0,15}\b\d{4,6}\b", re.IGNORECASE)

# Même plafond de sortie quel que soit le provider (sinon réponses tronquées
# différemment selon l'environnement).
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "500"))

# Placeholders de la KB ([À COMPLÉTER ...]) : ne doivent jamais fuir au client.
PLACEHOLDER_RE = re.compile(r"\[(?:À|A)\s*COMPL[ÉE]TER[^\]]*\]", re.IGNORECASE)

ERROR_MESSAGE = (
    "Je rencontre un souci technique. Réessayez dans un instant ou "
    "contactez le service client ZamaPay."
)


class GeminiProvider:
    def __init__(self, api_key=None, model=None):
        from google import genai
        from google.genai import types

        self._types = types
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    def generate(self, system_prompt, history, message):
        t = self._types
        contents = [
            t.Content(role="user" if r == "user" else "model", parts=[t.Part(text=txt)])
            for r, txt in history
        ] + [t.Content(role="user", parts=[t.Part(text=message)])]
        response = self.client.models.generate_content(
            model=self.model,
            contents=contents,
            config=t.GenerateContentConfig(
                system_instruction=system_prompt, temperature=0.3,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            ),
        )
        return (response.text or "").strip()


THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class LocalProvider:
    """Tout serveur OpenAI-compatible : Ollama, vLLM, LM Studio, MindIE..."""

    def __init__(self, base_url=None, model=None):
        import httpx

        self.base_url = (base_url or os.environ.get(
            "LOCAL_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.model = model or os.environ.get("LOCAL_MODEL", "qwen3:8b")
        self.http = httpx.Client(timeout=180)

    def generate(self, system_prompt, history, message):
        messages = [{"role": "system", "content": system_prompt}]
        messages += [{"role": r if r == "user" else "assistant", "content": txt}
                     for r, txt in history]
        messages.append({"role": "user", "content": message})
        r = self.http.post(f"{self.base_url}/chat/completions", json={
            "model": self.model, "messages": messages, "stream": False,
            "temperature": 0.3, "max_tokens": MAX_OUTPUT_TOKENS,
        })
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        # Qwen3 peut inclure son raisonnement <think>...</think> : on le retire
        return THINK_RE.sub("", content).strip()


def _make_provider(name=None):
    # Défaut : modèle local (Ollama/vLLM) — gratuit, aucune clé requise.
    name = (name or os.environ.get("LLM_PROVIDER", "local")).lower()
    return GeminiProvider() if name == "gemini" else LocalProvider()


class HistoryStore:
    """Historique de conversation par utilisateur, en SQLite.

    Persistant (survit aux redémarrages) et partageable entre plusieurs
    workers/process — contrairement à un dict en mémoire.
    """

    def __init__(self, db_path: Path = STATE_DB, max_turns: int = 10):
        self.db = connect_state_db(db_path)
        self.max_messages = 2 * max_turns  # un tour = user + assistant
        self._lock = threading.Lock()
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS chat_history (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT, role TEXT, body TEXT)"""
        )
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_user ON chat_history(user_id, id)"
        )
        self.db.commit()

    def get(self, user_id: str) -> list[tuple[str, str]]:
        rows = self.db.execute(
            "SELECT role, body FROM chat_history WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, self.max_messages),
        ).fetchall()
        return rows[::-1]

    def append(self, user_id: str, role: str, body: str) -> None:
        with self._lock:
            self.db.execute(
                "INSERT INTO chat_history(user_id, role, body) VALUES (?,?,?)",
                (user_id, role, body),
            )
            self.db.execute(
                """DELETE FROM chat_history WHERE user_id=? AND id NOT IN
                   (SELECT id FROM chat_history WHERE user_id=? ORDER BY id DESC LIMIT ?)""",
                (user_id, user_id, self.max_messages),
            )
            self.db.commit()

    def clear(self, user_id: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM chat_history WHERE user_id=?", (user_id,))
            self.db.commit()

    def active_users(self) -> int:
        """Nombre de conversations distinctes connues — pour les statistiques."""
        return self.db.execute(
            "SELECT COUNT(DISTINCT user_id) FROM chat_history"
        ).fetchone()[0]


class ZamaAssistant:
    def __init__(self, provider=None, user_db_path=None, max_history_turns=10,
                 state_db_path=STATE_DB):
        self.provider = provider if hasattr(provider, "generate") else _make_provider(provider)
        self.kb = KnowledgeBase()
        self.handoff = HandoffManager(state_db_path)
        self.user_context = (
            UserContextProvider(user_db_path) if user_db_path else UserContextProvider()
        )
        self.history = HistoryStore(state_db_path, max_turns=max_history_turns)

    def reply(self, user_id: str, message: str) -> str | None:
        """Point d'entrée unique : (user_id, message) -> réponse texte.

        Retourne None quand un agent humain est en charge de la conversation :
        le canal ne doit alors RIEN envoyer (l'agent répond lui-même).
        """
        # <AGENT> est une balise de contrôle interne (escalade décidée par l'IA) :
        # un client qui la tape ne doit pas pouvoir déclencher le mécanisme.
        message = (message or "").replace("<AGENT>", "").strip()
        if not message:
            return "Je n'ai pas reçu votre message. Pouvez-vous reformuler ?"
        message = message[:2000]  # borne la taille (coût LLM, abus)

        if PIN_PATTERN.search(message):
            return (
                "⚠️ Ne partagez jamais votre code PIN ou un code reçu par SMS, "
                "même avec moi. Si vous venez de l'écrire ici, changez-le dans "
                "l'application Yam par précaution. Comment puis-je vous aider ?"
            )

        state = self.handoff.state(user_id)
        escalated = state != "bot"

        if state == "human":
            # Un agent est en charge : le bot se tait, on trace seulement.
            self.handoff.log_message(user_id, "client", message)
            return None

        if state == "waiting":
            self.handoff.log_message(user_id, "client", message)
            if self.handoff.wants_cancel(message):
                self.handoff.resume(user_id)
                return (
                    "D'accord, j'ai annulé votre demande d'agent. "
                    "Je reste à votre disposition, comment puis-je vous aider ?"
                )
        elif self.handoff.wants_human(message):
            ticket = self.handoff.escalate(user_id, message)
            self.handoff.log_message(user_id, "client", message)
            return (
                f"Bien sûr, je transmets votre demande à un agent ZamaPay "
                f"(ticket n°{ticket}). Il vous répondra ici même. En attendant, "
                f"je peux continuer à répondre à vos questions — et écrivez "
                f"« annuler » si vous n'avez plus besoin de l'agent."
            )

        chunks = self.kb.search(message, k=4)
        knowledge = "\n\n".join(chunks) if chunks else "(aucun passage trouvé)"
        client_block = self.user_context.get(user_id)
        if client_block:
            knowledge = f"{knowledge}\n\n{client_block}"
        system_prompt = SYSTEM_PROMPT.format(knowledge=knowledge)

        history = self.history.get(user_id)
        try:
            answer = self.provider.generate(system_prompt, history, message)
            # Un placeholder de la KB ne doit jamais atteindre le client.
            answer = PLACEHOLDER_RE.sub("", answer).strip()
            answer = answer or HANDOFF_MESSAGE
        except Exception as exc:
            logger.error("Echec provider %s : %s", type(self.provider).__name__, exc)
            return ERROR_MESSAGE

        # Escalade décidée par l'IA (frustration, fraude, besoin d'humain...)
        if "<AGENT>" in answer:
            answer = answer.replace("<AGENT>", "").strip()
            if not escalated:
                ticket = self.handoff.escalate(user_id, f"[IA] {message}")
                self.handoff.log_message(user_id, "client", message)
                escalated = True
                answer += (
                    f"\n\nJ'ai transmis votre demande à un agent ZamaPay "
                    f"(ticket n°{ticket}), il vous répondra ici même."
                )

        self.history.append(user_id, "user", message)
        self.history.append(user_id, "assistant", answer)
        if escalated and self.handoff.is_escalated(user_id):
            answer += "\n\n📌 Un agent ZamaPay a été notifié et vous répondra ici."
        return answer

    def reset(self, user_id: str) -> None:
        self.history.clear(user_id)
