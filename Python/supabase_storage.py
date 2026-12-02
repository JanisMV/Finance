from supabase import create_client
import pandas as pd
import io
import streamlit as st

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

supabase = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)


def load_europe_stocks():
    data = (
        supabase.storage
        .from_("StockBase")
        .download("europe_stocks.csv")
    )

    return pd.read_csv(io.BytesIO(data))


def save_temp_europe_stocks():
    import tempfile

    df = load_europe_stocks()

    tmp_file = tempfile.NamedTemporaryFile(
        suffix=".csv",
        delete=False
    )

    df.to_csv(
        tmp_file.name,
        index=False
    )

    return tmp_file.name, df