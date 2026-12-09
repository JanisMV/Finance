"""Accès différé au fichier univers stocké dans Supabase Storage."""
import os
import io
import pandas as pd


def _client():
    """Construit le client à partir des secrets applicatifs sans valeurs codées."""
    try:
        import streamlit as st
        url=os.getenv("SUPABASE_URL") or st.secrets.get("SUPABASE_URL")
        key=os.getenv("SUPABASE_KEY") or st.secrets.get("SUPABASE_KEY")
    except Exception:
        url,key=os.getenv("SUPABASE_URL"),os.getenv("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("Secrets Supabase manquants : renseignez SUPABASE_URL et SUPABASE_KEY (voir exemples de configuration).")
    from supabase import create_client
    return create_client(url,key)


def load_europe_stocks():
    """Télécharge et lit la liste européenne depuis Supabase Storage."""
    raw=_client().storage.from_("StockBase").download("europe_stocks.csv")
    return pd.read_csv(
        io.BytesIO(raw),
        sep=None,
        engine="python",
        encoding="utf-8-sig",
    )

def save_temp_europe_stocks():
    """Écrit une copie temporaire locale et retourne son chemin et son DataFrame."""
    import tempfile
    df=load_europe_stocks(); f=tempfile.NamedTemporaryFile(suffix=".csv",delete=False); df.to_csv(f.name,index=False)
    return f.name,df
