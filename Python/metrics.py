import numpy as np
import pandas as pd
from tqdm import tqdm

from metrics_database import save_metrics
from users_database_manager import get_connection

RISK_FREE_RATE = 0.02


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    delta = prices.diff()

    gain = delta.where(delta > 0.0, 0.0)
    loss = -delta.where(delta < 0.0, 0.0)

    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()

    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calculate_metrics(prices: pd.Series, risk_free_rate: float = RISK_FREE_RATE):
    prices = prices.sort_index().dropna()
    returns = prices.pct_change().dropna()

    if len(returns) < 252:
        return None

    years = len(returns) / 252.0
    cumulative_return = prices.iloc[-1] / prices.iloc[0]
    cagr = cumulative_return ** (1.0 / years) - 1.0

    volatility = returns.std() * np.sqrt(252.0)
    sharpe = (
        (returns.mean() * 252.0 - risk_free_rate) / volatility
        if volatility > 0
        else np.nan
    )

    downside = returns[returns < 0]
    if len(downside) > 0:
        downside_std = downside.std() * np.sqrt(252.0)
        sortino = (
            (returns.mean() * 252.0 - risk_free_rate) / downside_std
            if downside_std > 0
            else np.nan
        )
    else:
        sortino = np.nan

    running_max = prices.cummax()
    drawdown = prices / running_max - 1.0
    max_drawdown = drawdown.min()

    calmar = cagr / abs(max_drawdown) if max_drawdown != 0 else np.nan

    momentum_3m = (
        prices.iloc[-1] / prices.iloc[-63] - 1.0
        if len(prices) >= 63
        else np.nan
    )
    momentum_6m = (
        prices.iloc[-1] / prices.iloc[-126] - 1.0
        if len(prices) >= 126
        else np.nan
    )
    momentum_12m = (
        prices.iloc[-1] / prices.iloc[-252] - 1.0
        if len(prices) >= 252
        else np.nan
    )

    rsi = calculate_rsi(prices).iloc[-1]
    ma200 = prices.rolling(200).mean()

    distance_mm200_abs = (
        abs((prices.iloc[-1] - ma200.iloc[-1]) / ma200.iloc[-1] * 100.0)
        if pd.notna(ma200.iloc[-1]) and ma200.iloc[-1] != 0
        else np.nan
    )

    return {
        "CAGR": cagr * 100.0,
        "Volatility": volatility * 100.0,
        "Sharpe": sharpe,
        "Sortino": sortino,
        "MaxDrawdown": abs(max_drawdown) * 100.0,
        "Calmar": calmar,
        "Momentum3M": momentum_3m * 100.0,
        "Momentum6M": momentum_6m * 100.0,
        "Momentum12M": momentum_12m * 100.0,
        "RSI": rsi,
        "MM200Abs": distance_mm200_abs,
    }


def load_stocks_and_prices(
    tickers_filter: list[str] | None = None,
    years_history: int | None = None,
):
    """Charge les métadonnées depuis `stocks` et les clôtures depuis `stock_prices`."""
    clean_tickers = None
    if tickers_filter is not None:
        clean_tickers = [
            str(t).strip()
            for t in tickers_filter
            if pd.notna(t) and str(t).strip()
        ]
        if not clean_tickers:
            return (
                pd.DataFrame(columns=["ticker", "name"]),
                pd.DataFrame(columns=["ticker", "date", "close"]),
            )

    conditions = ["close IS NOT NULL"]
    params: list = []

    if clean_tickers:
        conditions.append("ticker = ANY(%s)")
        params.append(clean_tickers)

    if years_history is not None and years_history > 0:
        conditions.append("date >= (CURRENT_DATE - (%s * INTERVAL '1 year'))")
        params.append(int(years_history))

    where_sql = " AND ".join(conditions)

    with get_connection() as conn:
        stocks_df = pd.read_sql(
            "SELECT ticker, name FROM stocks;",
            conn,
        )
        prices_df = pd.read_sql(
            f"""
            SELECT ticker, date, close
            FROM stock_prices
            WHERE {where_sql}
            ORDER BY ticker, date;
            """,
            conn,
            params=params if params else None,
        )

    if clean_tickers:
        stocks_df = stocks_df[stocks_df["ticker"].isin(clean_tickers)].copy()

    if not prices_df.empty:
        prices_df["date"] = pd.to_datetime(prices_df["date"])
        prices_df["close"] = pd.to_numeric(prices_df["close"], errors="coerce")
        prices_df = prices_df.dropna(subset=["close"])

    return stocks_df, prices_df


def generate_metrics(
    tickers_filter: list[str] | None = None,
    risk_free_rate: float = RISK_FREE_RATE,
    years_history: int | None = None,
    persist_to_db: bool = True,
):
    stocks_df, prices_df = load_stocks_and_prices(
        tickers_filter=tickers_filter,
        years_history=years_history,
    )

    if prices_df.empty:
        return pd.DataFrame(), {}

    name_map = dict(zip(stocks_df["ticker"], stocks_df["name"]))
    results = []

    for ticker, grp in tqdm(prices_df.groupby("ticker", sort=False), desc="Métriques SQL"):
        try:
            series = grp.set_index("date")["close"]
            if len(series) < 252:
                continue

            stats = calculate_metrics(series, risk_free_rate=risk_free_rate)
            if stats is None:
                continue

            stats["Ticker"] = ticker
            stats["Name"] = name_map.get(ticker, ticker)
            results.append(stats)

        except Exception as e:
            print(f"Erreur sur {ticker}: {e}")

    df = pd.DataFrame(results)
    if df.empty:
        return pd.DataFrame(), {}

    rsi_extreme = abs(df["RSI"] - 50.0) / 50.0 * 100.0
    df["MM200_Pct"] = df["MM200Abs"].rank(pct=True) * 100.0
    df["RiskScore"] = (rsi_extreme * df["MM200_Pct"]) / 100.0

    if persist_to_db:
        save_metrics(df)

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
        if metric in df.columns:
            rankings[metric] = (
                df[["Name", "Ticker", metric]]
                .dropna()
                .sort_values(metric, ascending=ascending)
                .reset_index(drop=True)
            )

    return df, rankings