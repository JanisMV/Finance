from users_database_manager import get_connection

import pandas as pd



def load_metrics():

    with get_connection() as conn:

        df = pd.read_sql("""
            SELECT *
            FROM stock_metrics
        """, conn)

    return df

def save_metrics(df):

    with get_connection() as conn:

        with conn.cursor() as cur:

            for _, row in df.iterrows():

                cur.execute("""
                    INSERT INTO stock_metrics (
                        ticker,
                        name,

                        cagr,
                        volatility,

                        sharpe,
                        sortino,
                        calmar,
                        maxdrawdown,

                        momentum3m,
                        momentum6m,
                        momentum12m,

                        rsi,
                        mm200abs,

                        riskscore,

                        updated_at
                    )
                    VALUES (
                        %s,%s,
                        %s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,
                        %s,%s,
                        %s,
                        NOW()
                    )

                    ON CONFLICT (ticker)

                    DO UPDATE SET

                        name = EXCLUDED.name,

                        cagr = EXCLUDED.cagr,
                        volatility = EXCLUDED.volatility,

                        sharpe = EXCLUDED.sharpe,
                        sortino = EXCLUDED.sortino,
                        calmar = EXCLUDED.calmar,

                        maxdrawdown = EXCLUDED.maxdrawdown,

                        momentum3m = EXCLUDED.momentum3m,
                        momentum6m = EXCLUDED.momentum6m,
                        momentum12m = EXCLUDED.momentum12m,

                        rsi = EXCLUDED.rsi,
                        mm200abs = EXCLUDED.mm200abs,

                        riskscore = EXCLUDED.riskscore,

                        updated_at = NOW()
                """,

                (
                    row["Ticker"],
                    row["Name"],

                    row["CAGR"],
                    row["Volatility"],

                    row["Sharpe"],
                    row["Sortino"],
                    row["Calmar"],
                    row["MaxDrawdown"],

                    row["Momentum3M"],
                    row["Momentum6M"],
                    row["Momentum12M"],

                    row["RSI"],
                    row["MM200Abs"],

                    row["RiskScore"]
                ))

        conn.commit()