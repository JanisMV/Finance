"""Calcul des métriques brutes et chargement optimisé des séries PostgreSQL."""
from __future__ import annotations
import io
import numpy as np
import pandas as pd
from db import get_connection

RISK_FREE_RATE = 0.02
DEFAULT_WINDOW_YEARS = 5
DEFAULT_STALE_DAYS = 5
DEFAULT_MIN_ADV_EUR = 0.0


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """Calcule le RSI de Wilder, utile sur historique tronqué avec chauffe suffisante."""
    p = pd.Series(prices, dtype=float)
    delta = p.diff()
    gain, loss = delta.clip(lower=0.0), (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi = rsi.where(avg_loss != 0.0, 100.0)
    return rsi.where(~((avg_gain == 0.0) & (avg_loss == 0.0)), 50.0)


def latest_technical_metrics(prices: pd.Series) -> dict:
    """Calcule RSI/MM200 sur les 500 derniers points (avec chauffe supérieure à 200)."""
    tail = prices.iloc[-500:]
    rsi = calculate_rsi(tail).iloc[-1]
    ma = tail.rolling(200, min_periods=200).mean()
    current = ma.iloc[-1]
    previous = ma.iloc[-21] if len(ma) >= 21 else np.nan
    last = tail.iloc[-1]
    return {
        "RSI": float(rsi) if pd.notna(rsi) else np.nan,
        "MM200Distance": float((last / current - 1) * 100) if pd.notna(current) and current > 0 else np.nan,
        "MM200Slope": float((current / previous - 1) * 100) if pd.notna(current) and pd.notna(previous) and previous > 0 else np.nan,
    }


def calculate_cvar(returns: pd.Series | np.ndarray, tail_fraction: float = 0.05) -> float:
    """CVaR historique positive en perte, extrait par partition en temps linéaire."""
    losses = np.maximum(-np.asarray(returns, dtype=float), 0.0)
    losses = losses[np.isfinite(losses)]
    if not len(losses): return np.nan
    n = max(1, int(np.ceil(len(losses) * tail_fraction)))
    return float(np.partition(losses, len(losses) - n)[-n:].mean())


def calculate_metrics(prices: pd.Series, risk_free_rate: float = RISK_FREE_RATE):
    """Calcule métriques brutes sur une série ordonnée de cours ajustés."""
    prices = pd.Series(prices, dtype=float).dropna().sort_index()
    prices = prices[~prices.index.duplicated(keep="last")]
    prices = prices[prices > 0]
    if len(prices) < 253: return None
    returns = prices.pct_change(fill_method=None).dropna()
    if len(returns) < 252: return None
    yrs = (prices.index[-1] - prices.index[0]).days / 365.25
    if yrs <= 0: return None
    cagr = (prices.iloc[-1] / prices.iloc[0]) ** (1.0 / yrs) - 1.0
    rf = (1 + risk_free_rate) ** (1 / 252) - 1
    excess = returns - rf
    vol = returns.std(ddof=1)
    downside = float(np.sqrt(np.mean(np.minimum(0, excess) ** 2)))
    mdd = float((prices / prices.cummax() - 1).min())
    mom3 = prices.iloc[-1] / prices.iloc[-64] - 1 if len(prices) >= 64 else np.nan
    mom6 = prices.iloc[-1] / prices.iloc[-127] - 1 if len(prices) >= 127 else np.nan
    # Momentum 12-1 : P[t-21] / P[t-252] - 1; en iloc, t-21 = -22.
    mom12_1 = prices.iloc[-22] / prices.iloc[-253] - 1 if len(prices) >= 253 else np.nan
    t = latest_technical_metrics(prices)
    return {
        "CAGR": cagr * 100, "Volatility": vol * np.sqrt(252) * 100,
        "Sharpe": float(excess.mean() / vol * np.sqrt(252)) if pd.notna(vol) and vol > 0 else np.nan,
        "Sortino": float(excess.mean() / downside * np.sqrt(252)) if downside > 0 else np.nan,
        "MaxDrawdown": mdd * 100, "Calmar": cagr / abs(mdd) if mdd != 0 else np.nan,
        "Momentum3M": mom3 * 100, "Momentum6M": mom6 * 100, "Momentum12_1": mom12_1 * 100,
        **t, "DownsideVolatility": downside * np.sqrt(252) * 100,
        "CVaR95": calculate_cvar(returns) * 100,
    }


def split_by_ticker(frame: pd.DataFrame) -> list[tuple[str, pd.DataFrame]]:
    """Découpe une table pré-triée par ticker en segments contigus via ruptures numpy."""
    if frame.empty: return []
    ticker = frame["ticker"].to_numpy()
    cuts = np.flatnonzero(ticker[1:] != ticker[:-1]) + 1
    bounds = np.r_[0, cuts, len(frame)]
    return [(str(ticker[a]), frame.iloc[a:b]) for a, b in zip(bounds[:-1], bounds[1:])]


def filter_stale_tickers(prices: pd.DataFrame, max_stale_days: int = DEFAULT_STALE_DAYS, as_of=None) -> pd.DataFrame:
    """Conserve les tickers dont la dernière cotation est assez proche de la date max."""
    if prices.empty: return prices.copy()
    dates = pd.to_datetime(prices["date"])
    cutoff = (pd.Timestamp(as_of) if as_of is not None else dates.max()) - pd.Timedelta(days=max_stale_days)
    latest = dates.groupby(prices["ticker"]).max()
    keep = latest[latest >= cutoff].index
    return prices[prices["ticker"].isin(keep)].copy()


def neutralize_suspicious_returns(prices: pd.Series, threshold: float = 0.40, reversal_tolerance: float = 0.08) -> pd.Series:
    """Neutralise les sauts >40% suivis d'un retour quasi symétrique (artefact devise)."""
    result = prices.copy()
    r = result.pct_change(fill_method=None)
    arr = r.to_numpy(copy=True)
    for i in range(len(arr) - 1):
        if np.isfinite(arr[i]) and np.isfinite(arr[i + 1]) and abs(arr[i]) > threshold:
            reversal = (1 + arr[i]) * (1 + arr[i + 1]) - 1
            if abs(reversal) <= reversal_tolerance:
                arr[i:i + 2] = 0.0
    clean_returns = pd.Series(arr, index=result.index)
    # Reconstruction conserve le niveau initial et neutralise les deux rendements signalés.
    return result.iloc[0] * (1 + clean_returns.fillna(0)).cumprod()


def filter_by_adv(prices: pd.DataFrame, min_adv_eur: float = DEFAULT_MIN_ADV_EUR) -> pd.DataFrame:
    """Filtre en ADV euros si les colonnes volume et close sont présentes; sinon échoue clairement."""
    if min_adv_eur <= 0 or prices.empty: return prices.copy()
    if not {"volume", "close", "ticker"}.issubset(prices.columns):
        raise ValueError("Filtre ADV demandé mais volume/close indisponibles dans stock_prices.")
    price = (prices["adj_close"].fillna(prices["close"])
             if "adj_close" in prices else prices["close"])
    adv = (prices["volume"].fillna(0) * price.fillna(0)).groupby(prices["ticker"]).mean()
    return prices[prices["ticker"].isin(adv[adv >= min_adv_eur].index)].copy()


def load_stocks_and_prices(tickers_filter=None, years_history=DEFAULT_WINDOW_YEARS, max_stale_days=DEFAULT_STALE_DAYS, min_adv_eur=DEFAULT_MIN_ADV_EUR):
    """Charge prix par COPY CSV en fenêtre commune; données de volume pour ADV optionnel."""
    clean = [str(t).strip() for t in tickers_filter if pd.notna(t) and str(t).strip()] if tickers_filter is not None else None
    if clean == []: return pd.DataFrame(columns=["ticker","name"]), pd.DataFrame(columns=["ticker","date","adj_close","close","volume"])
    where = ["COALESCE(p.adj_close, p.close) IS NOT NULL"]
    params = []
    if clean: where.append("p.ticker = ANY(%s)"); params.append(clean)
    if years_history and years_history > 0: where.append("p.date >= CURRENT_DATE - (%s * INTERVAL '1 year')"); params.append(int(years_history))
    sql = f"SELECT p.ticker,p.date,COALESCE(p.adj_close,p.close) AS adj_close,p.close,p.volume FROM stock_prices p WHERE {' AND '.join(where)} ORDER BY p.ticker,p.date"
    with get_connection() as conn:
        stocks = pd.read_sql("SELECT ticker,name,trailing_pe,enterprise_to_ebitda,return_on_equity,profit_margin,total_debt,total_cash,ebitda FROM stocks", conn)
        buf = io.StringIO()
        with conn.cursor() as cur:
            # COPY ne gère pas les paramètres psycopg2: mogrify quote les valeurs préalablement.
            rendered = cur.mogrify(sql, tuple(params)).decode()
            cur.copy_expert(f"COPY ({rendered}) TO STDOUT WITH CSV HEADER", buf)
    buf.seek(0)
    prices = pd.read_csv(buf, parse_dates=["date"], dtype={"ticker": str})
    if not prices.empty:
        prices = filter_stale_tickers(prices, max_stale_days)
        prices = filter_by_adv(prices, min_adv_eur)
    return stocks, prices


def generate_metrics(tickers_filter=None, risk_free_rate=RISK_FREE_RATE, years_history=DEFAULT_WINDOW_YEARS, max_stale_days=DEFAULT_STALE_DAYS, min_adv_eur=DEFAULT_MIN_ADV_EUR):
    """Génère métriques et classements en mémoire à partir des cours ajustés."""
    stocks, prices = load_stocks_and_prices(tickers_filter, years_history, max_stale_days, min_adv_eur)
    if prices.empty: return pd.DataFrame(), {}
    prices = prices.dropna(subset=["adj_close"])
    name_map = dict(zip(stocks.ticker, stocks.name))
    fundamentals = stocks.set_index("ticker").to_dict("index")
    results = []
    for ticker, grp in split_by_ticker(prices):
        series = grp.set_index("date")["adj_close"]
        # Exclure artefact de rendement ponctuel réversible avant analyse.
        series = neutralize_suspicious_returns(series)
        stats = calculate_metrics(series, risk_free_rate)
        if stats is not None:
            stats.update(Ticker=ticker, Name=name_map.get(ticker, ticker))
            meta = fundamentals.get(ticker, {})
            stats.update(TrailingPE=meta.get("trailing_pe"), EnterpriseToEbitda=meta.get("enterprise_to_ebitda"),
                         ReturnOnEquity=meta.get("return_on_equity"), ProfitMargin=meta.get("profit_margin"),
                         TotalDebt=meta.get("total_debt"), TotalCash=meta.get("total_cash"), EBITDA=meta.get("ebitda"))
            debt, cash, ebitda = stats["TotalDebt"], stats["TotalCash"], stats["EBITDA"]
            try: stats["NetDebtToEbitda"] = (float(debt or 0) - float(cash or 0)) / float(ebitda) if ebitda and float(ebitda) > 0 and debt is not None and cash is not None else np.nan
            except (TypeError, ValueError, ZeroDivisionError): stats["NetDebtToEbitda"] = np.nan
            results.append(stats)
    df = pd.DataFrame(results)
    if df.empty: return df, {}
    from scoring import apply_scores, DEFAULT_SCORE_WEIGHTS
    scored = apply_scores(df, DEFAULT_SCORE_WEIGHTS)
    sort_rules = {"CAGR":False,"Sharpe":False,"Sortino":False,"Calmar":False,"Momentum3M":False,"Momentum6M":False,"Momentum12_1":False,"ValueScore":False,"QualityScore":False,"Volatility":True,"MaxDrawdown":False,"DownsideVolatility":True,"CVaR95":True,"RiskScore":True,"TechnicalHealthScore":False}
    rankings = {m: scored[["Name","Ticker",m]].dropna().sort_values(m, ascending=a).reset_index(drop=True) for m,a in sort_rules.items() if m in scored}
    return scored, rankings
