import os
import pandas as pd
import numpy as np
from tqdm import tqdm

RISK_FREE_RATE = 0.02


def calculate_rsi(prices, period=14):

    delta = prices.diff()

    gain = delta.where(delta > 0, 0)
    loss = -delta.where(delta < 0, 0)

    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def calculate_metrics(prices, risk_free_rate=RISK_FREE_RATE):

    returns = prices.pct_change().dropna()

    if len(returns) < 252:
        return None

    years = len(returns) / 252

    cumulative_return = prices.iloc[-1] / prices.iloc[0]

    cagr = cumulative_return ** (1 / years) - 1

    volatility = returns.std() * np.sqrt(252)

    sharpe = (
        (returns.mean() * 252 - RISK_FREE_RATE)
        / volatility
        if volatility > 0
        else np.nan
    )

    downside = returns[returns < 0]

    if len(downside) > 0:

        downside_std = downside.std() * np.sqrt(252)

        sortino = (
            (returns.mean() * 252 - RISK_FREE_RATE)
            / downside_std
            if downside_std > 0
            else np.nan
        )

    else:
        sortino = np.nan

    running_max = prices.cummax()

    drawdown = prices / running_max - 1

    max_drawdown = drawdown.min()

    calmar = (
        cagr / abs(max_drawdown)
        if max_drawdown != 0
        else np.nan
    )

    momentum_3m = (
        prices.iloc[-1] / prices.iloc[-63] - 1
        if len(prices) >= 63
        else np.nan
    )

    momentum_6m = (
        prices.iloc[-1] / prices.iloc[-126] - 1
        if len(prices) >= 126
        else np.nan
    )

    momentum_12m = (
        prices.iloc[-1] / prices.iloc[-252] - 1
        if len(prices) >= 252
        else np.nan
    )

    rsi = calculate_rsi(prices).iloc[-1]

    ma200 = prices.rolling(200).mean()

    distance_mm200_abs = abs(
        (prices.iloc[-1] - ma200.iloc[-1])
        / ma200.iloc[-1]
        * 100
    )

    return {
        "CAGR": cagr * 100,
        "Volatility": volatility * 100,
        "Sharpe": sharpe,
        "Sortino": sortino,
        "MaxDrawdown": abs(max_drawdown) * 100,
        "Calmar": calmar,
        "Momentum3M": momentum_3m * 100,
        "Momentum6M": momentum_6m * 100,
        "Momentum12M": momentum_12m * 100,
        "RSI": rsi,
        "MM200Abs": distance_mm200_abs,
    }


def generate_metrics(
    data_folder="Stocks Data",
    metrics_folder="Metrics",
    stock_file="europe_stocks.csv",
    risk_free_rate=RISK_FREE_RATE
):

    os.makedirs(metrics_folder, exist_ok=True)

    companies = pd.read_csv(stock_file)

    name_map = dict(
        zip(
            companies["YahooTicker"],
            companies["Name"]
        )
    )

    results = []

    files = [
        f
        for f in os.listdir(data_folder)
        if f.endswith(".csv")
    ]

    for file in tqdm(files):

        try:

            ticker = file.replace(".csv", "")

            path = os.path.join(
                data_folder,
                file
            )

            data = pd.read_csv(path)

            if "Close" not in data.columns:
                continue

            close = pd.to_numeric(
                data["Close"],
                errors="coerce"
            ).dropna()

            if len(close) < 252:
                continue

            stats = calculate_metrics(close, risk_free_rate=risk_free_rate)

            if stats is None:
                continue

            stats["Ticker"] = ticker

            stats["Name"] = name_map.get(
                ticker,
                "Unknown"
            )

            results.append(stats)

        except Exception as e:

            print(f"Erreur sur {file}")
            print(e)

    df = pd.DataFrame(results)

    if len(df) == 0:
        return pd.DataFrame()

    rsi_extreme = abs(df["RSI"] - 50) / 50 * 100

    df["MM200_Pct"] = (
        df["MM200Abs"]
        .rank(pct=True)
        * 100
    )

    df["RiskScore"] = (
        rsi_extreme
        * df["MM200_Pct"]
    ) / 100

    df.to_csv(
        os.path.join(
            metrics_folder,
            "ALL_METRICS.csv"
        ),
        index=False
    )

    sort_rules = {
        "CAGR": False,
        "Sharpe": False,
        "Sortino": False,
        "Calmar": False,
        "Momentum3M": False,
        "Momentum6M": False,
        "Momentum12M": False,
        "Volatility": True,
        "MaxDrawdown": True,
        "RiskScore": False,
    }

    rankings = {}

    for metric, ascending in sort_rules.items():

        ranking = (
            df[
                ["Name", "Ticker", metric]
            ]
            .dropna()
            .sort_values(
                metric,
                ascending=ascending
            )
            .reset_index(drop=True)
        )

        ranking.to_csv(
            os.path.join(
                metrics_folder,
                f"{metric}.csv"
            ),
            index=False
        )

        rankings[metric] = ranking

    return df, rankings