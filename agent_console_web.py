"""Console agent ZamaPay — interface web (démo direction).

python -m streamlit run agent_console_web.py --server.port 8502
"""
import streamlit as st

from assistant.handoff import HandoffManager

st.set_page_config(page_title="Console Agent ZamaPay", page_icon="🧑🏾‍💼", layout="wide")
st.markdown(
    "<style>.stApp{background:#FDF8F0} h1,h2,h3{color:#5C3D2E}</style>",
    unsafe_allow_html=True,
)
st.title("🧑🏾‍💼 Console Agent — Yam Assistant")

hm = HandoffManager()
tickets = hm.pending()

with st.sidebar:
    st.header("Tickets ouverts")
    if st.button("🔄 Actualiser"):
        st.rerun()
    if not tickets:
        st.success("Aucun ticket en attente ✅")
        st.stop()
    labels = {f"#{t[0]} — {t[1]}": t for t in tickets}
    choice = st.radio("Sélectionner", list(labels))

ticket_id, user_id, reason, created = labels[choice]
taken = hm.agent_active(user_id)

st.subheader(f"Ticket n°{ticket_id} — client {user_id}")
st.caption(f"Ouvert le {created} — motif : {reason}")

if taken:
    st.info("🔵 Vous êtes en charge — le bot est muet, le client ne parle qu'à vous.")
else:
    st.warning("🟡 En attente — le bot continue de répondre au client.")
    if st.button("🙋 Prendre en charge (le bot se tait)", type="primary"):
        hm.take_over(user_id)
        st.rerun()


@st.fragment(run_every="3s")
def conversation():
    for sender, body, at in hm.db.execute(
        "SELECT sender, body, at FROM handoff_messages WHERE escalation_id=? ORDER BY id",
        (ticket_id,),
    ):
        avatar = "🙂" if sender == "client" else "🧑🏾‍💼"
        with st.chat_message("user" if sender == "client" else "assistant", avatar=avatar):
            st.markdown(f"**{sender}** · {at}\n\n{body}")


conversation()

if reply := st.chat_input("Répondre au client... (le premier message vous met en charge)"):
    hm.log_message(user_id, "agent", reply)
    # En production : envoi au client via l'API WhatsApp du bot hôte
    st.rerun()

if taken and st.button("✅ Clôturer le ticket (le bot reprend la main)"):
    hm.resume(user_id)
    st.rerun()
