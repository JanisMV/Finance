"""Chargement des métriques brutes et calcul du classement en mémoire."""
import pandas as pd
from db import get_connection
from scoring import add_global_score, DEFAULT_SCORE_WEIGHTS


def load_metrics():
    """Charge les champs métriques sans dépendre des colonnes de score historiques."""
    with get_connection() as conn:
        return pd.read_sql("SELECT m.ticker,m.name,m.cagr,m.volatility,m.sharpe,m.sortino,m.calmar,m.maxdrawdown,m.momentum3m,m.momentum6m,m.momentum12m AS momentum12_1,m.rsi,m.mm200distance,m.mm200slope,m.downsidevolatility,m.cvar95,s.trailing_pe,s.enterprise_to_ebitda,s.return_on_equity,s.profit_margin,s.total_debt,s.total_cash,s.ebitda FROM stock_metrics m JOIN stocks s ON s.ticker=m.ticker", conn)


def create_global_ranking(weights: dict | None = None):
    """Valide explicitement les poids et recalcule les scores sur les données chargées."""
    df = load_metrics()
    if df.empty: return df
    df["netdebttoebitda"] = pd.to_numeric(df["total_debt"], errors="coerce").sub(pd.to_numeric(df["total_cash"], errors="coerce")).div(pd.to_numeric(df["ebitda"], errors="coerce").where(pd.to_numeric(df["ebitda"], errors="coerce") > 0))
    df.loc[pd.to_numeric(df["ebitda"], errors="coerce") <= 0, "netdebttoebitda"] = float("nan")
    rename = {"ticker":"Ticker","name":"Name","cagr":"CAGR","volatility":"Volatility","sharpe":"Sharpe","sortino":"Sortino","calmar":"Calmar","maxdrawdown":"MaxDrawdown","momentum3m":"Momentum3M","momentum6m":"Momentum6M","momentum12_1":"Momentum12_1","rsi":"RSI","mm200distance":"MM200Distance","mm200slope":"MM200Slope","downsidevolatility":"DownsideVolatility","cvar95":"CVaR95","trailing_pe":"TrailingPE","enterprise_to_ebitda":"EnterpriseToEbitda","return_on_equity":"ReturnOnEquity","profit_margin":"ProfitMargin","total_debt":"TotalDebt","total_cash":"TotalCash","ebitda":"EBITDA","netdebttoebitda":"NetDebtToEbitda"}
    return add_global_score(df.rename(columns=rename), weights if weights is not None else DEFAULT_SCORE_WEIGHTS)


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
