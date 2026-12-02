import pandas as pd
from functools import reduce
import warnings

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")


def create_global_ranking(metrics_dir="Metrics"):
    """
    Fusionne toutes les métriques et crée un classement global.

    Returns:
        merged (DataFrame)
        output_file (str)
    """

    files = {
        "Sharpe": f"{metrics_dir}/Sharpe.csv",
        "CAGR": f"{metrics_dir}/CAGR.csv",
        "Sortino": f"{metrics_dir}/Sortino.csv",
        "Calmar": f"{metrics_dir}/Calmar.csv",
        "Momentum3M": f"{metrics_dir}/Momentum3M.csv",
        "RiskScore": f"{metrics_dir}/RiskScore.csv"
    }

    dfs = []

    for metric, path in files.items():

        df = pd.read_csv(path)

        if "Ticker" not in df.columns:
            raise ValueError(f"Ticker manquant dans {path}")

        if metric not in df.columns:
            raise ValueError(f"Colonne {metric} introuvable dans {path}")

        df = df[["Ticker", metric]].copy()

        # RiskScore : plus petit = meilleur
        if metric == "RiskScore":

            df[f"{metric}_Pct"] = (
                df[metric]
                .rank(pct=True, ascending=False)
                * 100
            )

        # Toutes les autres : plus grand = meilleur
        else:

            df[f"{metric}_Pct"] = (
                df[metric]
                .rank(pct=True, ascending=True)
                * 100
            )

        dfs.append(df[["Ticker", f"{metric}_Pct"]])

    merged = reduce(
        lambda left, right: pd.merge(
            left,
            right,
            on="Ticker",
            how="inner"
        ),
        dfs
    )

    pct_cols = [
        c for c in merged.columns
        if c.endswith("_Pct")
    ]

    merged["GlobalScore"] = (
        merged[pct_cols]
        .mean(axis=1)
    )

    merged = merged.sort_values(
        "GlobalScore",
        ascending=False
    )

    merged = merged.reset_index(drop=True)

    merged["Rank"] = merged.index + 1

    merged = merged[
        ["Rank", "Ticker", "GlobalScore"] + pct_cols
    ]

    output_file = f"{metrics_dir}/Global_Ranking.csv"

    merged.to_csv(
        output_file,
        index=False
    )

    print(f"Classement sauvegardé : {output_file}")

    return merged, output_file