import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from users_database_manager import get_connection


def _load_ranking_and_prices(top_n: int, years_history: int):
    """Charge le classement depuis `global_rankings` et l'historique depuis `stock_prices`."""
    with get_connection() as conn:
        ranking = pd.read_sql(
            """
            SELECT gr.rank,
                   gr.ticker,
                   COALESCE(s.name, gr.ticker) AS name,
                   gr.globalscore
            FROM global_rankings gr
            LEFT JOIN stocks s ON s.ticker = gr.ticker
            ORDER BY gr.globalscore DESC NULLS LAST, gr.rank ASC NULLS LAST;
            """,
            conn,
        )

        if ranking.empty:
            return ranking, pd.DataFrame()

        candidates = ranking.head(min(int(top_n), len(ranking))).copy()
        tickers = candidates["ticker"].dropna().astype(str).tolist()
        if not tickers:
            return candidates, pd.DataFrame()

        prices_long = pd.read_sql(
            """
            SELECT ticker, date, close
            FROM stock_prices
            WHERE ticker = ANY(%s)
              AND close IS NOT NULL
              AND date >= (CURRENT_DATE - (%s * INTERVAL '1 year'))
            ORDER BY date ASC;
            """,
            conn,
            params=(tickers, max(1, int(years_history))),
        )

    if prices_long.empty:
        return candidates, pd.DataFrame()

    prices_long["date"] = pd.to_datetime(prices_long["date"])
    prices_long["close"] = pd.to_numeric(prices_long["close"], errors="coerce")
    prices_long = prices_long.dropna(subset=["close"])

    prices = prices_long.pivot(index="date", columns="ticker", values="close").sort_index()
    return candidates, prices


def hrp_selection(
    x: int = 50,
    top_n: int = 300,
    years_history: int = 1,
):
    """
    Sélection HRP basée sur `global_rankings` et `stock_prices` en SQL.

    Returns:
        selected (DataFrame)
        corr (DataFrame)
        cluster_map (DataFrame)
    """
    score_col = "globalscore"
    ticker_col = "ticker"

    candidates, prices = _load_ranking_and_prices(
        top_n=top_n,
        years_history=years_history,
    )

    if candidates.empty or prices.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    prices = prices.dropna(axis=1, how="all")
    valid_tickers = prices.columns.tolist()
    candidates = candidates[candidates[ticker_col].isin(valid_tickers)].copy()

    if len(valid_tickers) < 2:
        selected = candidates.sort_values(score_col, ascending=False).head(x).reset_index(drop=True)
        return selected, pd.DataFrame(), pd.DataFrame()

    returns = prices.pct_change(fill_method=None)
    min_obs = max(2, int(len(returns) * 0.8))
    returns = returns.dropna(axis=1, thresh=min_obs).dropna(how="all")

    if returns.shape[1] < 2:
        selected = candidates.sort_values(score_col, ascending=False).head(x).reset_index(drop=True)
        return selected, pd.DataFrame(), pd.DataFrame()

    corr = returns.corr().fillna(0.0).clip(lower=-1.0, upper=1.0)

    distance = np.sqrt(np.maximum(0.0, 2.0 * (1.0 - corr.to_numpy())))
    distance = (distance + distance.T) / 2.0
    np.fill_diagonal(distance, 0.0)

    condensed_distance = squareform(distance, checks=False)
    linkage_matrix = linkage(condensed_distance, method="ward")

    n_clusters = min(int(x) * 2, len(corr.columns))
    clusters = fcluster(linkage_matrix, t=n_clusters, criterion="maxclust")

    cluster_map = pd.DataFrame({
        ticker_col: corr.columns,
        "Cluster": clusters,
    })

    candidates = candidates.merge(cluster_map, on=ticker_col, how="inner")

    survivors = (
        candidates.sort_values(score_col, ascending=False)
        .groupby("Cluster")
        .head(1)
    )

    selected = survivors.sort_values(score_col, ascending=False).head(x)

    if len(selected) < x:
        missing = x - len(selected)
        remaining = candidates[
            ~candidates[ticker_col].isin(selected[ticker_col])
        ].sort_values(score_col, ascending=False)
        selected = pd.concat([selected, remaining.head(missing)], ignore_index=True)

    selected = (
        selected.sort_values(score_col, ascending=False)
        .head(x)
        .reset_index(drop=True)
    )

    return selected, corr, cluster_map