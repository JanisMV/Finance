import pandas as pd
import numpy as np
import yfinance as yf

from scipy.cluster.hierarchy import linkage, fcluster
from scipy.spatial.distance import squareform


def hrp_selection(
    ranking_file="Metrics/Global_Ranking.csv",
    output_file="Metrics/HRP_Selected.csv",
    x=50,
    top_n=300,
    years_history=1
):
    """
    Sélection HRP basée sur :
    - classement GlobalScore
    - diversification par corrélation

    Returns:
        selected (DataFrame)
        corr (DataFrame)
        cluster_map (DataFrame)
    """

    # =====================================================
    # CHARGEMENT DU RANKING
    # =====================================================

    ranking = pd.read_csv(ranking_file)

    score_col = "GlobalScore"
    ticker_col = "Ticker"

    ranking = (
        ranking
        .sort_values(score_col, ascending=False)
        .reset_index(drop=True)
    )

    candidates = ranking.head(
        min(top_n, len(ranking))
    ).copy()

    tickers = candidates[ticker_col].tolist()

    print(f"{len(tickers)} candidats retenus")

    # =====================================================
    # TELECHARGEMENT DES DONNEES
    # =====================================================

    prices = yf.download(
        tickers,
        period=f"{years_history}y",
        auto_adjust=True,
        progress=False
    )

    if isinstance(prices.columns, pd.MultiIndex):
        prices = prices["Close"]

    if isinstance(prices, pd.Series):
        prices = prices.to_frame()

    prices = prices.dropna(axis=1, how="all")

    valid_tickers = prices.columns.tolist()

    candidates = candidates[
        candidates[ticker_col].isin(valid_tickers)
    ].copy()

    print(f"{len(valid_tickers)} tickers avec historique valide")

    # =====================================================
    # RENDEMENTS
    # =====================================================

    returns = prices.pct_change(fill_method=None)

    min_obs = int(len(returns) * 0.8)

    returns = returns.dropna(
        axis=1,
        thresh=min_obs
    )

    returns = returns.dropna(how="all")

    # =====================================================
    # CORRELATIONS
    # =====================================================

    corr = returns.corr()

    corr = corr.fillna(0)

    corr = corr.clip(
        lower=-1,
        upper=1
    )

    # =====================================================
    # DISTANCE HRP
    # =====================================================

    distance = np.sqrt(
        np.maximum(
            0,
            2 * (1 - corr.to_numpy())
        )
    )

    distance = (distance + distance.T) / 2

    np.fill_diagonal(distance, 0)

    # =====================================================
    # CLUSTERING
    # =====================================================

    condensed_distance = squareform(
        distance,
        checks=False
    )

    linkage_matrix = linkage(
        condensed_distance,
        method="ward"
    )

    n_clusters = min(
        x * 2,
        len(corr.columns)
    )

    clusters = fcluster(
        linkage_matrix,
        t=n_clusters,
        criterion="maxclust"
    )

    cluster_map = pd.DataFrame({
        ticker_col: corr.columns,
        "Cluster": clusters
    })

    # =====================================================
    # MERGE
    # =====================================================

    candidates = candidates.merge(
        cluster_map,
        on=ticker_col,
        how="inner"
    )

    # =====================================================
    # MEILLEUR TITRE DE CHAQUE CLUSTER
    # =====================================================

    survivors = (
        candidates
        .sort_values(score_col, ascending=False)
        .groupby("Cluster")
        .head(1)
    )

    print(
        f"{len(survivors)} survivants après clustering"
    )

    # =====================================================
    # SELECTION FINALE
    # =====================================================

    selected = (
        survivors
        .sort_values(score_col, ascending=False)
        .head(x)
    )

    if len(selected) < x:

        missing = x - len(selected)

        remaining = (
            candidates[
                ~candidates[ticker_col].isin(
                    selected[ticker_col]
                )
            ]
            .sort_values(
                score_col,
                ascending=False
            )
        )

        selected = pd.concat(
            [
                selected,
                remaining.head(missing)
            ],
            ignore_index=True
        )

    selected = (
        selected
        .sort_values(score_col, ascending=False)
        .head(x)
    )

    # =====================================================
    # SAUVEGARDE
    # =====================================================

    selected.to_csv(
        output_file,
        index=False
    )

    print(f"\nSauvegardé dans : {output_file}")

    return selected, corr, cluster_map