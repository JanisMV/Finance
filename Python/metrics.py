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
# Minimum viable history: roughly one quarter of trading sessions. Longer-horizon
# fields remain NaN until enough observations exist and scoring renormalizes coverage.
MIN_HISTORY_POINTS = 253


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


def calculate_metrics(prices: pd.Series, risk_free_rate: float = RISK_FREE_RATE, return_reason: bool = False):
    """Calcule les métriques; optionnellement retourne (résultat, raison de rejet)."""
    try:
        raw = pd.Series(prices, dtype=float)
        valid = raw.dropna().sort_index()
        valid = valid[~valid.index.duplicated(keep="last")]
        valid = valid[np.isfinite(valid) & (valid > 0)]
        if len(valid) < MIN_HISTORY_POINTS:
            reason = f"Historique insuffisant (<{MIN_HISTORY_POINTS} cours valides; valeurs manquantes ou <= 0 retirées)"
            return (None, reason) if return_reason else None
        returns = valid.pct_change(fill_method=None).dropna()
        returns = returns[np.isfinite(returns)]
        if len(returns) < MIN_HISTORY_POINTS - 1:
            reason = f"Historique insuffisant (<{MIN_HISTORY_POINTS - 1} rendements)"
            return (None, reason) if return_reason else None
        yrs = (valid.index[-1] - valid.index[0]).days / 365.25
        if yrs <= 0:
            reason = "Erreur de calcul (période historique non positive)"
            return (None, reason) if return_reason else None
        cagr = (valid.iloc[-1] / valid.iloc[0]) ** (1.0 / yrs) - 1.0
        rf = (1 + risk_free_rate) ** (1 / 252) - 1
        excess = returns - rf
        vol = returns.std(ddof=1)
        downside = float(np.sqrt(np.mean(np.minimum(0, excess) ** 2)))
        mdd = float((valid / valid.cummax() - 1).min())
        mom3 = valid.iloc[-1] / valid.iloc[-64] - 1 if len(valid) >= 64 else np.nan
        mom6 = valid.iloc[-1] / valid.iloc[-127] - 1 if len(valid) >= 127 else np.nan
        # Momentum 12-1 : P[t-21] / P[t-252] - 1; en iloc, t-21 = -22.
        mom12_1 = valid.iloc[-22] / valid.iloc[-253] - 1 if len(valid) >= 253 else np.nan
        t = latest_technical_metrics(valid)
        result = {
            "CAGR": cagr * 100, "Volatility": vol * np.sqrt(252) * 100,
            "Sharpe": float(excess.mean() / vol * np.sqrt(252)) if pd.notna(vol) and vol > 0 else np.nan,
            "Sortino": float(excess.mean() / downside * np.sqrt(252)) if downside > 0 else np.nan,
            "MaxDrawdown": mdd * 100, "Calmar": cagr / abs(mdd) if mdd != 0 else np.nan,
            "Momentum3M": mom3 * 100, "Momentum6M": mom6 * 100, "Momentum12_1": mom12_1 * 100,
            **t, "DownsideVolatility": downside * np.sqrt(252) * 100,
            "CVaR95": calculate_cvar(returns) * 100,
        }
        return (result, None) if return_reason else result
    except Exception:
        if return_reason:
            return None, "Erreur de calcul des métriques"
        raise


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


def load_stocks_and_prices(tickers_filter=None, years_history=DEFAULT_WINDOW_YEARS, max_stale_days=DEFAULT_STALE_DAYS, min_adv_eur=DEFAULT_MIN_ADV_EUR, return_diagnostics=False):
    """Charge cours et fondamentaux; diagnostics optionnels conservent les causes d'exclusion."""
    clean = [str(t).strip() for t in tickers_filter if pd.notna(t) and str(t).strip()] if tickers_filter is not None else None
    if clean == []:
        empty_stocks = pd.DataFrame(columns=["ticker", "name"])
        empty_prices = pd.DataFrame(columns=["ticker", "date", "adj_close", "close", "volume"])
        diag = {"input_tickers": [], "latest_db_date": None, "excluded": {}}
        return (empty_stocks, empty_prices, diag) if return_diagnostics else (empty_stocks, empty_prices)
    where = ["COALESCE(p.adj_close, p.close) IS NOT NULL"]
    params = []
    if clean: where.append("p.ticker = ANY(%s)"); params.append(clean)
    if years_history and years_history > 0: where.append("p.date >= CURRENT_DATE - (%s * INTERVAL '1 year')"); params.append(int(years_history))
    sql = f"SELECT p.ticker,p.date,COALESCE(p.adj_close,p.close) AS adj_close,p.close,p.volume FROM stock_prices p WHERE {' AND '.join(where)} ORDER BY p.ticker,p.date"
    with get_connection() as conn:
        stocks = pd.read_sql("SELECT ticker,name,trailing_pe,enterprise_to_ebitda,return_on_equity,profit_margin,total_debt,total_cash,ebitda FROM stocks", conn)
        latest_db_date = pd.read_sql("SELECT MAX(date) AS latest_date FROM stock_prices", conn).iloc[0]["latest_date"]
        buf = io.StringIO()
        with conn.cursor() as cur:
            rendered = cur.mogrify(sql, tuple(params)).decode()
            cur.copy_expert(f"COPY ({rendered}) TO STDOUT WITH CSV HEADER", buf)
    buf.seek(0)
    prices = pd.read_csv(buf, parse_dates=["date"], dtype={"ticker": str})
    if clean is not None:
        input_tickers = list(dict.fromkeys(clean))
    else:
        input_tickers = list(dict.fromkeys(stocks["ticker"].dropna().astype(str))) if "ticker" in stocks else []
    raw_tickers = set(prices["ticker"].dropna().astype(str)) if not prices.empty else set()
    excluded = {}
    for ticker in input_tickers:
        if ticker not in raw_tickers:
            excluded[ticker] = "Aucune donnée de prix exploitable"
    if not prices.empty:
        dates = pd.to_datetime(prices["date"])
        reference_date = pd.Timestamp(latest_db_date) if pd.notna(latest_db_date) else dates.max()
        cutoff = reference_date - pd.Timedelta(days=max_stale_days)
        last_dates = dates.groupby(prices["ticker"]).max()
        stale = set(last_dates[last_dates < cutoff].index.astype(str))
        for ticker in input_tickers:
            if ticker not in excluded and ticker in stale:
                excluded[ticker] = "Données périmées (>5 jours avant la dernière date en base)" if max_stale_days == 5 else f"Données périmées (>{max_stale_days} jours avant la dernière date en base)"
        prices = prices[~prices["ticker"].astype(str).isin(stale)].copy()
        if min_adv_eur > 0:
            eligible = set(prices["ticker"].astype(str))
            try:
                after_adv = filter_by_adv(prices, min_adv_eur)
                kept_adv = set(after_adv["ticker"].astype(str))
                for ticker in input_tickers:
                    if ticker not in excluded and ticker in eligible and ticker not in kept_adv:
                        excluded[ticker] = "Liquidité insuffisante (filtre ADV)"
                prices = after_adv
            except Exception:
                for ticker in input_tickers:
                    if ticker not in excluded and ticker in eligible:
                        excluded[ticker] = "Erreur du filtre de liquidité (ADV)"
                prices = prices.iloc[0:0].copy()
    diagnostics = {"input_tickers": input_tickers, "latest_db_date": latest_db_date, "excluded": excluded}
    return (stocks, prices, diagnostics) if return_diagnostics else (stocks, prices)


def generate_metrics(tickers_filter=None, risk_free_rate=RISK_FREE_RATE, years_history=DEFAULT_WINDOW_YEARS, max_stale_days=DEFAULT_STALE_DAYS, min_adv_eur=DEFAULT_MIN_ADV_EUR, return_exclusions=False):
    """Génère métriques et classements; diagnostics détaillés accessibles sans casser l'API."""
    stocks, prices, diagnostics = load_stocks_and_prices(tickers_filter, years_history, max_stale_days, min_adv_eur, return_diagnostics=True)
    excluded = dict(diagnostics["excluded"])
    input_tickers = diagnostics["input_tickers"]
    prices = prices.dropna(subset=["adj_close"]) if not prices.empty else prices
    if input_tickers and not prices.empty:
        prices = prices[prices["ticker"].astype(str).isin(set(input_tickers))].copy()
    # Les tickers ayant uniquement des cours manquants, ou trop peu de cours exploitables,
    # sont encore présents dans l'univers mais ne produisent aucune métrique.
    viable_tickers = set(prices["ticker"].astype(str)) if not prices.empty else set()
    for ticker in input_tickers:
        if ticker not in excluded and ticker not in viable_tickers:
            excluded[ticker] = f"Historique insuffisant (<{MIN_HISTORY_POINTS} cours valides; valeurs manquantes ou <= 0 retirées)"
    name_map = dict(zip(stocks.ticker.astype(str), stocks.name)) if "ticker" in stocks and "name" in stocks else {}
    fundamentals = stocks.assign(ticker=stocks["ticker"].astype(str)).set_index("ticker").to_dict("index") if "ticker" in stocks else {}
    results = []
    if not prices.empty:
        for ticker, grp in split_by_ticker(prices):
            if ticker in excluded:
                continue
            try:
                series = grp.set_index("date")["adj_close"]
                series = neutralize_suspicious_returns(series)
                stats, reason = calculate_metrics(series, risk_free_rate, return_reason=True)
                if stats is None:
                    excluded[ticker] = reason or "Erreur de calcul des métriques"
                    continue
                stats.update(Ticker=ticker, Name=name_map.get(ticker, ticker))
                meta = fundamentals.get(ticker, {})
                stats.update(TrailingPE=meta.get("trailing_pe"), EnterpriseToEbitda=meta.get("enterprise_to_ebitda"),
                             ReturnOnEquity=meta.get("return_on_equity"), ProfitMargin=meta.get("profit_margin"),
                             TotalDebt=meta.get("total_debt"), TotalCash=meta.get("total_cash"), EBITDA=meta.get("ebitda"))
                debt, cash, ebitda = stats["TotalDebt"], stats["TotalCash"], stats["EBITDA"]
                try: stats["NetDebtToEbitda"] = (float(debt or 0) - float(cash or 0)) / float(ebitda) if ebitda and float(ebitda) > 0 and debt is not None and cash is not None else np.nan
                except (TypeError, ValueError, ZeroDivisionError): stats["NetDebtToEbitda"] = np.nan
                results.append(stats)
            except Exception:
                excluded[ticker] = "Erreur de calcul des métriques"
    df = pd.DataFrame(results)
    if not df.empty:
        from scoring import apply_scores, DEFAULT_SCORE_WEIGHTS
        scored = apply_scores(df, DEFAULT_SCORE_WEIGHTS)
        sort_rules = {"CAGR":False,"Sharpe":False,"Sortino":False,"Calmar":False,"Momentum3M":False,"Momentum6M":False,"Momentum12_1":False,"ValueScore":False,"QualityScore":False,"Volatility":True,"MaxDrawdown":False,"DownsideVolatility":True,"CVaR95":True,"RiskScore":True,"TechnicalHealthScore":False}
        rankings = {m: scored[["Name","Ticker",m]].dropna().sort_values(m, ascending=a).reset_index(drop=True) for m,a in sort_rules.items() if m in scored}
    else:
        scored, rankings = df, {}
    # Unusual/unclassified conditions are still accounted for exactly once.
    kept = (set(scored["Ticker"].astype(str)) & set(input_tickers)) if "Ticker" in scored else set()
    for ticker in input_tickers:
        if ticker not in kept and ticker not in excluded:
            excluded[ticker] = "Autre filtre / résultat indisponible"
    reasons = ["Aucune donnée de prix exploitable", "Données périmées (>5 jours avant la dernière date en base)",
               "Liquidité insuffisante (filtre ADV)", "Erreur du filtre de liquidité (ADV)",
               f"Historique insuffisant (<{MIN_HISTORY_POINTS} cours valides; valeurs manquantes ou <= 0 retirées)",
               f"Historique insuffisant (<{MIN_HISTORY_POINTS - 1} rendements)", "Erreur de calcul (période historique non positive)",
               "Erreur de calcul des métriques", "Autre filtre / résultat indisponible"]
    for ticker, reason in excluded.items():
        if reason not in reasons: reasons.append(reason)
    exclusion_details = {reason: {"count": sum(1 for r in excluded.values() if r == reason),
                                  "tickers": [ticker for ticker in input_tickers if excluded.get(ticker) == reason]}
                         for reason in reasons}
    # Expose counts and lists, including zero-count categories, in DataFrame attrs.
    payload = {"input_count": len(input_tickers), "kept_count": len(kept), "excluded_count": len(input_tickers) - len(kept),
               "counts_sum": sum(item["count"] for item in exclusion_details.values()), "by_reason": exclusion_details}
    scored.attrs["exclusions"] = payload
    if return_exclusions:
        return scored, rankings, payload
    return scored, rankings

