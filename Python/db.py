"""Accès PostgreSQL avec fermeture garantie des connexions."""
from __future__ import annotations
from contextlib import contextmanager
import os


def _configuration() -> dict:
    """Lit DATABASE_URL ou les paramètres PostgreSQL de l'environnement/Streamlit."""
    url = os.getenv("DATABASE_URL")
    if url:
        return {"dsn": url}
    cfg = {k: os.getenv(f"DB_{k.upper()}") for k in ("host", "dbname", "user", "password", "port")}
    try:
        import streamlit as st
        pg = st.secrets.get("postgres", {})
        for key in cfg:
            cfg[key] = cfg[key] or pg.get(key)
        if not cfg["password"] and st.secrets.get("DATABASE_URL"):
            return {"dsn": st.secrets["DATABASE_URL"]}
    except Exception:
        pass
    missing = [k for k, v in cfg.items() if not v]
    if missing:
        raise RuntimeError("Configuration PostgreSQL manquante : renseignez DATABASE_URL ou DB_HOST, DB_DBNAME, DB_USER, DB_PASSWORD et DB_PORT (voir .env.example).")
    return cfg


@contextmanager
def get_connection():
    """Ouvre une connexion, valide ou annule la transaction et ferme toujours."""
    try:
        import psycopg2
    except ImportError as exc:
        raise RuntimeError("psycopg2 est requis pour accéder à PostgreSQL.") from exc
    conn = psycopg2.connect(**_configuration())
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
