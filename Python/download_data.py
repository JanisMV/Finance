"""Synchronisation incrementale des prix et metadonnees Yahoo Finance."""
from __future__ import annotations

import io
from datetime import timedelta

import numpy as np
import pandas as pd
import yfinance as yf

from db import get_connection
from supabase_storage import load_europe_stocks

BATCH_SIZE = 200
OVERLAP_DAYS = 30


def clear_tables():
    """Desactive volontairement : ingestion incrementale sans TRUNCATE."""
    raise RuntimeError(
        "Le vidage integral est interdit; utiliser sync_and_download "
        "pour synchroniser de façon incrementale."
    )


def _metadata_frame(df):
    """Convertit ticker et nom en tuples sans iteration pandas par ligne."""
    return list(df[["YahooTicker", "Name"]].itertuples(index=False, name=None))


def _save_prices(frame: pd.DataFrame):
    """Charge par COPY temporaire puis upsert des cours brut et ajuste."""
    if frame.empty:
        return
    frame = frame.copy()
    # Int64 nullable : evite l'ecriture "921.0" refusee par le type bigint.
    frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce").round().astype("Int64")
    csv = io.StringIO()
    frame.to_csv(csv, index=False, header=False)
    csv.seek(0)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "CREATE TEMP TABLE staging_prices (ticker text,date date,"
            "close double precision,adj_close double precision,volume bigint) "
            "ON COMMIT DROP"
        )
        cur.copy_expert("COPY staging_prices FROM STDIN WITH CSV", csv)
        cur.execute(
            "INSERT INTO stock_prices(ticker,date,close,adj_close,volume) "
            "SELECT ticker,date,close,adj_close,volume FROM staging_prices "
            "ON CONFLICT(ticker,date) DO UPDATE SET "
            "close=EXCLUDED.close,adj_close=EXCLUDED.adj_close,volume=EXCLUDED.volume"
        )


def _extract(data, ticker):
    """Extrait un ticker d'une reponse yfinance (mono-ticker ou MultiIndex)."""
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        if (ticker not in data.columns.get_level_values(0)
                and ticker not in data.columns.get_level_values(1)):
            return pd.DataFrame()
        try:
            out = data[ticker].copy()
        except KeyError:
            out = data.xs(ticker, axis=1, level=1).copy()
    else:
        out = data.copy()
    return out.dropna(how="all")


def _fetch_batch(tickers, start, end=None):
    """Telecharge un lot avec auto_adjust desactive pour conserver Close et Adj Close."""
    return yf.download(
        tickers=tickers, start=start, end=end, auto_adjust=False,
        group_by="ticker", threads=True, progress=False, actions=False,
    )


def _adjustment_changed(subset: pd.DataFrame, ticker: str, from_date) -> bool:
    """Compare le ratio Adj Close / Close sur le recouvrement avec celui de la base."""
    if subset.empty or "Close" not in subset or "Adj Close" not in subset:
        return False
    observed = (pd.to_numeric(subset["Adj Close"], errors="coerce")
                / pd.to_numeric(subset["Close"], errors="coerce"))
    observed = observed[observed.index >= pd.Timestamp(from_date)].dropna()
    if observed.empty:
        return False
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT close,adj_close FROM stock_prices "
            "WHERE ticker=%s AND date >= %s ORDER BY date",
            (ticker, from_date),
        )
        old_pairs = cur.fetchall()
    # float() est indispensable : psycopg2 renvoie des Decimal pour NUMERIC.
    oldrat = np.array(
        [float(a) / float(b) for b, a in old_pairs
         if a is not None and b is not None and float(b) != 0.0],
        dtype=float,
    )
    if len(oldrat) == 0:
        return False
    n = min(len(oldrat), len(observed))
    diff = np.abs(observed.tail(n).to_numpy(dtype=float) - oldrat[-n:])
    return float(np.nanmedian(diff)) > 1e-3


def sync_and_download(start_date="2015-01-01", min_market_cap=500_000_000,
                      refresh_market_cap=False):
    """Met a jour les metadonnees absentes et historise les prix sans effacer les tables.

    Pour chaque titre connu, telechargement depuis sa derniere date - OVERLAP_DAYS.
    Pour un titre inconnu, telechargement depuis start_date.
    refresh_market_cap=True force la relecture de la capitalisation pour tous les titres.
    """
    stocks = load_europe_stocks().dropna(subset=["YahooTicker"]).copy()
    stocks["YahooTicker"] = stocks["YahooTicker"].astype(str).str.strip()
    all_success = []
    failed = []

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT ticker,MAX(date) FROM stock_prices GROUP BY ticker")
        last_dates = dict(cur.fetchall())
        cur.execute("SELECT ticker,market_cap FROM stocks")
        meta = dict(cur.fetchall())

    pairs = _metadata_frame(stocks)
    total = len(pairs)
    print(f"{total} titres a traiter, lots de {BATCH_SIZE}.")

    for batch_start in range(0, total, BATCH_SIZE):
        batch = pairs[batch_start:batch_start + BATCH_SIZE]
        tickers = [t for t, _ in batch if t]
        print(f"\nLot {batch_start // BATCH_SIZE + 1} : "
              f"titres {batch_start + 1} a {batch_start + len(batch)}")

        # Debut du telechargement : le plus ancien point de depart du lot.
        starts = []
        for t in tickers:
            last = last_dates.get(t)
            starts.append(pd.Timestamp(start_date) if last is None
                          else pd.Timestamp(last) - timedelta(days=OVERLAP_DAYS))
        batch_start_date = min(starts).strftime("%Y-%m-%d") if starts else start_date

        try:
            market_data = _fetch_batch(tickers, batch_start_date)
            print(f"  telechargement Yahoo ok ({len(tickers)} tickers depuis {batch_start_date})")
        except Exception as exc:
            failed.extend(tickers)
            print(f"  ECHEC telechargement du lot : {exc}")
            continue

        for i, (ticker, name) in enumerate(batch, start=1):
            prefix = f"  [{batch_start + i}/{total}] {ticker}"
            try:
                old_cap = meta.get(ticker)
                stale = refresh_market_cap or old_cap is None
                cap = old_cap
                fundamentals = {}
                try:
                    yft = yf.Ticker(ticker)
                    fi = yft.fast_info
                    if stale:
                        new_cap = fi.get("market_cap")
                        if new_cap is not None: cap = new_cap
                    info = yft.info or {}
                    fundamentals = {
                        "trailing_pe": info.get("trailingPE"),
                        "enterprise_to_ebitda": info.get("enterpriseToEbitda"),
                        "return_on_equity": info.get("returnOnEquity"),
                        "profit_margin": info.get("profitMargins"),
                        "total_debt": info.get("totalDebt"),
                        "total_cash": info.get("totalCash"),
                        "ebitda": info.get("ebitda"),
                    }
                except Exception as exc:
                    print(f"{prefix} metadonnees fondamentales indisponibles : {exc}")

                if min_market_cap is not None and (cap is None or cap < min_market_cap):
                    print(f"{prefix} ignore (capitalisation sous le seuil)")
                    continue

                with get_connection() as conn, conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO stocks(ticker,name,market_cap,trailing_pe,enterprise_to_ebitda,return_on_equity,profit_margin,total_debt,total_cash,ebitda) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT(ticker) DO UPDATE SET name=EXCLUDED.name,"
                        "market_cap=COALESCE(EXCLUDED.market_cap,stocks.market_cap),"
                        "trailing_pe=COALESCE(EXCLUDED.trailing_pe,stocks.trailing_pe),"
                        "enterprise_to_ebitda=COALESCE(EXCLUDED.enterprise_to_ebitda,stocks.enterprise_to_ebitda),"
                        "return_on_equity=COALESCE(EXCLUDED.return_on_equity,stocks.return_on_equity),"
                        "profit_margin=COALESCE(EXCLUDED.profit_margin,stocks.profit_margin),"
                        "total_debt=COALESCE(EXCLUDED.total_debt,stocks.total_debt),"
                        "total_cash=COALESCE(EXCLUDED.total_cash,stocks.total_cash),"
                        "ebitda=COALESCE(EXCLUDED.ebitda,stocks.ebitda)",
                        (ticker, name, cap, fundamentals.get("trailing_pe"), fundamentals.get("enterprise_to_ebitda"),
                         fundamentals.get("return_on_equity"), fundamentals.get("profit_margin"), fundamentals.get("total_debt"),
                         fundamentals.get("total_cash"), fundamentals.get("ebitda")),
                    )

                subset = _extract(market_data, ticker)
                latest = last_dates.get(ticker)

                if latest is not None:
                    from_date = (pd.Timestamp(latest) - timedelta(days=OVERLAP_DAYS)).date()
                    if _adjustment_changed(subset, ticker, from_date):
                        print(f"{prefix} ajustement modifie : historique complet retelecharge")
                        subset = _extract(_fetch_batch([ticker], start_date), ticker)

                if subset.empty:
                    failed.append(ticker)
                    print(f"{prefix} aucune donnee")
                    continue

                frame = pd.DataFrame({
                    "ticker": ticker,
                    "date": pd.to_datetime(subset.index).date,
                    "close": subset.get("Close"),
                    "adj_close": subset.get("Adj Close", subset.get("Close")),
                    "volume": subset.get("Volume"),
                })
                frame = frame.dropna(subset=["close"])
                _save_prices(frame)
                all_success.append(ticker)
                print(f"{prefix} ok ({len(frame)} lignes)")
            except Exception as exc:
                print(f"{prefix} ERREUR : {exc}")
                failed.append(ticker)

    return len(all_success), failed


if __name__ == "__main__":
    n_ok, n_failed = sync_and_download()
    print(f"\n{n_ok} titres synchronises, {len(n_failed)} en echec.")
    if n_failed:
        print(n_failed)