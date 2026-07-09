"""Chat client Yam — interface web (démo direction).

python -m streamlit run chat_web.py
"""
import streamlit as st

from assistant import ZamaAssistant
from assistant.handoff import HandoffManager

USER_ID = "22670000001"  # client démo (seed_demo.py)

st.set_page_config(page_title="Yam Assistant", page_icon="💬", layout="centered")
st.markdown(
    """<style>
    .stApp { background: #FDF8F0; }
    h1 { color: #5C3D2E; }
    [data-testid="stChatMessage"] { background: #FFFFFF; border-radius: 12px;
        border: 1px solid #F5DEB3; }
    </style>""",
    unsafe_allow_html=True,
)
st.title("💬 Yam Assistant")


@st.cache_resource
def get_assistant():
    return ZamaAssistant()


bot = get_assistant()
hm = HandoffManager()

if "messages" not in st.session_state:
    st.session_state.messages = [
        ("assistant", "Bonjour 👋 Je suis Yam Assistant. Comment puis-je vous aider ?")
    ]
    st.session_state.last_agent_id = 0

STATE_LABELS = {
    "bot": "🟢 Assistant IA",
    "waiting": "🟡 En attente d'un agent — l'assistant continue de vous répondre",
    "human": "🔵 Agent ZamaPay en ligne — vous parlez à un humain",
}


def pull_agent_replies():
    for msg_id, body, _at in hm.agent_replies(USER_ID, st.session_state.last_agent_id):
        st.session_state.messages.append(("agent", body))
        st.session_state.last_agent_id = msg_id


@st.fragment(run_every="3s")
def live_zone():
    """Statut + messages : se rafraîchit seul toutes les 3 s."""
    pull_agent_replies()
    st.caption(STATE_LABELS[hm.state(USER_ID)])
    for role, text in st.session_state.messages:
        avatar = {"user": "🙂", "assistant": "🤖", "agent": "🧑🏾‍💼"}[role]
        with st.chat_message("user" if role == "user" else "assistant", avatar=avatar):
            if role == "agent":
                st.markdown(f"**Agent ZamaPay**\n\n{text}")
            else:
                st.markdown(text)


live_zone()

if prompt := st.chat_input("Écrivez votre message..."):
    st.session_state.messages.append(("user", prompt))
    answer = bot.reply(USER_ID, prompt)
    if answer is not None:  # None = agent en charge, le bot se tait
        st.session_state.messages.append(("assistant", answer))
    st.rerun()
