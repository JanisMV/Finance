"""Gestion des comptes utilisateurs et interface Streamlit."""
import streamlit as st
import bcrypt
from db import get_connection


def register_user(username, email, password):
    """Crée un compte avec mot de passe haché."""
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE username=%s OR email=%s", (username, email))
            if cur.fetchone():
                return False, "Nom d'utilisateur ou email déjà utilisé."
            cur.execute("INSERT INTO users (username,email,password_hash) VALUES (%s,%s,%s)", (username,email,password_hash))
    return True, "Compte créé avec succès."


def login_user(username, password):
    """Authentifie un utilisateur et met à jour sa dernière connexion."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id,password_hash FROM users WHERE username=%s", (username,))
            row = cur.fetchone()
            if not row or not bcrypt.checkpw(password.encode(), row[1].encode()):
                return False, None
            cur.execute("UPDATE users SET last_login=CURRENT_TIMESTAMP WHERE id=%s", (row[0],))
    return True, row[0]


def user_interface():
    """Affiche le formulaire de connexion et d'inscription."""
    st.session_state.setdefault("logged_in", False)
    st.session_state.setdefault("username", None)
    st.session_state.setdefault("user_id", None)
    if st.session_state.logged_in:
        st.success(f"Connecté en tant que {st.session_state.username}")
        if st.button("Déconnexion"):
            st.session_state.logged_in = False
            st.session_state.username = st.session_state.user_id = None
            st.rerun()
        return True
    mode = st.radio("Choisir", ["Connexion", "Inscription"], horizontal=True)
    username = st.text_input("Nom d'utilisateur")
    email = st.text_input("Email") if mode == "Inscription" else None
    password = st.text_input("Mot de passe", type="password")
    if st.button("Créer un compte" if mode == "Inscription" else "Se connecter"):
        try:
            if mode == "Inscription":
                if len(username) < 3 or len(password) < 6 or "@" not in email:
                    st.error("Vérifiez le nom (3 caractères), le mot de passe (6 caractères) et l'email.")
                else:
                    ok, msg = register_user(username, email, password)
                    (st.success if ok else st.error)(msg)
            else:
                ok, user_id = login_user(username, password)
                if ok:
                    st.session_state.logged_in, st.session_state.username, st.session_state.user_id = True, username, user_id
                    st.rerun()
                st.error("Identifiants incorrects.")
        except Exception as exc:
            st.error(f"Connexion impossible : {exc}")
    return False
