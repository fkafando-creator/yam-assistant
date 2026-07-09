"""Console agent (démo) : voir les tickets, répondre, rendre la main au bot.

python agent_console.py
Commandes :
  list                    tickets ouverts
  view <user_id>          messages du ticket
  msg <user_id> <texte>   répondre au client (en prod : envoi WhatsApp)
  close <user_id>         clôturer -> le bot reprend la main
  quit
"""
from assistant.handoff import HandoffManager

hm = HandoffManager()

print(__doc__)
while True:
    try:
        cmd = input("agent > ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if not cmd:
        continue
    parts = cmd.split(maxsplit=2)
    action = parts[0].lower()

    if action == "quit":
        break
    elif action == "list":
        rows = hm.pending()
        if not rows:
            print("Aucun ticket ouvert.")
        for tid, uid, reason, created in rows:
            print(f"#{tid} [{created}] {uid} — {reason}")
    elif action == "view" and len(parts) > 1:
        esc_id = hm._open_id(parts[1])
        if not esc_id:
            print("Pas de ticket ouvert pour ce client.")
            continue
        for sender, body, at in hm.db.execute(
            "SELECT sender, body, at FROM handoff_messages WHERE escalation_id=? ORDER BY at",
            (esc_id,),
        ):
            print(f"[{at}] {sender}: {body}")
    elif action == "msg" and len(parts) > 2:
        hm.log_message(parts[1], "agent", parts[2])
        # En production : envoyer parts[2] au client via l'API WhatsApp du bot hôte
        print(f"-> envoyé à {parts[1]} : {parts[2]}")
    elif action == "close" and len(parts) > 1:
        hm.resume(parts[1])
        print(f"Ticket clôturé, le bot reprend la main sur {parts[1]}.")
    else:
        print("Commande inconnue. list | view <id> | msg <id> <texte> | close <id> | quit")
