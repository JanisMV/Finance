import os
import pandas as pd
import yfinance as yf
import warnings

warnings.filterwarnings("ignore")


def download_data(
    input_csv="europe_stocks.csv",
    output_dir="Stocks Data",
    start_date="2000-01-01",
    min_market_cap=500_000_000
):
    """
    Télécharge les historiques Yahoo Finance et les stocke
    dans un CSV par action.

    Returns:
        success (int)
        failed (list)
    """

    os.makedirs(output_dir, exist_ok=True)

    # Suppression des anciens CSV
    for file in os.listdir(output_dir):
        if file.endswith(".csv"):
            os.remove(os.path.join(output_dir, file))

    # Chargement des tickers
    stocks = pd.read_csv(input_csv)

    tickers = (
        stocks["YahooTicker"]
        .dropna()
        .astype(str)
        .unique()
        .tolist()
    )

    print(f"\n{len(tickers)} tickers trouvés\n")

    # Téléchargement Yahoo
    print("Téléchargement Yahoo...")

    data = yf.download(
        tickers=tickers,
        start=start_date,
        auto_adjust=True,
        group_by="ticker",
        threads=True,
        progress=True
    )

    print("\nTéléchargement terminé\n")

    success = 0
    failed = []

    for ticker in tickers:

        try:
            ticker_data = data[ticker].copy()
            ticker_data.dropna(how="all", inplace=True)

            if len(ticker_data) == 0:
                failed.append(ticker)
                continue

            info = yf.Ticker(ticker).fast_info
            market_cap = info.get("marketCap")

            if market_cap is None:
                failed.append(ticker)
                continue

            if market_cap < min_market_cap:
                failed.append(ticker)
                continue

            file_path = os.path.join(
                output_dir,
                f"{ticker}.csv"
            )

            ticker_data.to_csv(file_path)

            success += 1

        except Exception:
            failed.append(ticker)

    print("\n================================")
    print(f"Succès : {success}")
    print(f"Échecs : {len(failed)}")
    print("================================\n")

    return success, failed