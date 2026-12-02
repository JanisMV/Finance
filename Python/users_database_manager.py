import streamlit as st
import psycopg2
import bcrypt


DB_CONFIG = {
    "host": "aws-1-eu-west-1.pooler.supabase.com",
    "database": "postgres",
    "user": "postgres.hgdhkvpaksiinpcgvakf",
    "password": "evbYwdacAy3fn05z",
    "port": "6543"
}


def get_connection():

    try:

        conn = psycopg2.connect(**DB_CONFIG)

        return conn

    except Exception as e:

        print("Erreur PostgreSQL :", e)

        return None


def register_user(username, email, password):

    conn = get_connection()

    if conn is None:
        return False, "Connexion à la base impossible."

    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT id
        FROM users
        WHERE username = %s
           OR email = %s
        """,
        (
            username,
            email
        )
    )

    existing = cursor.fetchone()

    if existing:

        cursor.close()
        conn.close()

        return False, "Nom d'utilisateur ou email déjà utilisé."

    password_hash = bcrypt.hashpw(
        password.encode(),
        bcrypt.gensalt()
    ).decode()

    cursor.execute(
        """
        INSERT INTO users (
            username,
            email,
            password_hash
        )
        VALUES (%s, %s, %s)
        """,
        (
            username,
            email,
            password_hash
        )
    )

    conn.commit()

    cursor.close()
    conn.close()

    return True, "Compte créé avec succès."


def login_user(username, password):

    conn = get_connection()

    if conn is None:
        return False, None

    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT id, password_hash
        FROM users
        WHERE username = %s
        """,
        (username,)
    )

    row = cursor.fetchone()

    if row is None:

        cursor.close()
        conn.close()

        return False, None

    user_id = row[0]
    password_hash = row[1]

    is_valid = bcrypt.checkpw(
        password.encode(),
        password_hash.encode()
    )

    if is_valid:

        cursor.execute(
            """
            UPDATE users
            SET last_login = CURRENT_TIMESTAMP
            WHERE id = %s
            """,
            (user_id,)
        )

        conn.commit()

    cursor.close()
    conn.close()

    return is_valid, user_id


def user_interface():

    if "logged_in" not in st.session_state:
        st.session_state.logged_in = False

    if "username" not in st.session_state:
        st.session_state.username = None

    if "user_id" not in st.session_state:
        st.session_state.user_id = None

    if st.session_state.logged_in:

        st.success(
            f"Connecté en tant que {st.session_state.username}"
        )

        if st.button("Déconnexion"):

            st.session_state.logged_in = False
            st.session_state.username = None
            st.session_state.user_id = None

            st.rerun()

        return True

    mode = st.radio(
        "Choisir",
        [
            "Connexion",
            "Inscription"
        ],
        horizontal=True
    )

    username = st.text_input(
        "Nom d'utilisateur"
    )

    if mode == "Inscription":

        email = st.text_input(
            "Email"
        )

    password = st.text_input(
        "Mot de passe",
        type="password"
    )

    if mode == "Inscription":

        if st.button("Créer un compte"):

            if len(username) < 3:

                st.error(
                    "Nom d'utilisateur trop court."
                )

            elif len(password) < 6:

                st.error(
                    "Mot de passe trop court."
                )

            elif "@" not in email:

                st.error(
                    "Email invalide."
                )

            else:

                success, msg = register_user(
                    username,
                    email,
                    password
                )

                if success:

                    st.success(msg)

                else:

                    st.error(msg)

    else:

        if st.button("Se connecter"):

            success, user_id = login_user(
                username,
                password
            )

            if success:

                st.session_state.logged_in = True
                st.session_state.username = username
                st.session_state.user_id = user_id

                st.rerun()

            else:

                st.error(
                    "Identifiants incorrects."
                )

    return False