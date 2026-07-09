"""Contexte client — rend les réponses personnalisées, pas génériques.

Lit la base yam.db (schéma yam-bot) : profil KYC, solde, dernières
transactions. Le tout est injecté dans le prompt pour que le bot
réponde avec LES données du client ("votre transfert de 5 000 XOF à
Awa est confirmé"), pas des généralités.

Lecture seule. Si la base ou le client n'existe pas -> contexte vide,
le bot répond alors uniquement depuis la base de connaissances.
"""
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).parent.parent.parent / "yam-bot" / "data" / "yam.db"

_TX_LABELS = {
    "transfer": "Transfert",
    "deposit": "Dépôt",
    "withdrawal": "Retrait",
    "bill": "Facture",
}


class UserContextProvider:
    def __init__(self, db_path: str | Path = DEFAULT_DB):
        self.db_path = Path(db_path)

    def get(self, phone: str) -> str:
        """Retourne un bloc texte prêt à injecter dans le prompt ('' si inconnu)."""
        if not self.db_path.exists():
            return ""
        db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            user = db.execute(
                "SELECT * FROM users WHERE phone=?", (phone,)
            ).fetchone()
            if not user:
                return ""
            lines = [
                "## Données du client (utilise-les pour répondre précisément)",
                f"- Nom : {user['full_name'] or user['display_name'] or 'non renseigné'}",
                f"- Niveau KYC : {user['kyc_level']} (statut : {user['kyc_status']})",
                f"- Solde : {user['balance_xof']:,.0f} XOF".replace(",", " "),
                f"- Volume utilisé aujourd'hui : {user['daily_volume_xof']:,.0f} XOF".replace(",", " "),
            ]
            txs = db.execute(
                "SELECT * FROM transactions WHERE phone=? ORDER BY created_at DESC LIMIT 5",
                (phone,),
            ).fetchall()
            if txs:
                lines.append("- 5 dernières transactions :")
                for tx in txs:
                    label = _TX_LABELS.get(tx["tx_type"], tx["tx_type"])
                    who = f" → {tx['counterparty_name'] or tx['counterparty']}" if tx["counterparty"] else ""
                    amount = f"{tx['amount_xof']:,.0f}".replace(",", " ")
                    lines.append(
                        f"  - [{tx['created_at']}] {label}{who} : {amount} XOF — "
                        f"statut {tx['status']} (réf {tx['id']})"
                    )
            return "\n".join(lines)
        finally:
            db.close()
