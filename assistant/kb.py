"""Base de connaissances SQLite FTS5.

Ingestion : faq_yam.md découpé par sections '##' -> table FTS5.
Recherche : seuls les 4 passages les plus pertinents partent au LLM,
au lieu de dumper tout le fichier dans le prompt.
Scalable : ajouter des .md dans knowledge/ suffit (grille tarifaire,
procédures internes, BRD...), ré-ingérés automatiquement si modifiés.
"""
import re
import sqlite3
import threading
import unicodedata
from pathlib import Path

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
DB_PATH = KNOWLEDGE_DIR / "kb.sqlite"

_STOPWORDS = {
    "le", "la", "les", "de", "des", "du", "un", "une", "et", "ou", "en", "au",
    "aux", "pour", "sur", "dans", "est", "sont", "que", "qui", "quoi", "avec",
    "mon", "ma", "mes", "son", "sa", "ses", "je", "tu", "il", "on", "nous",
    "vous", "c", "d", "l", "j", "s", "n", "m", "comment", "pourquoi", "quand",
    "combien", "peux", "peut", "veux", "faire", "quel", "quelle", "quels",
}


def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text)
        if unicodedata.category(c) != "Mn"
    )


class KnowledgeBase:
    def __init__(self, knowledge_dir: Path = KNOWLEDGE_DIR, db_path: Path = DB_PATH):
        self.knowledge_dir = Path(knowledge_dir)
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(source, title, body)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS ingested (source TEXT PRIMARY KEY, mtime REAL)"
        )
        self._lock = threading.Lock()
        self.refresh()

    def refresh(self) -> None:
        """(Ré)ingère les .md modifiés depuis la dernière ingestion."""
        with self._lock:
            self._refresh_locked()

    def _refresh_locked(self) -> None:
        for md in sorted(self.knowledge_dir.glob("*.md")):
            mtime = md.stat().st_mtime
            row = self.db.execute(
                "SELECT mtime FROM ingested WHERE source=?", (md.name,)
            ).fetchone()
            if row and row[0] == mtime:
                continue
            self.db.execute("DELETE FROM chunks WHERE source=?", (md.name,))
            for title, body in self._split_sections(md.read_text(encoding="utf-8")):
                self.db.execute(
                    "INSERT INTO chunks(source, title, body) VALUES (?,?,?)",
                    (md.name, title, body),
                )
            self.db.execute(
                "INSERT OR REPLACE INTO ingested(source, mtime) VALUES (?,?)",
                (md.name, mtime),
            )
        self.db.commit()

    @staticmethod
    def _split_sections(text: str):
        parts = re.split(r"^## +(.+)$", text, flags=re.MULTILINE)
        for i in range(1, len(parts) - 1, 2):
            body = parts[i + 1].strip()
            if body:
                yield parts[i].strip(), body

    def search(self, question: str, k: int = 4) -> list[str]:
        # Ré-ingestion à chaud : éditer un .md suffit, pas besoin de redémarrer
        # (coût : un stat() par fichier, négligeable).
        self.refresh()
        words = re.findall(r"\w+", _strip_accents(question.lower()))
        terms = [w for w in words if len(w) > 1 and w not in _STOPWORDS]
        if not terms:
            return []
        query = " OR ".join(f'"{t}"' for t in terms)
        rows = self.db.execute(
            "SELECT title, body FROM chunks WHERE chunks MATCH ? ORDER BY rank LIMIT ?",
            (query, k),
        ).fetchall()
        return [f"### {title}\n{body}" for title, body in rows]
