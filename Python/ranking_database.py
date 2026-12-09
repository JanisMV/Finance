"""Chargement des métriques brutes et calcul du classement en mémoire."""
import pandas as pd
from db import get_connection
from scoring import add_global_score, DEFAULT_SCORE_WEIGHTS


def load_metrics(years_history=5, return_exclusions=False):
    """Calcule les métriques brutes; diagnostics accessibles sans casser l’API historique."""
    from metrics import generate_metrics
    result = generate_metrics(years_history=years_history, return_exclusions=return_exclusions)
    if return_exclusions:
        df, _, exclusions = result
        return df, exclusions
    df, _ = result
    return df


def create_global_ranking(weights: dict | None = None, years_history=5):
    """Calcule les métriques et scores en mémoire depuis les cours ajustés."""
    df = load_metrics(years_history=years_history)
    if df.empty: return df
    return add_global_score(df, weights if weights is not None else DEFAULT_SCORE_WEIGHTS)

def save_global_ranking(df):
    """Enregistre la compatibilité historique global_rankings via upsert (sans TRUNCATE)."""
    if df is None or df.empty: return
    from psycopg2.extras import execute_values
    required = ["Rank","Ticker","GlobalScore"]
    if not all(c in df for c in required): raise ValueError("Colonnes nécessaires absentes pour sauvegarder le classement.")
    pct = ["Sharpe_Pct","CAGR_Pct","Sortino_Pct","Calmar_Pct","Momentum3M_Pct","RiskScore_Pct"]
    rows = [(int(r["Rank"]),str(r["Ticker"]),float(r["GlobalScore"]) if pd.notna(r["GlobalScore"]) else None,*[float(r[c]) if c in r and pd.notna(r[c]) else None for c in pct]) for r in df.to_dict("records")]
    sql = "INSERT INTO global_rankings(rank,ticker,globalscore,sharpe_pct,cagr_pct,sortino_pct,calmar_pct,momentum3m_pct,riskscore_pct) VALUES %s ON CONFLICT(ticker) DO UPDATE SET rank=EXCLUDED.rank,globalscore=EXCLUDED.globalscore,sharpe_pct=EXCLUDED.sharpe_pct,cagr_pct=EXCLUDED.cagr_pct,sortino_pct=EXCLUDED.sortino_pct,calmar_pct=EXCLUDED.calmar_pct,momentum3m_pct=EXCLUDED.momentum3m_pct,riskscore_pct=EXCLUDED.riskscore_pct"
    with get_connection() as conn, conn.cursor() as cur: execute_values(cur, sql, rows)
