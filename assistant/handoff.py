"""Escalade vers un agent humain (human handoff).

Cycle :
  client demande un agent -> ticket créé, mode 'human', le bot se tait
  agent répond via son outil (WhatsApp direct, console...)
  agent clôture -> resume(user_id) -> le bot reprend la main

État stocké en SQLite (state.sqlite) pour survivre aux redémarrages
et être lisible par une future console agent.
"""
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

STATE_DB = Path(__file__).parent / "state.sqlite"


def connect_state_db(db_path: Path) -> sqlite3.Connection:
    """Connexion SQLite durcie pour un service multi-thread/multi-process :
    WAL (lecteurs et écrivain simultanés) + busy_timeout (pas de
    'database is locked' immédiat sous charge)."""
    db = sqlite3.connect(db_path, check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    return db

# Intention explicite uniquement : verbe de contact + cible humaine, ou réclamation.
# ("quelqu'un m'a envoyé de l'argent" ne doit PAS déclencher.)
# parl\w* / parte\w* tolère les fautes courantes ("parte", "parlé", "parler")
HUMAN_REQUEST = re.compile(
    r"(?:\b(?:parl\w*|parte\w*|discuter|contacter|joindre|voir|passe[rz]?[- ]moi)\b.{0,30}"
    r"\b(?:agent|conseiller|humain|responsable|service\s+client)\b)"
    r"|\bagent\s+humain\b"
    r"|\b(?:je\s+veux|il\s+me\s+faut)\s+(?:un\s+|l')?(?:agent|conseiller|humain)\b"
    r"|\bvrai[e]?\s+(?:personne|humain|assistant)\b"
    r"|\bpas\s+(?:une?\s+)?ia\b"
    r"|\br[ée]clamation\b|\bplainte\b",
    re.IGNORECASE,
)

CANCEL_REQUEST = re.compile(
    r"\bannul(?:er|e|é)\b.{0,20}\b(?:agent|demande|ticket)\b|\bannuler\b\s*$",
    re.IGNORECASE,
)


class HandoffManager:
    def __init__(self, db_path: Path = STATE_DB):
        self.db = connect_state_db(db_path)
        self._lock = threading.Lock()
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS escalations (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               user_id TEXT, reason TEXT, status TEXT DEFAULT 'open',
               created_at TEXT, closed_at TEXT, taken_at TEXT)"""
        )
        try:  # migration des anciennes bases
            self.db.execute("ALTER TABLE escalations ADD COLUMN taken_at TEXT")
        except sqlite3.OperationalError:
            pass
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS handoff_messages (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               escalation_id INTEGER, sender TEXT, body TEXT, at TEXT, file TEXT)"""
        )
        try:  # migration des anciennes bases
            self.db.execute("ALTER TABLE handoff_messages ADD COLUMN file TEXT")
        except sqlite3.OperationalError:
            pass
        self.db.commit()

    def wants_human(self, message: str) -> bool:
        return bool(HUMAN_REQUEST.search(message))

    def wants_cancel(self, message: str) -> bool:
        return bool(CANCEL_REQUEST.search(message))

    def agent_replies(self, user_id: str, after_id: int = 0) -> list[tuple]:
        """Réponses agent non lues -> [(id, body, at)] — à pousser au client."""
        return self.db.execute(
            """SELECT m.id, m.body, m.at FROM handoff_messages m
               JOIN escalations e ON e.id = m.escalation_id
               WHERE e.user_id=? AND m.sender='agent' AND m.id>? ORDER BY m.id""",
            (user_id, after_id),
        ).fetchall()

    def is_escalated(self, user_id: str) -> bool:
        return self._open_id(user_id) is not None

    def agent_active(self, user_id: str) -> bool:
        """True si un agent a pris le ticket en charge -> le bot se tait."""
        row = self.db.execute(
            "SELECT taken_at FROM escalations WHERE user_id=? AND status='open'",
            (user_id,),
        ).fetchone()
        return bool(row and row[0])

    def take_over(self, user_id: str) -> None:
        """L'agent prend le relais : conversation humain-humain."""
        with self._lock:
            self.db.execute(
                "UPDATE escalations SET taken_at=? WHERE user_id=? AND status='open' AND taken_at IS NULL",
                (datetime.now().isoformat(timespec="seconds"), user_id),
            )
            self.db.commit()

    def state(self, user_id: str) -> str:
        """'bot' | 'waiting' | 'human' — pour l'affichage des interfaces."""
        if not self.is_escalated(user_id):
            return "bot"
        return "human" if self.agent_active(user_id) else "waiting"

    def escalate(self, user_id: str, reason: str) -> int:
        """Crée le ticket et passe le client en mode humain."""
        with self._lock:
            existing = self._open_id(user_id)
            if existing:
                return existing
            cur = self.db.execute(
                "INSERT INTO escalations(user_id, reason, created_at) VALUES (?,?,?)",
                (user_id, reason[:500], datetime.now().isoformat(timespec="seconds")),
            )
            self.db.commit()
            return cur.lastrowid

    def log_message(self, user_id: str, sender: str, body: str, file: str | None = None) -> None:
        """Trace les messages pendant l'escalade (sender: 'client' | 'agent')."""
        if sender == "agent":
            self.take_over(user_id)  # premier message agent = prise en charge
        with self._lock:
            esc_id = self._open_id(user_id)
            if esc_id:
                self.db.execute(
                    "INSERT INTO handoff_messages(escalation_id, sender, body, at, file) VALUES (?,?,?,?,?)",
                    (esc_id, sender, body, datetime.now().isoformat(timespec="seconds"), file),
                )
                self.db.commit()

    def resume(self, user_id: str) -> None:
        """L'agent clôture : le bot reprend la main."""
        with self._lock:
            self.db.execute(
                "UPDATE escalations SET status='closed', closed_at=? WHERE user_id=? AND status='open'",
                (datetime.now().isoformat(timespec="seconds"), user_id),
            )
            self.db.commit()

    def conversation(self, user_id: str) -> list[tuple]:
        """Messages du ticket ouvert -> [(sender, body, at, file)] — console agent."""
        esc_id = self._open_id(user_id)
        if not esc_id:
            return []
        return self.db.execute(
            "SELECT sender, body, at, file FROM handoff_messages WHERE escalation_id=? ORDER BY id",
            (esc_id,),
        ).fetchall()

    def pending(self) -> list[tuple]:
        """Tickets ouverts — pour la console agent."""
        return self.db.execute(
            "SELECT id, user_id, reason, created_at FROM escalations WHERE status='open' ORDER BY created_at"
        ).fetchall()

    def stats(self) -> dict:
        """Indicateurs pour la page Statistiques de la console agent."""
        one = lambda sql: self.db.execute(sql).fetchone()[0]
        total = one("SELECT COUNT(*) FROM escalations")
        open_ = one("SELECT COUNT(*) FROM escalations WHERE status='open'")
        taken = one("SELECT COUNT(*) FROM escalations WHERE status='open' AND taken_at IS NOT NULL")
        closed = one("SELECT COUNT(*) FROM escalations WHERE status='closed'")
        # Temps moyen de prise en charge (minutes), tickets pris uniquement.
        avg_take = one(
            """SELECT AVG((julianday(taken_at) - julianday(created_at)) * 1440)
               FROM escalations WHERE taken_at IS NOT NULL"""
        )
        msgs_today = one(
            "SELECT COUNT(*) FROM handoff_messages WHERE substr(at,1,10)=date('now','localtime')"
        )
        # Tickets par jour, 14 derniers jours (les jours sans ticket sont absents :
        # l'interface comble les trous).
        per_day = dict(self.db.execute(
            """SELECT substr(created_at,1,10) AS d, COUNT(*) FROM escalations
               WHERE created_at >= date('now','localtime','-13 days')
               GROUP BY d ORDER BY d"""
        ).fetchall())
        # Origine des escalades (préfixes posés par le moteur).
        origins = {"client": 0, "ia": 0, "piece_jointe": 0}
        for (reason,) in self.db.execute("SELECT reason FROM escalations"):
            if reason.startswith("[IA]"):
                origins["ia"] += 1
            elif reason.startswith("[pièce jointe]"):
                origins["piece_jointe"] += 1
            else:
                origins["client"] += 1
        return {
            "tickets": {"total": total, "open": open_, "taken": taken, "closed": closed},
            "avg_take_minutes": round(avg_take, 1) if avg_take is not None else None,
            "messages_today": msgs_today,
            "per_day": per_day,
            "origins": origins,
        }

    def _open_id(self, user_id: str):
        row = self.db.execute(
            "SELECT id FROM escalations WHERE user_id=? AND status='open'", (user_id,)
        ).fetchone()
        return row[0] if row else None
