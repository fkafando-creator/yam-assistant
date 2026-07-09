"""Exemple de branchement dans N'IMPORTE QUEL bot WhatsApp.

Le contrat est unique : assistant.reply(user_id, texte) -> texte.
Le bot hôte garde la main sur son routing ; il délègue à l'assistant
uniquement les messages "libres" (ni commande de menu, ni Flow).

--- Intégration yam-bot (app/bot.py) — 3 lignes ---

    from zama_assistant.assistant import ZamaAssistant   # ou copier le dossier assistant/
    ai = ZamaAssistant()

    # dans le handler de message texte, après le routing menu/OTP existant :
    else:
        send_whatsapp_text(wa_id, ai.reply(wa_id, text))

--- Webhook FastAPI standalone (démo sans yam-bot) ---
"""
import os

from fastapi import FastAPI, Request, Response

from assistant import ZamaAssistant

VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "zama-verify")

app = FastAPI(title="Yam Assistant — webhook WhatsApp démo")
ai = ZamaAssistant()


@app.get("/webhook")
async def verify(request: Request):
    params = request.query_params
    if params.get("hub.verify_token") == VERIFY_TOKEN:
        return Response(params.get("hub.challenge", ""))
    return Response(status_code=403)


@app.post("/webhook")
async def incoming(request: Request):
    payload = await request.json()
    try:
        msg = payload["entry"][0]["changes"][0]["value"]["messages"][0]
        wa_id, text = msg["from"], msg.get("text", {}).get("body", "")
    except (KeyError, IndexError):
        return {"status": "ignored"}

    answer = ai.reply(wa_id, text)
    if answer is None:  # agent humain en charge : ne rien envoyer
        return {"status": "human_handling"}
    # Envoi via l'API Meta : réutiliser la fonction send_message du bot hôte.
    # requests.post(f"https://graph.facebook.com/v21.0/{PHONE_ID}/messages", ...)
    print(f"[{wa_id}] {text!r} -> {answer!r}")
    return {"status": "ok"}
