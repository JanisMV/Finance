"""Synchronisation incrementale des prix et metadonnees Yahoo Finance."""
from __future__ import annotations

import io
import random
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd
import yfinance as yf

from db import get_connection
from supabase_storage import load_europe_stocks

BATCH_SIZE = 100
OVERLAP_DAYS = 30
PAUSE_MIN, PAUSE_MAX = 0.6, 1.4      # pause entre deux appels Yahoo (s)
PAUSE_BETWEEN_BATCHES = 30           # pause entre deux lots (s)
BACKOFF_STEPS = (60, 120, 300)       # attentes successives si rate limit (s)
MAX_RATE_LIMIT_STREAK = 3            # arret propre apres N limitations de suite
RETRY_FILE = "aretenter.txt"         # tickers a retenter (un par ligne)


class RateLimited(Exception):
    """Yahoo a refuse la requete pour cause de limitation."""


def _is_rate_limit(exc) -> bool:
    msg = str(exc).lower()
    return "too many requests" in msg or "rate limit" in msg or "429" in msg


def _pause():
    time.sleep(random.uniform(PAUSE_MIN, PAUSE_MAX))


def clear_tables():
    """Desactive volontairement : ingestion incrementale sans TRUNCATE."""
    raise RuntimeError(
        "Le vidage integral est interdit; utiliser sync_and_download "
        "pour synchroniser de façon incrementale."
    )


def _metadata_frame(df):
    """Convertit ticker et nom en tuples sans iteration pandas par ligne."""
    return list(df[["YahooTicker", "Name"]].itertuples(index=False, name=None))


def _ensure_stocks_metadata_columns(conn):
    """Ajoute les colonnes de classification manquantes, sans toucher aux donnees."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM stocks LIMIT 0")
        columns = {description[0] for description in cur.description or []}
        for column in ("sector", "industry", "country"):
            if column not in columns:
                cur.execute(f"ALTER TABLE stocks ADD COLUMN {column} TEXT")
    finally:
        cur.close()


def _save_prices(frame: pd.DataFrame):
    """Charge par COPY temporaire puis upsert des cours brut et ajuste."""
    if frame.empty:
        return
    frame = frame.copy()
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


def _fetch_fundamentals(ticker, need_cap):
    """Lit capitalisation et fondamentaux. Leve RateLimited si Yahoo bloque.

    Retourne (cap, fundamentals). cap vaut None si elle n'a pas pu etre lue.
    """
    cap = None
    fundamentals = {}
    yft = yf.Ticker(ticker)
    try:
        if need_cap:
            cap = yft.fast_info.get("market_cap")
    except Exception as exc:
        if _is_rate_limit(exc):
            raise RateLimited(str(exc))
    try:
        info = yft.info or {}
    except Exception as exc:
        if _is_rate_limit(exc):
            raise RateLimited(str(exc))
        info = {}
    if cap is None and need_cap:
        cap = info.get("marketCap")
    if not isinstance(info, dict):
        info = {}

    def clean_text(value):
        if value is None:
            return None
        value = str(value).strip()
        return value if value and value.lower() not in {"n/a", "none", "nan", "null"} else None

    fundamentals = {
        "trailing_pe": info.get("trailingPE"),
        "enterprise_to_ebitda": info.get("enterpriseToEbitda"),
        "return_on_equity": info.get("returnOnEquity"),
        "profit_margin": info.get("profitMargins"),
        "total_debt": info.get("totalDebt"),
        "total_cash": info.get("totalCash"),
        "ebitda": info.get("ebitda"),
        "sector": clean_text(info.get("sector")),
        "industry": clean_text(info.get("industry")),
        "country": clean_text(info.get("country")),
    }
    return cap, fundamentals


def _fetch_with_backoff(ticker, need_cap):
    """Appelle _fetch_fundamentals avec attentes croissantes en cas de rate limit."""
    for wait in (0,) + BACKOFF_STEPS:
        if wait:
            print(f"    rate limit : pause de {wait}s avant nouvel essai")
            time.sleep(wait)
        try:
            return _fetch_fundamentals(ticker, need_cap)
        except RateLimited:
            continue
    raise RateLimited(ticker)


def sync_and_download(start_date="2015-01-01", min_market_cap=500_000_000,
                      refresh_market_cap=False, only_tickers=None
):
    """Met a jour les metadonnees absentes et historise les prix sans effacer les tables.

    Reprenable : un titre dont la capitalisation est deja en base n'est pas
    reinterroge sur .info (sauf refresh_market_cap=True). Un titre bloque par
    la limitation Yahoo n'est jamais ecarte : il est simplement a retenter.

    only_tickers : liste optionnelle ; si fournie, seuls ces tickers sont traites.
    """
    stocks = load_europe_stocks().dropna(subset=["YahooTicker"]).copy()
    stocks["YahooTicker"] = stocks["YahooTicker"].astype(str).str.strip()
    stocks = stocks.drop_duplicates(subset="YahooTicker")

    unknown = []
    if only_tickers is not None:
        wanted = {t.strip() for t in only_tickers if t and t.strip()}
        stocks = stocks[stocks["YahooTicker"].isin(wanted)]
        unknown = sorted(wanted - set(stocks["YahooTicker"]))
        if unknown:
            print(f"{len(unknown)} tickers absents de la liste Europe "
                  f"(ignores) : {unknown[:10]}{'...' if len(unknown) > 10 else ''}")

    all_success = []
    failed = []
    to_retry = []
    below_threshold = []
    rate_streak = 0
    stop = False

    with get_connection() as conn:
        _ensure_stocks_metadata_columns(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT ticker,MAX(date) FROM stock_prices GROUP BY ticker")
            last_dates = dict(cur.fetchall())
            cur.execute("SELECT ticker,market_cap,sector,industry,country FROM stocks")
            meta = {row[0]: {"market_cap": row[1], "sector": row[2],
                             "industry": row[3], "country": row[4]}
                    for row in cur.fetchall()}

    pairs = _metadata_frame(stocks)
    total = len(pairs)
    print(f"{total} titres a traiter, lots de {BATCH_SIZE}.")

    for batch_start in range(0, total, BATCH_SIZE):
        if stop:
            break
        batch = pairs[batch_start:batch_start + BATCH_SIZE]

        # Titres connus et sous le seuil : inutile de les retelecharger.
        active = []
        for t, n in batch:
            known = meta.get(t, {})
            cap_known = known.get("market_cap")
            classification_complete = all(known.get(field) for field in ("sector", "industry", "country"))
            if (min_market_cap is not None and cap_known is not None
                    and float(cap_known) < min_market_cap and not refresh_market_cap
                    and classification_complete):
                below_threshold.append(t)
                continue
            active.append((t, n))
        tickers = [t for t, _ in active if t]
        print(f"\nLot {batch_start // BATCH_SIZE + 1} : "
              f"titres {batch_start + 1} a {batch_start + len(batch)} "
              f"({len(tickers)} a traiter)")
        if not tickers:
            continue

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
            to_retry.extend(tickers)
            print(f"  ECHEC telechargement du lot (a retenter) : {exc}")
            time.sleep(BACKOFF_STEPS[0] if _is_rate_limit(exc) else 5)
            continue

        for i, (ticker, name) in enumerate(active, start=1):
            prefix = f"  [{batch_start + i}/{total}] {ticker}"
            try:
                old_meta = meta.get(ticker, {})
                old_cap = old_meta.get("market_cap")
                need_cap = refresh_market_cap or old_cap is None
                need_info = (need_cap or any(
                    not old_meta.get(field) for field in ("sector", "industry", "country")
                ))
                cap = old_cap
                fundamentals = {}

                if need_info:
                    try:
                        _pause()
                        new_cap, fundamentals = _fetch_with_backoff(ticker, need_cap)
                        rate_streak = 0
                        if new_cap is not None:
                            cap = new_cap
                    except RateLimited:
                        rate_streak += 1
                        to_retry.append(ticker)
                        print(f"{prefix} rate limit persistant : a retenter (non rejete)")
                        if rate_streak >= MAX_RATE_LIMIT_STREAK:
                            print("\nArret : Yahoo bloque toujours. Relancez plus tard "
                                  "(le script reprend ou il s'est arrete).")
                            stop = True
                            break
                        continue
                    except Exception as exc:
                        print(f"{prefix} metadonnees indisponibles : {exc}")

                # Capitalisation inconnue : on ne conclut rien, on retentera.
                if cap is None:
                    to_retry.append(ticker)
                    print(f"{prefix} capitalisation inconnue : a retenter")
                    continue
                if min_market_cap is not None and float(cap) < min_market_cap:
                    below_threshold.append(ticker)
                    print(f"{prefix} ignore (capitalisation {float(cap):,.0f} sous le seuil)")
                    # Enregistre pour ne pas la relire au prochain lancement.
                    with get_connection() as conn, conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO stocks(ticker,name,market_cap,sector,industry,country) "
                            "VALUES(%s,%s,%s,%s,%s,%s) "
                            "ON CONFLICT(ticker) DO UPDATE SET name=EXCLUDED.name,"
                            "market_cap=COALESCE(EXCLUDED.market_cap,stocks.market_cap),"
                            "sector=COALESCE(EXCLUDED.sector,stocks.sector),"
                            "industry=COALESCE(EXCLUDED.industry,stocks.industry),"
                            "country=COALESCE(EXCLUDED.country,stocks.country)",
                            (ticker, name, cap, fundamentals.get("sector"),
                             fundamentals.get("industry"), fundamentals.get("country")),
                        )
                    continue

                with get_connection() as conn, conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO stocks(ticker,name,market_cap,trailing_pe,enterprise_to_ebitda,return_on_equity,profit_margin,total_debt,total_cash,ebitda,sector,industry,country) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT(ticker) DO UPDATE SET name=EXCLUDED.name,"
                        "market_cap=COALESCE(EXCLUDED.market_cap,stocks.market_cap),"
                        "trailing_pe=COALESCE(EXCLUDED.trailing_pe,stocks.trailing_pe),"
                        "enterprise_to_ebitda=COALESCE(EXCLUDED.enterprise_to_ebitda,stocks.enterprise_to_ebitda),"
                        "return_on_equity=COALESCE(EXCLUDED.return_on_equity,stocks.return_on_equity),"
                        "profit_margin=COALESCE(EXCLUDED.profit_margin,stocks.profit_margin),"
                        "total_debt=COALESCE(EXCLUDED.total_debt,stocks.total_debt),"
                        "total_cash=COALESCE(EXCLUDED.total_cash,stocks.total_cash),"
                        "ebitda=COALESCE(EXCLUDED.ebitda,stocks.ebitda),"
                        "sector=COALESCE(EXCLUDED.sector,stocks.sector),"
                        "industry=COALESCE(EXCLUDED.industry,stocks.industry),"
                        "country=COALESCE(EXCLUDED.country,stocks.country)",
                        (ticker, name, cap, fundamentals.get("trailing_pe"), fundamentals.get("enterprise_to_ebitda"),
                         fundamentals.get("return_on_equity"), fundamentals.get("profit_margin"), fundamentals.get("total_debt"),
                         fundamentals.get("total_cash"), fundamentals.get("ebitda"), fundamentals.get("sector"),
                         fundamentals.get("industry"), fundamentals.get("country")),
                    )

                subset = _extract(market_data, ticker)
                latest = last_dates.get(ticker)

                if latest is not None:
                    from_date = (pd.Timestamp(latest) - timedelta(days=OVERLAP_DAYS)).date()
                    if _adjustment_changed(subset, ticker, from_date):
                        print(f"{prefix} ajustement modifie : historique complet retelecharge")
                        _pause()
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

        if not stop and batch_start + BATCH_SIZE < total:
            print(f"  pause de {PAUSE_BETWEEN_BATCHES}s avant le lot suivant")
            time.sleep(PAUSE_BETWEEN_BATCHES)

    # Apres un arret premature (rate limit), les titres non traites restent a retenter.
    if stop:
        processed = set(all_success) | set(failed) | set(to_retry) | set(below_threshold)
        untouched = [t for t, _ in pairs if t not in processed]
        to_retry.extend(untouched)

    print(f"\nSous le seuil de capitalisation : {len(below_threshold)}")
    print(f"A retenter (rate limit / capitalisation inconnue) : {len(to_retry)}")
    return len(all_success), failed + to_retry


# ---------------------------------------------------------------------------
# Reprise depuis un fichier texte
# ---------------------------------------------------------------------------
def _read_ticker_file(path):
    """Lit un fichier de tickers : un par ligne, ou une liste type ['A', 'B']."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    for sep in (",", ";", "[", "]", "'", '"'):
        raw = raw.replace(sep, " ")
    # dedoublonne en conservant l'ordre
    return list(dict.fromkeys(raw.split()))


def _write_ticker_file(path, tickers):
    """Ecrit un ticker par ligne."""
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(tickers))


def retry_from_file(path=RETRY_FILE, **kwargs):
    """Relance la synchro sur les tickers de `path` et reecrit le fichier
    avec ceux qui restent en echec ou a retenter."""
    try:
        tickers = _read_ticker_file(path)
    except FileNotFoundError:
        print(f"Fichier {path} introuvable.")
        return 0, []
    if not tickers:
        print(f"{path} est vide : rien a retenter.")
        return 0, []

    print(f"{len(tickers)} tickers lus dans {path}.")
    n_ok, remaining = sync_and_download(only_tickers=tickers, **kwargs)

    remaining = list(dict.fromkeys(remaining))  # dedoublonnage
    _write_ticker_file(path, remaining)
    print(f"\n{n_ok} reussis. {len(remaining)} restent dans {path}.")
    return n_ok, remaining


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "retry":
        retry_from_file()
    else:
        n_ok, n_failed = sync_and_download()
        print(f"\n{n_ok} titres synchronises, {len(n_failed)} en echec ou a retenter.")
        if n_failed:
            _write_ticker_file(RETRY_FILE, list(dict.fromkeys(n_failed)))
            print(f"Liste ecrite dans {RETRY_FILE} (relancer avec : python sync_prices.py retry)")