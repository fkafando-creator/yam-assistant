"""Test en terminal : python cli.py"""
from assistant import ZamaAssistant


USER_ID = "22670000001"  # client démo (voir seed_demo.py)


def main():
    bot = ZamaAssistant()
    print("Yam Assistant — test terminal ('quit' pour sortir, 'reset' pour effacer)")
    print(f"Connecté comme {USER_ID} — lancez seed_demo.py pour la personnalisation\n")
    while True:
        msg = input("Vous > ").strip()
        if msg.lower() in ("quit", "exit"):
            break
        if msg.lower() == "reset":
            bot.reset(USER_ID)
            print("Historique effacé.\n")
            continue
        answer = bot.reply(USER_ID, msg)
        print(f"Yam  > {answer}\n" if answer is not None
              else "(agent humain en charge — le bot est muet)\n")


if __name__ == "__main__":
    main()
