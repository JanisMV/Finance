#!/usr/bin/env python3
"""Clean a European equities export and derive Yahoo Finance symbols."""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

DELIMITERS = [",", ";", "\t", "|", "^"]
ALIASES = {
    "name": "Name", "company name": "Name", "company": "Name", "security name": "Name",
    "isin": "ISIN", "symbol": "Symbol", "ticker symbol": "Symbol",
    "yahoo ticker": "YahooTicker", "yahoo symbol": "YahooTicker",
    "yahoo ticker symbol": "YahooTicker", "ticker": "YahooTicker",
    "exchange": "Exchange", "market": "Exchange", "sector": "Sector", "country": "Country",
    "currency": "Currency", "quote currency": "Currency",
}
# More specific place names are tested before broad exchange-family terms.
EXCHANGE_SUFFIXES = [
    (r"amsterdam|netherlands|dutch", ".AS"),
    (r"paris|france|french", ".PA"),
    (r"brussels|belgium|belgian", ".BR"),
    (r"milan|italy|italian", ".MI"),
    (r"lisbon|portugal|portuguese", ".LS"),
    (r"dublin|ireland|irish", ".IR"),
    (r"luxembourg", ".LU"),
    (r"oslo|norway|norwegian", ".OL"),
    (r"copenhagen|denmark|danish", ".CO"),
    (r"stockholm|sweden|swedish", ".ST"),
    (r"helsinki|finland|finnish", ".HE"),
    (r"vienna|austria|austrian", ".VI"),
    (r"xetra|frankfurt|germany|german", ".DE"),
    (r"switzerland|swiss|zurich|sixa", ".SW"),
    (r"london|united kingdom|\buk\b|british", ".L"),
    (r"madrid|spain|spanish", ".MC"),
    (r"warsaw|poland|polish", ".WA"),
    (r"athens|greece|greek", ".AT"),
    (r"prague|czech", ".PR"),
    (r"budapest|hungary|hungarian", ".BD"),
    (r"bucharest|romania|romanian", ".RO"),
    (r"istanbul|turkey|turkish", ".IS"),
    (r"riga|latvia|latvian", ".RG"),
    (r"tallinn|estonia|estonian", ".TL"),
    (r"vilnius|lithuania|lithuanian", ".VS"),
]
# Exchange suffixes used for EUR-denominated European listings. A suffix is required
# even when the feed currency says EUR: Euronext's Global Equity segment includes
# foreign issuers whose shares merely trade in EUR, not European ordinary shares.
EUR_SUFFIXES = {".PA", ".AS", ".BR", ".LS", ".MI", ".MC", ".DE", ".F", ".VI", ".HE", ".IR", ".AT", ".LU"}

ISIN_SUFFIXES = {
    "NL": ".AS", "FR": ".PA", "BE": ".BR", "IT": ".MI", "PT": ".LS",
    "IE": ".IR", "NO": ".OL", "DK": ".CO", "SE": ".ST", "FI": ".HE",
    "AT": ".VI", "DE": ".DE", "CH": ".SW", "GB": ".L", "LU": ".DE",
    "ES": ".MC", "PL": ".WA", "GR": ".AT", "CZ": ".PR", "HU": ".BD",
    "RO": ".RO", "TR": ".IS", "LV": ".RG", "EE": ".TL", "LT": ".VS",
    "US": "", "CA": "", "BM": "", "KY": "", "JE": ".L", "GG": ".L",
}


def decode_file(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeError(f"Could not decode {path}")


def norm_header(value: str) -> str:
    return " ".join(value.replace("\ufeff", "").strip().lower().replace("_", " ").split())


def find_header(lines: list[str]) -> tuple[int, str, list[str]]:
    best = None
    for line_no, line in enumerate(lines):
        if not line.strip():
            continue
        for delim in DELIMITERS:
            try:
                fields = next(csv.reader([line], delimiter=delim, strict=True))
            except (csv.Error, StopIteration):
                continue
            normalized = [norm_header(x) for x in fields]
            recognized = sum(x in ALIASES for x in normalized)
            has_name = any(ALIASES.get(x) == "Name" for x in normalized)
            has_ticker = any(ALIASES.get(x) in ("YahooTicker", "Symbol") for x in normalized)
            score = recognized + 2 * has_name + 2 * has_ticker + (1 if len(fields) > 1 else 0)
            if recognized >= 2 and has_name and has_ticker and (best is None or score > best[0]):
                best = (score, line_no, delim, fields)
    if best is None:
        raise ValueError("Could not locate a header containing a name and ticker/symbol column")
    return best[1], best[2], best[3]


def suffix_for(exchange: str, isin: str) -> str | None:
    text = exchange.casefold()
    for pattern, suffix in EXCHANGE_SUFFIXES:
        if re.search(pattern, text):
            return suffix.strip()
    country = isin.strip().upper()[:2]
    # These generic feed buckets include listings from many home countries; issuer ISIN
    # provides a better suffix clue than the broad vendor category label.
    if "global equity market" in text and country in ISIN_SUFFIXES:
        return ISIN_SUFFIXES[country]
    # Broad trading-category labels (e.g. after-hours / EuroTLX) do not identify a venue;
    # use issuer's ISIN country only as a fallback.
    country = isin.strip().upper()[:2]
    return ISIN_SUFFIXES.get(country)


HOME_MARKETS = {
    "NL": (r"amsterdam|netherlands|dutch", "EUR"),
    "FR": (r"paris|france|french", "EUR"),
    "BE": (r"brussels|belgium|belgian", "EUR"),
    "IT": (r"milan|italy|italian", "EUR"),
    "PT": (r"lisbon|portugal|portuguese", "EUR"),
    "IE": (r"dublin|ireland|irish", "EUR"),
    "NO": (r"oslo|norway|norwegian", "NOK"),
    "DK": (r"copenhagen|denmark|danish", "DKK"),
    "SE": (r"stockholm|sweden|swedish", "SEK"),
    "FI": (r"helsinki|finland|finnish", "EUR"),
    "AT": (r"vienna|austria|austrian", "EUR"),
    "DE": (r"xetra|frankfurt|germany|german", "EUR"),
    "CH": (r"switzerland|swiss|zurich|sixa", "CHF"),
    "GB": (r"london|united kingdom|\buk\b|british", "GBX"),
    "ES": (r"madrid|spain|spanish", "EUR"),
    "PL": (r"warsaw|poland|polish", "PLN"),
    "GR": (r"athens|greece|greek", "EUR"),
    "CZ": (r"prague|czech", "CZK"),
    "HU": (r"budapest|hungary|hungarian", "HUF"),
    "RO": (r"bucharest|romania|romanian", "RON"),
    "TR": (r"istanbul|turkey|turkish", "TRY"),
    "LV": (r"riga|latvia|latvian", "EUR"),
    "EE": (r"tallinn|estonia|estonian", "EUR"),
    "LT": (r"vilnius|lithuania|lithuanian", "EUR"),
    "LU": (r"luxembourg", "EUR"),
}


def venue_rank(exchange: str, isin: str, currency: str) -> tuple[int, int, int]:
    text = exchange.casefold()
    prefix = isin[:2].upper()
    home = HOME_MARKETS.get(prefix)
    matches_home = bool(home and re.search(home[0], text))
    currency_ok = bool(home and currency.strip().upper() in {home[1], "GBX" if home[1] == "GBP" else home[1]})
    if "trading after hours" in text:
        tier = 7
    elif "eurotlx" in text:
        tier = 6
    elif "global equity market" in text:
        tier = 5
    elif any(term in text for term in ("growth", "expand", "access", "alternext")):
        tier = 1
    elif text.strip():
        tier = 0
    else:
        tier = 3
    # Home venue and quote currency are only tie-breakers to a real venue tier.
    return tier, 0 if matches_home else 1, 0 if currency_ok else 1


def data_richness(cells: list[str], headers: list[str]) -> int:
    score = 0
    for name, value in zip(headers, cells):
        key = name.casefold()
        if value.strip() and value.strip() != "-" and any(
            term in key for term in ("market cap", "price", "volume", "turnover", "value", "shares")
        ):
            score += 1
    return score


def clean(input_path: Path, output_path: Path) -> dict:
    text, encoding = decode_file(input_path)
    lines = text.splitlines()
    header_line, delimiter, original_headers = find_header(lines)
    headers = [str(h).strip().replace("\ufeff", "") for h in original_headers]
    canonical = [ALIASES.get(norm_header(h), h) for h in headers]
    unique_headers, keep_indices, seen_headers = [], [], set()
    for i, name in enumerate(canonical):
        if name not in seen_headers:
            seen_headers.add(name); unique_headers.append(name); keep_indices.append(i)
    symbol_idx = next((i for i, name in enumerate(unique_headers) if name == "Symbol"), None)
    if symbol_idx is None:
        symbol_idx = next((i for i, name in enumerate(unique_headers) if name == "YahooTicker"), None)
    if symbol_idx is None:
        raise ValueError("No YahooTicker, Ticker, or Symbol column is available")
    exchange_idx = next((i for i, name in enumerate(unique_headers) if name == "Exchange"), None)
    isin_idx = next((i for i, name in enumerate(unique_headers) if name == "ISIN"), None)
    currency_idx = next((i for i, name in enumerate(unique_headers) if name.casefold() == "currency"), None)
    existing_yahoo_idx = next((i for i, name in enumerate(unique_headers) if name == "YahooTicker"), None)

    parsed = []
    drop_counts = Counter()
    rows_seen = 0
    reader = csv.reader(io.StringIO("\n".join(lines[header_line + 1:]), newline=""), delimiter=delimiter, strict=True)
    for row in reader:
        if not row or all(not cell.strip() for cell in row):
            drop_counts["empty_rows"] += 1; continue
        rows_seen += 1
        if len(row) != len(headers):
            drop_counts["wrong_column_count_or_junk_line"] += 1; continue
        cells = [row[i].strip() for i in keep_indices]
        if not cells[symbol_idx].strip():
            drop_counts["missing_ticker"] += 1; continue
        parsed.append(cells)

    candidates = []
    exchange_counts, unmapped = Counter(), Counter()
    filter_drop_counts = Counter()
    for ordinal, cells in enumerate(parsed):
        symbol = cells[symbol_idx].strip()
        isin = cells[isin_idx].strip().upper() if isin_idx is not None else ""
        exchange = cells[exchange_idx].strip() if exchange_idx is not None else ""
        currency = cells[currency_idx].strip() if currency_idx is not None else ""
        base = symbol
        match = re.match(r"^[124]([A-Za-z][A-Za-z0-9.^-]*)$", base)
        vendor_market = exchange.casefold()
        if match and any(x in vendor_market for x in ("trading after hours", "eurotlx", "global equity market")):
            base = match.group(1)
        suffix = suffix_for(exchange, isin)
        prefix = isin[:2].upper()
        home_info = HOME_MARKETS.get(prefix)
        if home_info and re.search(home_info[0], exchange.casefold()) and prefix in ISIN_SUFFIXES:
            suffix = ISIN_SUFFIXES[prefix]
        exchange_counts[exchange] += 1
        if suffix is None:
            unmapped[exchange] += 1
            ticker = cells[existing_yahoo_idx].strip() if existing_yahoo_idx is not None else base
        else:
            base = re.sub(r"\.(AS|PA|DE|SW|L|MI|MC|BR|LS|ST|OL|CO|HE|VI|IR|WA|AT|PR|BD|RO|IS|RG|TL|VS)$", "", base, flags=re.I)
            ticker = base + suffix
        # EUR quote currency is necessary but not sufficient: Euronext Global
        # Equity is a trading segment for foreign issuers, not a eurozone listing.
        # Exclude that segment and US-domiciled issuers even when quoted in EUR.
        if "global equity market" in exchange.casefold():
            filter_drop_counts["non_European_global_equity_segment"] += 1
            continue
        if isin[:2].upper() == "US":
            filter_drop_counts["non_European_US_issuer"] += 1
            continue
        # Require a recognized eurozone listing suffix and EUR quote currency.
        # If Currency is absent, the recognized suffix itself is the fallback.
        suffix_match = re.search(r"\.([A-Za-z]+)$", ticker)
        ticker_suffix = ("." + suffix_match.group(1).upper()) if suffix_match else ""
        if currency_idx is not None:
            if currency.strip().upper() != "EUR":
                filter_drop_counts["non_EUR_currency"] += 1
                continue
        elif ticker_suffix not in EUR_SUFFIXES:
            filter_drop_counts["non_EUR_or_unmapped_suffix"] += 1
            continue
        if ticker_suffix not in EUR_SUFFIXES:
            filter_drop_counts["non_eurozone_or_missing_suffix"] += 1
            continue

        name_text = cells[next((i for i, h in enumerate(unique_headers) if h == "Name"), 0)].strip().upper()
        symbol_text = symbol.strip().upper()
        # Euronext Access symbols prefixed ML are mostly illiquid micro-caps/products;
        # preserve Michelin's ordinary ticker exactly "ML". Explicit warrants/BSA,
        # Italian W* warrants, and entries lacking a regular ticker suffix are excluded.
        is_ml_access = symbol_text.startswith("ML") and len(symbol_text) > 2
        is_warrant = (
            bool(re.search(r"\b(WARRANTS?|BSA|BS\s*\d*|BON[S]? DE SOUSCRIPTION)\b", name_text))
            or bool(re.search(r"(?:BS|BSA)\d*$", symbol_text))
            or (ticker_suffix == ".MI" and symbol_text.startswith("W"))
        )
        if is_ml_access:
            filter_drop_counts["ML_prefix_microcap_or_product"] += 1
            continue
        if is_warrant:
            filter_drop_counts["warrant_or_subscription_right"] += 1
            continue
        if existing_yahoo_idx is not None:
            cells[existing_yahoo_idx] = ticker
        else:
            cells.append(ticker)
        venue = venue_rank(exchange, isin, currency)
        # Compare primary-market status first, then quote-data completeness, then stable input order.
        candidates.append((venue, -data_richness(cells, unique_headers + ([] if existing_yahoo_idx is not None else ["YahooTicker"])), ordinal, cells, ticker, isin, exchange))

    ticker_counts = Counter(c[4].casefold() for c in candidates)
    ticker_labels = {}
    for c in candidates:
        ticker_labels.setdefault(c[4].casefold(), c[4])
    top_duplicates = [(ticker_labels[k], n) for k, n in ticker_counts.most_common() if n > 1][:15]

    kept, kept_tickers, kept_isins = [], {}, {}
    removed_reasons = Counter()
    resolved_examples = []
    for venue, richness, ordinal, cells, ticker, isin, exchange in sorted(candidates):
        tkey = ticker.casefold()
        ikey = isin.casefold() if isin else ""
        collision_ticker = tkey in kept_tickers
        collision_isin = bool(ikey and ikey in kept_isins)
        if collision_ticker or collision_isin:
            reason = "duplicate YahooTicker" if collision_ticker else "duplicate ISIN"
            removed_reasons[reason] += 1
            primary = kept_tickers[tkey] if collision_ticker else kept_isins[ikey]
            def brief(item):
                return {"Symbol": item[3][symbol_idx], "YahooTicker": item[4], "ISIN": item[5], "Exchange": item[6]}
            resolved_examples.append({"kept": brief(primary), "dropped": brief((venue, richness, ordinal, cells, ticker, isin, exchange)), "reason": reason})
            continue
        kept.append((venue, richness, ordinal, cells, ticker, isin, exchange))
        kept_tickers[tkey] = kept[-1]
        if ikey:
            kept_isins[ikey] = kept[-1]

    def example_rank(ex):
        market = ex["dropped"]["Exchange"].casefold()
        if "trading after hours" in market: return 0
        if "eurotlx" in market: return 1
        if "global equity market" in market: return 2
        return 3
    resolved_examples.sort(key=lambda ex: (example_rank(ex), ex["dropped"]["Symbol"]))
    resolved_examples = resolved_examples[:5]
    output_rows = [c[3] for c in sorted(kept, key=lambda x: x[2])]
    out_headers = unique_headers[:]
    if existing_yahoo_idx is None:
        out_headers.append("YahooTicker")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        writer.writerow(out_headers); writer.writerows(output_rows)
    return {"encoding": encoding, "delimiter": delimiter, "header_line": header_line + 1,
            "source_columns": headers, "output_columns": out_headers, "rows_seen": rows_seen,
            "rows_written": len(output_rows), "drop_counts": dict(drop_counts),
            "filter_drop_counts": dict(filter_drop_counts),
            "rows_in": len(parsed), "removed": len(candidates) - len(kept),
            "removed_reasons": dict(removed_reasons), "top_duplicates": top_duplicates,
            "examples": resolved_examples, "exchange_counts": exchange_counts,
            "unmapped_exchanges": unmapped}

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="/mnt/user-data/uploads/europe_stocks.csv", help="input CSV path")
    parser.add_argument("-o", "--output", help="output CSV path (default: europe_stocks_clean.csv beside input)")
    args = parser.parse_args()
    source = Path(args.input)
    destination = Path(args.output) if args.output else Path(__file__).with_name("europe_stocks_clean.csv")
    try:
        result = clean(source, destination)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr); return 2
    print(f"Input: {source}\nOutput: {destination}")
    print(f"Encoding: {result['encoding']}; delimiter: {result['delimiter']!r}; header line: {result['header_line']}")
    print(f"Columns before: {result['source_columns']}\nColumns after: {result['output_columns']}")
    print(f"Rows examined: {result['rows_seen']}; written: {result['rows_written']}; drops: {result['drop_counts']}")
    print(f"Rows in: {result['rows_in']}; policy-filter drops: {result['filter_drop_counts']}; duplicates removed: {result['removed']} ({result['removed_reasons']}); rows out: {result['rows_written']}")
    print("Top 15 duplicated YahooTickers (pre-dedup frequency):")
    for ticker, count in result["top_duplicates"]: print(f"  {ticker}: {count}")
    print("Resolved groups (kept vs dropped):")
    for example in result["examples"]: print(f"  kept={example['kept']} dropped={example['dropped']} reason={example['reason']}")
    print("Yahoo suffix map: Amsterdam .AS, Paris .PA, Xetra/Frankfurt .DE, Swiss .SW, London .L, Milan .MI, Madrid .MC, Brussels .BR, Lisbon .LS, Stockholm .ST, Oslo .OL, Copenhagen .CO, Helsinki .HE, Vienna .VI, Dublin .IR, Warsaw .WA, Athens .AT, Prague .PR, Budapest .BD (other supported venues included in script).")
    print("Exchange rows by label:")
    for exchange, count in result["exchange_counts"].most_common(): print(f"  {exchange}: {count}")
    print(f"Unmapped exchanges: {dict(result['unmapped_exchanges'])}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
