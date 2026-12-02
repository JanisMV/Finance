import pandas as pd

import correlation_maximizer as hrp
import metrics
from ranking_database import create_global_ranking, save_global_ranking
from users_database_manager import get_connection

DEFAULT_WEIGHTS = {
    "Sharpe": 1.0,
    "CAGR": 1.0,
    "Sortino": 1.0,
    "Calmar": 1.0,
    "Momentum3M": 1.0,
    "RiskScore": 1.0,
}


def load_stocks_from_db() -> pd.DataFrame:
    """Charge l'univers d'actions depuis la table SQL `stocks`."""
    with get_connection() as conn:
        return pd.read_sql(
            """
            SELECT ticker AS "YahooTicker",
                   name AS "Name",
                   country,
                   sector,
                   industry,
                   market_cap
            FROM stocks
            ORDER BY market_cap DESC NULLS LAST, ticker ASC;
            """,
            conn,
        )


def parse_uploaded_tickers(uploaded_file) -> list[str]:
    """Extrait la liste des tickers depuis un fichier CSV ou Excel."""
    name = uploaded_file.name.lower()
    if name.endswith(".csv"):
        df = pd.read_csv(uploaded_file)
    elif name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(uploaded_file)
    else:
        raise ValueError("Format non supporté (.csv, .xlsx, .xls).")

    ticker_cols = [c for c in df.columns if c.lower() in ("yahooticker", "ticker", "symbol")]
    if not ticker_cols:
        raise ValueError("Colonne requise : 'YahooTicker' ou 'ticker'.")

    col = ticker_cols[0]
    return [str(t).strip() for t in df[col].dropna() if str(t).strip()]


def run_metrics(
    tickers_filter: list[str] | None = None,
    risk_free_rate: float = 0.02,
    years_history: int | None = None,
    persist_to_db: bool = True,
):
    return metrics.generate_metrics(
        tickers_filter=tickers_filter,
        risk_free_rate=risk_free_rate,
        years_history=years_history,
        persist_to_db=persist_to_db,
    )


def run_global_ranking(weights: dict | None = None):
    merged = create_global_ranking()
    if merged.empty:
        return merged, None

    pct_cols = [
        "Sharpe_Pct",
        "CAGR_Pct",
        "Sortino_Pct",
        "Calmar_Pct",
        "Momentum3M_Pct",
        "RiskScore_Pct",
    ]

    if weights:
        weighted_sum = pd.Series(0.0, index=merged.index)
        total_weight = 0.0

        for col in pct_cols:
            if col not in merged.columns:
                continue
            metric_name = col.replace("_Pct", "")
            w = float(weights.get(metric_name, 1.0))
            weighted_sum = weighted_sum + merged[col].fillna(0.0) * w
            total_weight += w

        if total_weight > 0:
            merged["GlobalScore"] = weighted_sum / total_weight
            merged = (
                merged.sort_values("GlobalScore", ascending=False)
                .reset_index(drop=True)
            )
            merged["Rank"] = merged.index + 1

    save_global_ranking(merged)
    return merged, None


def run_hrp(x: int = 50, top_n: int = 300, years_history: int = 1):
    """Appelle hrp_selection directement sur les données SQL."""
    return hrp.hrp_selection(
        x=x,
        top_n=top_n,
        years_history=years_history,
    )