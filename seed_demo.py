"""Insère un client de démo dans yam.db pour montrer la personnalisation.

python seed_demo.py          # crée Awa Ouédraogo (22670000001) + 4 transactions
python cli.py                # puis : "Où en est mon dernier transfert ?"
"""
import sqlite3
from datetime import datetime, timedelta

from assistant.user_context import DEFAULT_DB

PHONE = "22670000001"

db = sqlite3.connect(DEFAULT_DB)
now = datetime.now()

db.execute("DELETE FROM users WHERE phone=?", (PHONE,))
db.execute("DELETE FROM transactions WHERE phone=?", (PHONE,))
db.execute(
    """INSERT INTO users (phone, display_name, full_name, kyc_level, kyc_status,
       yam_id, pin_hash, balance_xof, daily_volume_xof, daily_reset_date,
       created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
    (PHONE, "Awa", "Awa OUEDRAOGO", 2, "verified", "YAM-0001", "x",
     47500, 15000, now.date().isoformat(), now.isoformat(), now.isoformat()),
)
txs = [
    ("transfer", 15000, "22670000002", "Salif SAWADOGO", "completed", None, 0),
    ("bill", 8200, "SONABEL", "SONABEL", "completed", None, 1),
    ("deposit", 25000, "AGT-112", "Agent Gounghin", "completed", None, 2),
    ("transfer", 5000, "22670000003", "Mariam KABORE", "pending", "réseau", 3),
]
for tx_type, amount, cp, cp_name, status, reason, days_ago in txs:
    db.execute(
        """INSERT INTO transactions (phone, tx_type, amount_xof, counterparty,
           counterparty_name, status, reason, created_at) VALUES (?,?,?,?,?,?,?,?)""",
        (PHONE, tx_type, amount, cp, cp_name, status, reason,
         (now - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M")),
    )
db.commit()
print(f"Client démo créé : Awa OUEDRAOGO ({PHONE}), niveau 2, solde 47 500 XOF, 4 transactions.")
print(f"Base : {DEFAULT_DB}")
