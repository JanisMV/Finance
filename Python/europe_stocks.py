import pandas as pd


def create_stock_universe(
    input_file="euronext_raw.csv",
    output_file="europe_stocks.csv",
    markets=None,
    exclude_special_products=True
):
    """
    Construit l'univers d'actions Euronext.

    Returns:
        df (DataFrame)
    """

    if markets is None:
        markets = [
            "Euronext Paris",
            "Euronext Amsterdam",
            "Euronext Brussels",
            "Euronext Lisbon",
            "Euronext Milan",
            "Euronext Dublin"
        ]

    # =====================================================
    # CHARGEMENT
    # =====================================================

    df = pd.read_csv(
        input_file,
        sep=";",
        engine="python"
    )

    # =====================================================
    # NETTOYAGE
    # =====================================================

    df = df[
        df["Name"].notna()
    ]

    # =====================================================
    # FILTRE MARCHES
    # =====================================================

    df = df[
        df["Market"].isin(markets)
    ]

    # =====================================================
    # EXCLUSION WARRANTS / DROITS
    # =====================================================

    if exclude_special_products:

        bad_keywords = [
            "WARRANT",
            "WARR",
            "BSA",
            "BSAAU",
            "BSAA",
            "BSAANE",
            "RIGHT",
            "DROIT",
            "PREF",
            "TREAS",
            "AFTER HOURS"
        ]

        mask = ~df["Name"].str.upper().str.contains(
            "|".join(bad_keywords),
            na=False
        )

        df = df[mask]

    # =====================================================
    # SUPPRESSION DOUBLONS
    # =====================================================

    df = df.drop_duplicates(
        subset="ISIN"
    )

    # =====================================================
    # TICKERS YAHOO
    # =====================================================

    market_suffix = {
        "Euronext Paris": ".PA",
        "Euronext Amsterdam": ".AS",
        "Euronext Brussels": ".BR",
        "Euronext Lisbon": ".LS",
        "Euronext Milan": ".MI",
        "Euronext Dublin": ".IR",
        "Oslo Børs": ".OL"
    }

    df["YahooTicker"] = (
        df["Symbol"].astype(str)
        + df["Market"].map(market_suffix)
    )

    # =====================================================
    # COLONNES
    # =====================================================

    df = df[
        [
            "Name",
            "ISIN",
            "Symbol",
            "YahooTicker",
            "Market",
            "Currency",
            "Volume"
        ]
    ]

    # =====================================================
    # SAUVEGARDE
    # =====================================================

    df.to_csv(
        output_file,
        index=False
    )

    print(f"{len(df)} actions conservées")

    return df