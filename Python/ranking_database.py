import pandas as pd

from users_database_manager import get_connection

def load_metrics():

    with get_connection() as conn:

        return pd.read_sql("""

            SELECT
                ticker,
                sharpe,
                cagr,
                sortino,
                calmar,
                momentum3m,
                riskscore

            FROM stock_metrics

        """, conn)

def create_global_ranking():

    df = load_metrics()

    df["Sharpe_Pct"] = (
        df["sharpe"]
        .rank(pct=True)
        * 100
    )

    df["CAGR_Pct"] = (
        df["cagr"]
        .rank(pct=True)
        * 100
    )

    df["Sortino_Pct"] = (
        df["sortino"]
        .rank(pct=True)
        * 100
    )

    df["Calmar_Pct"] = (
        df["calmar"]
        .rank(pct=True)
        * 100
    )

    df["Momentum3M_Pct"] = (
        df["momentum3m"]
        .rank(pct=True)
        * 100
    )

    # plus petit = meilleur
    df["RiskScore_Pct"] = (
        df["riskscore"]
        .rank(
            pct=True,
            ascending=False
        )
        * 100
    )

    pct_cols = [

        "Sharpe_Pct",
        "CAGR_Pct",
        "Sortino_Pct",
        "Calmar_Pct",
        "Momentum3M_Pct",
        "RiskScore_Pct"

    ]

    df["GlobalScore"] = (
        df[pct_cols]
        .mean(axis=1)
    )

    df = (
        df
        .sort_values(
            "GlobalScore",
            ascending=False
        )
        .reset_index(drop=True)
    )

    df["Rank"] = df.index + 1

    return df


def save_global_ranking(df):

    with get_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                "TRUNCATE TABLE global_rankings"
            )

            for _, row in df.iterrows():

                cur.execute("""

                    INSERT INTO global_rankings (

                        rank,
                        ticker,

                        globalscore,

                        sharpe_pct,
                        cagr_pct,
                        sortino_pct,
                        calmar_pct,
                        momentum3m_pct,
                        riskscore_pct

                    )

                    VALUES (

                        %s,%s,
                        %s,
                        %s,%s,%s,%s,%s,%s

                    )

                """,

                (

                    int(row["Rank"]),
                    row["ticker"],

                    float(row["GlobalScore"]),

                    float(row["Sharpe_Pct"]),
                    float(row["CAGR_Pct"]),
                    float(row["Sortino_Pct"]),
                    float(row["Calmar_Pct"]),
                    float(row["Momentum3M_Pct"]),
                    float(row["RiskScore_Pct"])

                ))

        conn.commit()