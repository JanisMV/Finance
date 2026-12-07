"""Cache Parquet de la matrice des cours ajustés avec validation légère de fraîcheur."""
from __future__ import annotations
import os
from pathlib import Path
import pandas as pd
from db import get_connection
from metrics import DEFAULT_WINDOW_YEARS

SNAPSHOT_PATH=Path(os.getenv("PRICE_SNAPSHOT_PATH",Path(__file__).with_name("prices_5y.parquet")))


def _version():
    """Retourne un marqueur de volume/date pour invalider le snapshot."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT max(date),count(*) FROM stock_prices WHERE COALESCE(adj_close,close) IS NOT NULL")
        return cur.fetchone()


def load_price_matrix(years_history=DEFAULT_WINDOW_YEARS, refresh=False):
    """Retourne dates x tickers en cours ajustés; fallback SQL si Parquet indisponible."""
    version=_version(); meta=SNAPSHOT_PATH.with_suffix(".parquet.meta")
    if not refresh and SNAPSHOT_PATH.exists() and meta.exists():
        try:
            if meta.read_text()==repr((version,years_history)):
                return pd.read_parquet(SNAPSHOT_PATH)
        except Exception:
            pass
    with get_connection() as conn:
        frame=pd.read_sql("SELECT ticker,date,COALESCE(adj_close,close) AS price FROM stock_prices WHERE COALESCE(adj_close,close) IS NOT NULL AND date >= CURRENT_DATE - (%s * INTERVAL '1 year') ORDER BY date,ticker",conn,params=(int(years_history),))
    if frame.empty:return pd.DataFrame()
    matrix=frame.pivot(index="date",columns="ticker",values="price").sort_index()
    try:
        SNAPSHOT_PATH.parent.mkdir(parents=True,exist_ok=True)
        matrix.to_parquet(SNAPSHOT_PATH)
        meta.write_text(repr((version,years_history)))
    except (ImportError,ModuleNotFoundError,ValueError,OSError):
        # Parquet dépend pyarrow/fastparquet; l'appelant reçoit les données SQL de toute façon.
        pass
    return matrix
