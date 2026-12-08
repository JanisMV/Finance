"""Persistance des seules métriques brutes (les scores sont calculés à la volée)."""
import pandas as pd
from db import get_connection


def load_metrics():
    """Charge les métriques brutes."""
    with get_connection() as conn:
        return pd.read_sql("SELECT * FROM stock_metrics", conn)


def save_metrics(df: pd.DataFrame):
    """Insère ou met à jour les métriques brutes, sans scores dérivés."""
    if df is None or df.empty: return
    source_columns = ["Ticker","Name","CAGR","Volatility","Sharpe","Sortino","Calmar","MaxDrawdown","Momentum3M","Momentum6M","Momentum12_1","RSI","MM200Distance","MM200Slope","DownsideVolatility","CVaR95"]
    # Le nom SQL historique momentum12m est conservé; les nouveaux calculs l’alimentent sous Momentum12_1.
    db_cols = ["ticker","name","cagr","volatility","sharpe","sortino","calmar","maxdrawdown","momentum3m","momentum6m","momentum12m","rsi","mm200distance","mm200slope","downsidevolatility","cvar95"]
    rows = [tuple(None if c not in r or pd.isna(r[c]) else float(r[c]) if c not in ("Ticker", "Name") else r[c] for c in source_columns) for r in df.to_dict("records")]
    updates = ",".join(f"{c}=EXCLUDED.{c}" for c in db_cols if c != "ticker") + ",updated_at=NOW()"
    sql = f"INSERT INTO stock_metrics ({','.join(db_cols)},updated_at) VALUES %s ON CONFLICT(ticker) DO UPDATE SET {updates}"
    template = "(" + ",".join(["%s"] * len(source_columns)) + ",NOW())"
    from psycopg2.extras import execute_values
    with get_connection() as conn, conn.cursor() as cur:
        execute_values(cur, sql, rows, template=template)
