import os
import tempfile
import pandas as pd

import metrics
import ranking as rankings
import correlation_maximizer as hrp

DEFAULT_WEIGHTS = {
    "Sharpe": 1.0,
    "CAGR": 1.0,
    "Sortino": 1.0,
    "Calmar": 1.0,
    "Momentum3M": 1.0,
    "RiskScore": 1.0,
}


def resolve_stock_file(uploaded_file=None, default_csv_path="europe_stocks.csv") -> tuple[str, pd.DataFrame]:
    """Retourne le chemin du CSV à passer à metrics.generate_metrics() et son aperçu."""
    if uploaded_file is not None:
        name = uploaded_file.name.lower()
        if name.endswith(".csv"):
            df = pd.read_csv(uploaded_file)
        elif name.endswith((".xlsx", ".xls")):
            df = pd.read_excel(uploaded_file)
        else:
            raise ValueError("Format non supporté (.csv, .xlsx, .xls).")

        if not {"YahooTicker", "Name"}.issubset(df.columns):
            raise ValueError("Colonnes requises : 'YahooTicker' et 'Name'.")

        tmp_path = os.path.join(tempfile.gettempdir(), "rpo_uploaded_stocks.csv")
        df.to_csv(tmp_path, index=False)
        return tmp_path, df

    if not os.path.exists(default_csv_path):
        raise FileNotFoundError(f"Fichier introuvable : {default_csv_path}")

    return default_csv_path, pd.read_csv(default_csv_path)


def run_metrics(stock_file: str, data_folder: str = "Stocks Data", metrics_folder: str = "Metrics", risk_free_rate: float = 0.02):
    """Appelle directement metrics.generate_metrics()."""
    return metrics.generate_metrics(
        data_folder=data_folder,
        metrics_folder=metrics_folder,
        stock_file=stock_file,
        risk_free_rate=risk_free_rate,
    )


def run_global_ranking(metrics_dir: str = "Metrics", weights: dict[str, float] | None = None):
    """Appelle rankings.create_global_ranking() puis applique les pondérations si fournies."""
    merged, output_file = rankings.create_global_ranking(metrics_dir=metrics_dir)

    if weights:
        pct_cols = [c for c in merged.columns if c.endswith("_Pct")]
        total_w = sum(max(0.0, float(weights.get(c.replace("_Pct", ""), 1.0))) for c in pct_cols)
        if total_w > 0:
            merged["GlobalScore"] = sum(
                merged[c] * max(0.0, float(weights.get(c.replace("_Pct", ""), 1.0)))
                for c in pct_cols
            ) / total_w
            merged = merged.sort_values("GlobalScore", ascending=False).reset_index(drop=True)
            merged["Rank"] = merged.index + 1
            merged.to_csv(output_file, index=False)

    return merged, output_file


def run_hrp(ranking_file: str = "Metrics/Global_Ranking.csv", output_file: str = "Metrics/HRP_Selected.csv", x: int = 50, top_n: int = 300, years_history: int = 1):
    """Appelle directement hrp.hrp_selection()."""
    return hrp.hrp_selection(
        ranking_file=ranking_file,
        output_file=output_file,
        x=x,
        top_n=top_n,
        years_history=years_history,
    )