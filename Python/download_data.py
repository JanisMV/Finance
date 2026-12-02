import warnings
import pandas as pd
import yfinance as yf
from psycopg2.extras import execute_values

from users_database_manager import get_connection
from supabase_storage import load_europe_stocks

warnings.filterwarnings("ignore")


def clear_tables():
    """Vide completement stock_prices et stocks avant reecriture."""
    print("Vidage des tables stock_prices et stocks...")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE stock_prices, stocks;")
        conn.commit()
    print("Tables videes.")


def save_all_prices(rows):
    if not rows:
        return

    print(f"Insertion SQL : {len(rows):,} lignes")

    with get_connection() as conn:
        with conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO stock_prices (
                    ticker,
                    date,
                    open,
                    high,
                    low,
                    close,
                    volume
                )
                VALUES %s
                ON CONFLICT (ticker, date)
                DO UPDATE SET
                    open = EXCLUDED.open,
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    volume = EXCLUDED.volume
                """,
                rows,
                page_size=10000,
            )
        conn.commit()


def sync_and_download(start_date="2000-01-01", min_market_cap=None):
    """
    Vide les tables, recupere les infos actions avec filtre optionnel sur market_cap,
    puis telecharge et enregistre les historiques uniquement pour les actions retenues.
    """
    clear_tables()

    df = load_europe_stocks()
    stock_rows = []
    eligible_tickers = []
    total = len(df)

    for i, (_, row) in enumerate(df.iterrows(), start=1):
        ticker = str(row["YahooTicker"]).strip() if pd.notna(row["YahooTicker"]) else None
        name = row["Name"]

        if not ticker:
            continue

        print(f"[{i}/{total}] {ticker}")

        try:
            info = yf.Ticker(ticker).info
            market_cap = info.get("marketCap")

            if min_market_cap is not None:
                if market_cap is None or market_cap < min_market_cap:
                    continue

            stock_rows.append(
                (
                    ticker,
                    name,
                    info.get("country"),
                    info.get("sector"),
                    info.get("industry"),
                    market_cap,
                )
            )
            eligible_tickers.append(ticker)

        except Exception as e:
            print(f"Erreur sur {ticker}: {e}")
            if min_market_cap is None:
                stock_rows.append((ticker, name, None, None, None, None))
                eligible_tickers.append(ticker)

    eligible_tickers = list(dict.fromkeys(eligible_tickers))

    if stock_rows:
        with get_connection() as conn:
            with conn.cursor() as cur:
                execute_values(
                    cur,
                    """
                    INSERT INTO stocks (
                        ticker,
                        name,
                        country,
                        sector,
                        industry,
                        market_cap
                    )
                    VALUES %s
                    ON CONFLICT (ticker)
                    DO UPDATE SET
                        name = EXCLUDED.name,
                        country = EXCLUDED.country,
                        sector = EXCLUDED.sector,
                        industry = EXCLUDED.industry,
                        market_cap = EXCLUDED.market_cap
                    """,
                    stock_rows,
                    page_size=1000,
                )
            conn.commit()

    print(f"\n{len(stock_rows)} actions retenues et synchronisees.")

    if not eligible_tickers:
        print("Aucun ticker eligible pour le telechargement des prix.")
        return 0, []

    print(f"\nTelechargement Yahoo Finance pour {len(eligible_tickers)} tickers...\n")

    data = yf.download(
        tickers=eligible_tickers,
        start=start_date,
        auto_adjust=True,
        group_by="ticker",
        threads=True,
        progress=True,
    )

    print("\nTelechargement termine\n")

    all_rows = []
    success = 0
    failed = []
    total_eligible = len(eligible_tickers)

    for i, ticker in enumerate(eligible_tickers, start=1):
        try:
            print(f"[{i}/{total_eligible}] {ticker}")

            ticker_data = data[ticker].copy() if len(eligible_tickers) > 1 else data.copy()
            ticker_data.dropna(how="all", inplace=True)

            if ticker_data.empty:
                failed.append(ticker)
                continue

            for date, row in ticker_data.iterrows():
                all_rows.append(
                    (
                        ticker,
                        date.date(),
                        float(row["Open"]) if pd.notna(row["Open"]) else None,
                        float(row["High"]) if pd.notna(row["High"]) else None,
                        float(row["Low"]) if pd.notna(row["Low"]) else None,
                        float(row["Close"]) if pd.notna(row["Close"]) else None,
                        int(row["Volume"]) if pd.notna(row["Volume"]) else None,
                    )
                )

            success += 1

        except Exception as e:
            print(f"Erreur sur {ticker}: {e}")
            failed.append(ticker)

    print(f"\nPreparation de {len(all_rows):,} lignes...")
    save_all_prices(all_rows)

    print("\n================================")
    print(f"Succes : {success}")
    print(f"echecs : {len(failed)}")
    print(f"Lignes enregistrees : {len(all_rows):,}")
    print("================================\n")

    return success, failed


# Exemple : garder uniquement les actions >= 1 milliard d'euros/dollars (1_000_000_000)
# Passe min_market_cap=None pour ne pas filtrer.
sync_and_download(start_date="2000-01-01", min_market_cap=1_000_000_000)