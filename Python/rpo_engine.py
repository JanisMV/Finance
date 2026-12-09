"""Orchestration des chargements, métriques, classements et sélection par clusters."""
import pandas as pd
import correlation_maximizer as hrp
import metrics
from ranking_database import create_global_ranking,save_global_ranking
from scoring import DEFAULT_SCORE_WEIGHTS,normalize_weights
from db import get_connection


def load_stocks_from_db():
    """Charge l'univers de titres SQL."""
    with get_connection() as conn:return pd.read_sql('SELECT ticker AS "YahooTicker",name AS "Name",country,sector,industry,market_cap FROM stocks ORDER BY market_cap DESC NULLS LAST,ticker ASC',conn)

def run_metrics(tickers_filter=None,risk_free_rate=.02,years_history=5,return_exclusions=False):
    """Calcule métriques; optionnellement retourne aussi les diagnostics d’exclusion."""
    return metrics.generate_metrics(tickers_filter,risk_free_rate,years_history,return_exclusions=return_exclusions)

def run_global_ranking(weights=None):
    weights=normalize_weights(weights)
    merged=create_global_ranking(weights)
    if merged.empty:return merged,None
    save_global_ranking(merged)
    return merged,None

def run_hrp(x=50,top_n=300,years_history=3):
    return hrp.hrp_selection(x,top_n,years_history)