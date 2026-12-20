import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import warnings
from pathlib import Path
import rpo_engine as rpo


"""
Coucou c'est Gemini!

Anki

Ajouter bilan et compte de résultat des entreprises -> plus ou moins fait avec ROE mais vraiment CLARIFIER tout ce bordel

Factset récupérer tous les antécédents ?

ATTENTION A CAUSE DES 5 ANS LES JEUNES BOITES (Energyvison) SE FONT BZ LE CUL

Crée nouveau score BETA ALPHA EBITDA ROE ect...

Markowitz et Hierarchical Risk Parity -> comprendre (on utilise HRP mais en version un peu pté)

Y A BIEN DEDOUBLEMENT DES PROPAL DE PONDERATIONS et name et ticker sont au milieu dans les tableaux de résultat ??

Réflechir à quand est ce qu'on change les investissements ? Toutes les semaines ? Si cest positif ? Bizarre...

MONTECARLO -> aussi sur les coefficients de calcul du globalscore
notamment, via les matrices de corrélations, le nombre/les proportions en fonction du classement et des plus independantes
backtest sur n'importe quelle date et comparer un benchmark
"""

BASE_DIR = Path(__file__).parent
LOGO = BASE_DIR / "LOGO.png"

warnings.filterwarnings("ignore")

st.set_page_config(
    page_title="Finance Analyzer",
    page_icon=str(LOGO),
    layout="wide"
)


# ==================================================
# SESSION
# ==================================================

if "tickers" not in st.session_state:
    st.session_state.tickers = []

if "donnees" not in st.session_state:
    st.session_state.donnees = {}

if "types_actifs" not in st.session_state:
    st.session_state.types_actifs = {}

if "derniere_recherche" not in st.session_state:
    st.session_state.derniere_recherche = ""

# ==================================================
# TITRE
# ==================================================

col1, col2 = st.columns([1, 12])

with col1:
    st.image(str(LOGO), width=90)

with col2:
    st.markdown(
        "<h1 style='margin-top:15px;'>Finance Analyzer</h1>",
        unsafe_allow_html=True
    )

# ==================================================
# ==================================================
# ONGLETS
# ==================================================

# Remplacer la ligne des onglets existante par :
tab_recherche, tab_rpo = st.tabs([
    "Recherche", "Recherche Portfolio Optimisé"
])

# ==================================================
# RECHERCHE
# ==================================================

with tab_recherche:

    st.header("Recherche")

    recherche = st.text_input("Nom d'un actif, indice, ETF...")

    if recherche != st.session_state.derniere_recherche:
        st.session_state.derniere_recherche = recherche

    if recherche:
        try:
            search = yf.Search(recherche)
            resultats = search.quotes[:20]

            choix = {}
            types_trouves = {}
            result_rows = []
            sql_metadata = {}
            try:
                search_stocks = rpo.load_stocks_from_db()
                if search_stocks is not None and "YahooTicker" in search_stocks.columns:
                    metadata_columns = [c for c in ["sector", "industry", "country"]
                                        if c in search_stocks.columns]
                    if metadata_columns:
                        search_stocks = search_stocks.drop_duplicates(subset="YahooTicker")
                        sql_metadata = search_stocks.set_index("YahooTicker")[metadata_columns].to_dict("index")
            except Exception:
                pass

            for r in resultats:
                symbole = r.get("symbol", "N/A")
                nom = r.get("shortname", r.get("longname", "N/A"))
                typ = r.get("quoteType", "N/A")
                texte = f"{symbole} | {typ} | {nom}"
                choix[texte] = symbole
                types_trouves[symbole] = typ
                db_info = sql_metadata.get(symbole, {})
                result_rows.append({
                    "Ticker": symbole,
                    "Type": typ,
                    "Nom": nom,
                    "Sector": db_info.get("sector") or r.get("sectorDisp") or r.get("sector") or "N/A",
                    "Industry": db_info.get("industry") or r.get("industryDisp") or r.get("industry") or "N/A",
                    "Country": db_info.get("country") or r.get("country") or "N/A",
                })

            st.dataframe(pd.DataFrame(result_rows), use_container_width=True, hide_index=True)
            selection = st.multiselect("Résultats", list(choix.keys()))

            if st.button("Ajouter sélection"):
                for s in selection:
                    ticker = choix[s]
                    if ticker not in st.session_state.tickers:
                        st.session_state.tickers.append(ticker)
                    if ticker in types_trouves and types_trouves[ticker] != "N/A":
                        st.session_state.types_actifs[ticker] = types_trouves[ticker]

        except Exception as e:
            st.error(str(e))

    # ==================================================
    # SELECTION
    # ==================================================

    st.header("Actifs sélectionnés")

    if len(st.session_state.tickers) == 0:
        st.info("Aucun actif sélectionné.")
    else:
        tickers_selectionnes = st.multiselect(
            "Actifs sélectionnés",
            st.session_state.tickers,
            default=st.session_state.tickers
        )
        st.session_state.tickers = tickers_selectionnes

    # ==================================================
    # PARAMETRES
    # ==================================================

    annees = st.number_input(
        "Nombre d'années",
        min_value=1,
        max_value=100,
        value=10
    )

    # ==================================================
    # ANALYSE
    # ==================================================

    if st.button("Analyser"):
        if len(st.session_state.tickers) == 0:
            st.warning("Ajoute au moins un actif avant de lancer l'analyse.")
        else:
            donnees = {}
            progress = st.progress(0)
            total = len(st.session_state.tickers)

            for i, ticker in enumerate(st.session_state.tickers):
                try:
                    data = yf.download(
                        ticker,
                        period=f"{annees}y",
                        auto_adjust=False,
                        progress=False
                    )
                    if not data.empty:
                        if isinstance(data.columns, pd.MultiIndex):
                            adj_level = next(
                                (level for level in range(data.columns.nlevels)
                                 if "Adj Close" in data.columns.get_level_values(level)),
                                None,
                            )
                            close_level = next(
                                (level for level in range(data.columns.nlevels)
                                 if "Close" in data.columns.get_level_values(level)),
                                None,
                            )
                            adjusted = (data.xs("Adj Close", axis=1, level=adj_level).squeeze()
                                        if adj_level is not None else None)
                            raw_close = (data.xs("Close", axis=1, level=close_level).squeeze()
                                         if close_level is not None else None)
                        else:
                            adjusted = data["Adj Close"] if "Adj Close" in data.columns else None
                            raw_close = data["Close"] if "Close" in data.columns else None
                        prices = adjusted if adjusted is not None else raw_close
                        if prices is not None:
                            if isinstance(prices, pd.DataFrame):
                                prices = prices.iloc[:, 0]
                            if adjusted is not None and raw_close is not None:
                                if isinstance(raw_close, pd.DataFrame):
                                    raw_close = raw_close.iloc[:, 0]
                                prices = prices.combine_first(raw_close)
                            donnees[ticker] = prices.squeeze()
                except Exception:
                    pass

                progress.progress((i + 1) / total)

            st.session_state.donnees = donnees
            st.success("Analyse terminée")

    # ==================================================
    # CALCULS & FIGURES
    # ==================================================

    if len(st.session_state.donnees) > 0:

        donnees = st.session_state.donnees

        fig_brut = go.Figure()
        for ticker, close in donnees.items():
            fig_brut.add_trace(
                go.Scatter(
                    x=close.index,
                    y=close.values,
                    mode="lines",
                    name=ticker
                )
            )
        fig_brut.update_layout(
            title="Évolution des prix",
            hovermode="x unified"
        )

        fig_base100 = None
        fig_corr = None

        if len(donnees) > 1:
            date_commune = max(
                serie.index.min() for serie in donnees.values()
            )

            fig_base100 = go.Figure()
            series_communes = {}

            for ticker, close in donnees.items():
                close_commune = close.loc[date_commune:].dropna()
                series_communes[ticker] = close_commune
                normalise = (close_commune / close_commune.iloc[0]) * 100

                fig_base100.add_trace(
                    go.Scatter(
                        x=normalise.index,
                        y=normalise.values,
                        mode="lines",
                        name=ticker
                    )
                )

            fig_base100.update_layout(
                title="Base 100",
                hovermode="x unified"
            )

            prix = pd.DataFrame(series_communes).dropna()
            rendements = prix.pct_change().dropna()
            correlation = rendements.corr()

            fig_corr = px.imshow(
                correlation,
                text_auto=".2f",
                color_continuous_scale="RdYlGn",
                zmin=-1,
                zmax=1
            )
            fig_corr.update_layout(title="Corrélation des rendements")

        perf_annuelles = pd.DataFrame()
        for ticker, close in donnees.items():
            annual_close = close.resample("YE").last()
            annual_returns = annual_close.pct_change() * 100
            perf_annuelles[ticker] = annual_returns

        perf_annuelles.index = perf_annuelles.index.year
        perf_annuelles = perf_annuelles.dropna(how="all")

        fig_perf = go.Figure()
        for column in perf_annuelles.columns:
            fig_perf.add_trace(
                go.Bar(
                    x=perf_annuelles.index,
                    y=perf_annuelles[column],
                    name=column
                )
            )
        fig_perf.update_layout(
            title="Performances annuelles (%)",
            barmode="group"
        )

        risk_free_rate = 0.02
        rf_daily = (1.0 + risk_free_rate) ** (1.0 / 252.0) - 1.0

        stats = []
        for ticker, close in donnees.items():
            close = close.dropna()
            returns = close.pct_change().dropna()
            excess_returns = returns - rf_daily

            nb_annees = (close.index[-1] - close.index[0]).days / 365.25
            cagr = (
                ((close.iloc[-1] / close.iloc[0]) ** (1 / nb_annees)) - 1
            ) * 100 if nb_annees > 0 else 0.0

            vol_daily = returns.std(ddof=1)
            volatilite_ann = vol_daily * (252 ** 0.5)
            volatilite_pct = volatilite_ann * 100

            sharpe = (
                (excess_returns.mean() / vol_daily) * (252 ** 0.5)
                if pd.notna(vol_daily) and vol_daily > 0 else None
            )

            cumulative_max = close.cummax()
            drawdown = (close / cumulative_max) - 1
            max_drawdown = drawdown.min() * 100  # reste négatif (ex: -25.40 %)

            # Vrai Sortino : semi-déviation autour de rf_daily sur l'ensemble des N jours
            downside_diff = np.minimum(0.0, excess_returns)
            downside_dev_daily = np.sqrt(np.mean(np.square(downside_diff)))
            sortino = (
                (excess_returns.mean() / downside_dev_daily) * (252 ** 0.5)
                if pd.notna(downside_dev_daily) and downside_dev_daily > 0 else None
            )

            calmar = (
                cagr / abs(max_drawdown)
                if max_drawdown != 0 else None
            )

            stats.append({
                "Ticker": ticker,
                "CAGR (%)": round(cagr, 2),
                "Volatilité (%)": round(volatilite_pct, 2),
                "Sharpe": round(sharpe, 2) if sharpe is not None else None,
                "Max Drawdown (%)": round(max_drawdown, 2),
                "Sortino": round(sortino, 2) if sortino is not None else None,
                "Calmar": round(calmar, 2) if calmar is not None else None
            })
            
        stats_df = pd.DataFrame(stats)

        # ==================================================
        st.header("Dashboard")

        if len(donnees) > 1:
            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Comparaison en base 100 à la date commune la plus récente")
                st.plotly_chart(fig_base100, use_container_width=True, key="dash_base100")

            with col2:
                st.subheader("Corrélations")
                st.plotly_chart(fig_corr, use_container_width=True, key="dash_corr")

            col3, col4 = st.columns(2)

            with col3:
                titre_col, radio_col = st.columns([2, 5])

                with titre_col:
                    st.subheader("Actif sélectionné")

                with radio_col:
                    st.write("")
                    ticker_selectionne = st.radio(
                        "",
                        list(donnees.keys()),
                        horizontal=True,
                        label_visibility="collapsed",
                        key="dash_radio_actif"
                    )

                serie = donnees[ticker_selectionne]

                fig_indiv = go.Figure()
                fig_indiv.add_trace(
                    go.Scatter(
                        x=serie.index,
                        y=serie.values,
                        mode="lines",
                        name=ticker_selectionne
                    )
                )
                fig_indiv.update_layout(title=ticker_selectionne)
                st.plotly_chart(fig_indiv, use_container_width=True, key="dash_indiv")

            with col4:
                st.subheader("Performances annuelles")
                st.plotly_chart(fig_perf, use_container_width=True, key="dash_perf_multi")

        else:
            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Courbe brute")
                st.plotly_chart(fig_brut, use_container_width=True, key="dash_brut_single")

            with col2:
                st.subheader("Performances annuelles")
                st.plotly_chart(fig_perf, use_container_width=True, key="dash_perf_single")

        st.subheader("Statistiques avancées")
        st.dataframe(
            stats_df,
            use_container_width=True,
            hide_index=True
        )

# ==================================================
# RECHERCHE PORTFOLIO OPTIMISÉ
# ==================================================

with tab_rpo:

    st.header("Recherche Portfolio Optimisé")

    if "rpo_stocks_df" not in st.session_state:
        st.session_state.rpo_stocks_df = None
    if "rpo_tickers_filter" not in st.session_state:
        st.session_state.rpo_tickers_filter = None
    if "rpo_metrics_df" not in st.session_state:
        st.session_state.rpo_metrics_df = None
    if "rpo_rankings" not in st.session_state:
        st.session_state.rpo_rankings = {}
    if "rpo_exclusions" not in st.session_state:
        st.session_state.rpo_exclusions = None
    if "rpo_global_df" not in st.session_state:
        st.session_state.rpo_global_df = None
    if "rpo_hrp_selected" not in st.session_state:
        st.session_state.rpo_hrp_selected = None
    if "rpo_hrp_corr" not in st.session_state:
        st.session_state.rpo_hrp_corr = None

    # 1. Source des actions depuis la base SQL `stocks`
    st.subheader("1. Univers d'actions (SQL)")
    st.caption("Les actions et historiques proviennent directement de la base SQL (`stocks` & `stock_prices`).")

    if st.button("Charger toutes les actions SQL", use_container_width=True, key="btn_rpo_load_sql"):
        try:
            df_sql = rpo.load_stocks_from_db()
            st.session_state.rpo_stocks_df = df_sql
            st.session_state.rpo_tickers_filter = None
            st.success(f"Chargé {len(df_sql)} actions depuis la table `stocks`.")
        except Exception as e:
            st.error(f"Erreur chargement table `stocks` : {e}")

    if st.session_state.rpo_stocks_df is None:
        try:
            st.session_state.rpo_stocks_df = rpo.load_stocks_from_db()
        except Exception as e:
            st.error(f"Erreur initiale chargement `stocks` : {e}")

    if st.session_state.rpo_stocks_df is not None:
        st.caption(f"Total actions chargées : {len(st.session_state.rpo_stocks_df)}")
        st.dataframe(
            st.session_state.rpo_stocks_df.head(200),
            use_container_width=True,
            hide_index=True
        )

    # 2. Calcul des métriques directement depuis les cours de stock_prices
    st.subheader("2. Calcul des métriques à la volée (depuis `stock_prices`)")
    col_m1, col_m2 = st.columns(2)
    with col_m1:
        rf_input = st.number_input(
            "Risk-Free Rate",
            min_value=0.0,
            max_value=0.2,
            value=0.02,
            step=0.005,
            key="rpo_rf"
        )
    with col_m2:
        years_metrics_input = st.number_input(
            "Fenêtre historique (années, fenêtre commune)",
            min_value=0,
            max_value=50,
            value=5,
            step=1,
            key="rpo_metrics_years"
        )

    if st.button("Calculer les métriques", key="btn_rpo_calc_metrics"):
        try:
            with st.spinner("Calcul des métriques depuis la base SQL..."):
                df_m, ranks, exclusions = rpo.run_metrics(
                    tickers_filter=st.session_state.rpo_tickers_filter,
                    risk_free_rate=rf_input,
                    years_history=years_metrics_input,
                    return_exclusions=True
                )
            st.session_state.rpo_metrics_df = df_m
            st.session_state.rpo_rankings = ranks
            st.session_state.rpo_exclusions = exclusions
            input_count = exclusions["input_count"]
            kept_count = exclusions["kept_count"]
            excluded_count = exclusions["excluded_count"]
            st.success(
                f"Métriques calculées : {input_count} tickers en entrée, "
                f"{kept_count} conservés, {excluded_count} exclus."
            )
            labels_fr = {
                "Aucune donnée de prix exploitable": "Aucune donnée de prix exploitable",
                "Données périmées (>5 jours avant la dernière date en base)": "Données périmées",
                "Liquidité insuffisante (filtre ADV)": "Liquidité insuffisante (filtre ADV)",
                "Erreur du filtre de liquidité (ADV)": "Erreur du filtre de liquidité (ADV)",
                "Historique insuffisant (<60 cours valides; valeurs manquantes ou <= 0 retirées)": "Moins de 60 cours valides (après retrait des valeurs manquantes ou ≤ 0)",
                "Historique insuffisant (<59 rendements)": "Moins de 59 rendements",
                "Erreur de calcul (période historique non positive)": "Période historique non positive",
                "Erreur de calcul des métriques": "Erreur de calcul des métriques",
                "Autre filtre / résultat indisponible": "Autre filtre / résultat indisponible",
            }
            with st.expander("Détail des exclusions par raison"):
                for reason, detail in exclusions["by_reason"].items():
                    if detail["count"]:
                        st.markdown(f"**{labels_fr.get(reason, reason)} : {detail['count']}**")
                        st.write(", ".join(map(str, detail["tickers"])))
                st.caption(
                    f"Vérification : {exclusions['counts_sum']} exclusions réparties par raison "
                    f"(total exclu : {excluded_count})."
                )
        except Exception as e:
            st.error(f"Erreur calcul métriques : {e}")

    # 3. Classements individuels par métrique
    if st.session_state.rpo_rankings:
        st.subheader("3. Classements par métrique")
        metric_choice = st.selectbox(
            "Choisir une métrique à afficher",
            list(st.session_state.rpo_rankings.keys()),
            key="rpo_metric_select"
        )
        st.dataframe(
            st.session_state.rpo_rankings[metric_choice],
            use_container_width=True,
            hide_index=True
        )


    # 4. Configuration explicite des scores et classement global
    if st.session_state.rpo_metrics_df is not None and not st.session_state.rpo_metrics_df.empty:
        st.subheader("4. Configuration des scores et classement global")
        st.caption(
            "Chaque poids correspond à une métrique précise. La somme des poids de chaque score "
            "doit être égale à 100 (tolérance aux arrondis flottants). "
            "Les composantes de ValueScore et QualityScore sont réglables séparément ci-dessous; leurs scores restent aussi pondérables dans le GlobalScore."
        )
        st.caption(
            "Les colonnes *Coverage indiquent, pour chaque score, la part pondérée des composantes disponibles; le GlobalScore est recalculé "
            "sur les métriques disponibles et renormalisé pour chaque action."
        )

        tech_defaults = rpo.DEFAULT_SCORE_WEIGHTS["technical"]
        risk_defaults = rpo.DEFAULT_SCORE_WEIGHTS["risk"]
        value_defaults = rpo.DEFAULT_SCORE_WEIGHTS["value"]
        quality_defaults = rpo.DEFAULT_SCORE_WEIGHTS["quality"]
        global_defaults = rpo.DEFAULT_SCORE_WEIGHTS["global"]

        tech_labels = {
            "RSI": "RSI (dynamique récente)",
            "MM200Distance": "Distance signée du cours à la MM200",
            "MM200Slope": "Pente de la MM200 sur 20 séances",
            "Momentum3M": "Momentum sur 3 mois",
            "Momentum6M": "Momentum sur 6 mois",
            "Momentum12_1": "Momentum 12-1 (12 mois, dernier mois exclu)",
        }
        risk_labels = {
            "Volatility": "Volatilité annualisée",
            "MaxDrawdown": "Gravité du maximum drawdown",
            "DownsideVolatility": "Volatilité des rendements défavorables",
            "CVaR95": "CVaR 95 % (perte moyenne dans la queue des 5 % pires séances)",
        }
        value_labels = {
            "PER": "PER (plus faible = meilleur)",
            "EV_EBITDA": "VE/EBITDA (plus faible = meilleur)",
        }
        quality_labels = {
            "ROE": "ROE (plus élevé = meilleur)",
            "ProfitMargin": "Marge nette (plus élevée = meilleure)",
            "NetDebtToEbitda": "Dette nette/EBITDA (plus faible = meilleur)",
        }
        global_labels = {
            "CAGR": "GlobalScore · CAGR (rendement annualisé)",
            "Sharpe": "GlobalScore · Sharpe (rendement ajusté de la volatilité)",
            "Sortino": "GlobalScore · Sortino (rendement ajusté du risque baissier)",
            "Calmar": "GlobalScore · Calmar (CAGR rapporté au maximum drawdown)",
            "RiskScore": "GlobalScore · contribution RiskScore (plus bas = meilleur)",
            "TechnicalHealthScore": "GlobalScore · contribution TechnicalHealthScore (plus haut = meilleur)",
            "ValueScore": "GlobalScore · contribution ValueScore (valorisation plus faible = meilleur)",
            "QualityScore": "GlobalScore · contribution QualityScore (qualité plus élevée = meilleur)",
        }

        # Le dernier réglage validé est mémorisé dans la session Streamlit.
        # Initialiser les clés des widgets une seule fois permet aussi de restaurer
        # ces réglages après un rerun, sans stockage global en base de données.
        if "rpo_score_weights" not in st.session_state:
            st.session_state.rpo_score_weights = {
                pillar: defaults.copy()
                for pillar, defaults in rpo.DEFAULT_SCORE_WEIGHTS.items()
            }
        for pillar, defaults in rpo.DEFAULT_SCORE_WEIGHTS.items():
            for metric, default_weight in defaults.items():
                widget_key = f"score_{pillar}_{metric}"
                if widget_key not in st.session_state:
                    st.session_state[widget_key] = int(
                        st.session_state.rpo_score_weights[pillar].get(metric, default_weight)
                    )

        reset_col, _ = st.columns([1, 4])
        with reset_col:
            reset_weights = st.button(
                "Réinitialiser aux pondérations par défaut",
                key="rpo_reset_score_weights",
                help="Restaure les poids par défaut pour le prochain calcul.",
            )
        if reset_weights:
            st.session_state.rpo_score_weights = {
                pillar: defaults.copy()
                for pillar, defaults in rpo.DEFAULT_SCORE_WEIGHTS.items()
            }
            for pillar, defaults in rpo.DEFAULT_SCORE_WEIGHTS.items():
                for metric, default_weight in defaults.items():
                    st.session_state[f"score_{pillar}_{metric}"] = int(default_weight)

        score_weights = {"technical": {}, "risk": {}, "value": {}, "quality": {}, "global": {}}

        with st.form("rpo_score_weights_form"):
            st.markdown("**Pondérations des sous-scores** — les quatre premiers groupes définissent chacun un score composite.")
            with st.expander("A. TechnicalHealthScore — pondérations par métrique", expanded=True):
                st.caption(
                    "Plus le score est élevé, plus la configuration technique est favorable. "
                    "Le RSI est évalué de façon non linéaire : une survente ou un surachat extrême "
                    "n'est pas automatiquement considéré comme positif."
                )
                cols = st.columns(2)
                for idx, (metric, default_weight) in enumerate(tech_defaults.items()):
                    with cols[idx % 2]:
                        score_weights["technical"][metric] = st.slider(
                            tech_labels[metric],
                            min_value=0, max_value=100, step=5,
                            key=f"score_technical_{metric}",
                            help="Poids relatif de cette métrique dans le TechnicalHealthScore."
                        )

            with st.expander("B. RiskScore — pondérations par métrique", expanded=False):
                st.caption(
                    "Plus le score est élevé, plus le risque historique observé est important. "
                    "Le classement final valorise donc un RiskScore faible."
                )
                cols = st.columns(2)
                for idx, (metric, default_weight) in enumerate(risk_defaults.items()):
                    with cols[idx % 2]:
                        score_weights["risk"][metric] = st.slider(
                            risk_labels[metric],
                            min_value=0, max_value=100, step=5,
                            key=f"score_risk_{metric}",
                            help="Poids relatif de cette métrique dans le RiskScore."
                        )

            with st.expander("C. Value Score — pondérations par composante", expanded=False):
                st.caption("Les composantes sont converties en percentiles, PER et VE/EBITDA inversés : une valorisation plus faible améliore le score.")
                cols = st.columns(2)
                for idx, (metric, default_weight) in enumerate(value_defaults.items()):
                    with cols[idx % 2]:
                        score_weights["value"][metric] = st.slider(
                            value_labels[metric],
                            min_value=0, max_value=100, step=5,
                            key=f"score_value_{metric}",
                            help="Poids relatif de cette composante dans le ValueScore."
                        )

            with st.expander("D. Quality Score — pondérations par composante", expanded=False):
                st.caption("Les composantes sont converties en percentiles; dette nette/EBITDA est inversée, donc une valeur plus faible améliore le score.")
                cols = st.columns(2)
                for idx, (metric, default_weight) in enumerate(quality_defaults.items()):
                    with cols[idx % 2]:
                        score_weights["quality"][metric] = st.slider(
                            quality_labels[metric],
                            min_value=0, max_value=100, step=5,
                            key=f"score_quality_{metric}",
                            help="Poids relatif de cette composante dans le QualityScore."
                        )

            st.markdown("**Pondérations du score global** — ce groupe pondère les métriques et les quatre sous-scores ci-dessus (ce ne sont pas des curseurs dupliqués).")
            with st.expander("E. GlobalScore — pondérations par métrique", expanded=False):
                st.caption(
                    "Le GlobalScore combine directement les métriques ci-dessous. "
                    "Les mesures de risque sont inversées : un risque plus faible améliore le score."
                )
                cols = st.columns(2)
                for idx, (metric, default_weight) in enumerate(global_defaults.items()):
                    with cols[idx % 2]:
                        score_weights["global"][metric] = st.slider(
                            global_labels[metric],
                            min_value=0, max_value=100, step=5,
                            key=f"score_global_{metric}",
                            help="Poids relatif de cette métrique dans le GlobalScore."
                        )

            submitted_score_weights = st.form_submit_button(
                "Calculer le classement avec ces pondérations",
                type="primary",
                use_container_width=True
            )

        if submitted_score_weights:
            invalid_weight_sums = {
                pillar: sum(values.values())
                for pillar, values in score_weights.items()
                if not np.isclose(sum(values.values()), 100.0, rtol=0.0, atol=1e-6)
            }
            if invalid_weight_sums:
                for pillar, total_weight in invalid_weight_sums.items():
                    st.error(
                        f"La somme des poids {pillar} doit être égale à 100 "
                        f"(somme actuelle : {total_weight:g}). Ajustez les curseurs avant de calculer."
                    )
                st.stop()
            try:
                if sum(score_weights["technical"].values()) <= 0:
                    st.error("Le TechnicalHealthScore doit avoir au moins une métrique pondérée.")
                elif sum(score_weights["risk"].values()) <= 0:
                    st.error("Le RiskScore doit avoir au moins une métrique pondérée.")
                elif sum(score_weights["value"].values()) <= 0:
                    st.error("Le ValueScore doit avoir au moins une composante pondérée.")
                elif sum(score_weights["quality"].values()) <= 0:
                    st.error("Le QualityScore doit avoir au moins une composante pondérée.")
                elif sum(score_weights["global"].values()) <= 0:
                    st.error("Le GlobalScore doit avoir au moins une métrique pondérée.")
                else:
                    with st.spinner("Calcul des scores et du classement global..."):
                        global_df, _ = rpo.run_global_ranking(weights=score_weights)
                    st.session_state.rpo_global_df = global_df
                    st.session_state.rpo_score_weights = score_weights
                    st.success("TechnicalHealthScore, RiskScore, ValueScore, QualityScore et GlobalScore recalculés.")
            except Exception as e:
                st.error(f"Erreur classement global : {e}")

        with st.expander("Pondérations par défaut", expanded=False):
            st.json(rpo.DEFAULT_SCORE_WEIGHTS)

    if st.session_state.rpo_global_df is not None and not st.session_state.rpo_global_df.empty:
        top_n_display = st.slider(
            "Nombre d'actions à afficher (Top N)",
            min_value=5,
            max_value=min(200, len(st.session_state.rpo_global_df)),
            value=min(50, len(st.session_state.rpo_global_df)),
            step=5,
            key="rpo_top_n_display"
        )
        st.dataframe(
            st.session_state.rpo_global_df.head(top_n_display),
            use_container_width=True,
            hide_index=True
        )

        # 5. Sélection HRP & Matrice de corrélation (Plotly)
        st.subheader("5. Sélection HRP & Corrélations")
        col_h1, col_h2, col_h3 = st.columns(3)
        with col_h1:
            x_hrp = st.number_input(
                "Nombre de titres sélectionnés (x)",
                min_value=2,
                max_value=150,
                value=min(50, top_n_display),
                step=1,
                key="rpo_hrp_x"
            )
        with col_h2:
            pool_top_n = st.number_input(
                "Candidats initiaux (top_n)",
                min_value=10,
                max_value=1000,
                value=min(300, len(st.session_state.rpo_global_df)),
                step=10,
                key="rpo_hrp_top_n"
            )
        with col_h3:
            years_hist = st.number_input(
                "Historique (années)",
                min_value=1,
                max_value=10,
                value=3,
                step=1,
                key="rpo_hrp_years"
            )

        if st.button("Lancer HRP", key="btn_rpo_hrp"):
            try:
                st.session_state.rpo_hrp_selected = None
                st.session_state.rpo_hrp_corr = None
                with st.spinner("Sélection par clusters sur le snapshot des cours ajustés..."):
                    sel_df, corr_df, _ = rpo.run_hrp(
                        x=int(x_hrp),
                        top_n=int(pool_top_n),
                        years_history=int(years_hist)
                    )
                st.session_state.rpo_hrp_selected = sel_df
                st.session_state.rpo_hrp_corr = corr_df
                st.success(f"Sélection HRP terminée ({len(sel_df)} titres).")
            except Exception as e:
                st.error(f"Erreur HRP : {e}")

    if st.session_state.rpo_hrp_selected is not None and not st.session_state.rpo_hrp_selected.empty:
        st.markdown("**Actions sélectionnées par HRP :**")
        selected_display = st.session_state.rpo_hrp_selected.copy()
        stocks_metadata = st.session_state.rpo_stocks_df
        metadata_fields = [c for c in ["sector", "industry", "country"]
                           if stocks_metadata is not None and c in stocks_metadata.columns]
        if stocks_metadata is not None and "YahooTicker" in stocks_metadata.columns:
            if metadata_fields:
                metadata = (
                    stocks_metadata[["YahooTicker"] + metadata_fields]
                    .rename(columns={"YahooTicker": "Ticker", "sector": "Sector",
                                     "industry": "Industry", "country": "Country"})
                    .drop_duplicates(subset="Ticker")
                )
                selected_display = selected_display.drop(
                    columns=["Sector", "Industry", "Country"], errors="ignore"
                ).merge(metadata, on="Ticker", how="left")
        for column in ["Sector", "Industry", "Country"]:
            if column not in selected_display.columns:
                selected_display[column] = "N/A"
            else:
                selected_display[column] = selected_display[column].fillna("N/A").replace("", "N/A")
        metadata_columns = ["Sector", "Industry", "Country"]
        selected_display = selected_display[
            [c for c in selected_display.columns if c not in metadata_columns] + metadata_columns
        ]
        st.dataframe(
            selected_display,
            use_container_width=True,
            hide_index=True
        )

        raw_metric_columns = [
            "CAGR", "Volatility", "Sharpe", "Sortino", "Calmar", "MaxDrawdown",
            "Momentum3M", "Momentum6M", "Momentum12_1", "RSI", "MM200Distance",
            "MM200Slope", "DownsideVolatility", "CVaR95", "TrailingPE",
            "EnterpriseToEbitda", "ReturnOnEquity", "ProfitMargin", "TotalDebt",
            "TotalCash", "EBITDA", "NetDebtToEbitda",
        ]
        available_metrics = [c for c in raw_metric_columns if c in st.session_state.rpo_hrp_selected.columns]
        if available_metrics:
            raw_metrics = st.session_state.rpo_hrp_selected[available_metrics].apply(
                pd.to_numeric, errors="coerce"
            )
            basket_stats = pd.DataFrame({
                "Métrique": available_metrics,
                "Moyenne": raw_metrics.mean().to_numpy(),
                "Médiane": raw_metrics.median().to_numpy(),
                "Minimum": raw_metrics.min().to_numpy(),
                "Maximum": raw_metrics.max().to_numpy(),
            })
            st.subheader("Statistiques des métriques brutes du panier HRP")
            st.dataframe(basket_stats, use_container_width=True, hide_index=True)

    if st.session_state.rpo_hrp_corr is not None and not st.session_state.rpo_hrp_corr.empty:
        corr_matrix = st.session_state.rpo_hrp_corr
        vals = corr_matrix.to_numpy()
        if vals.shape[0] > 1:
            off_diag = vals[~np.eye(vals.shape[0], dtype=bool)]
            off_diag = off_diag[np.isfinite(off_diag)]
            if off_diag.size:
                c_min, c_moy, c_median, c_max = st.columns(4)
                c_min.metric("Corrélation min", f"{np.min(off_diag):.3f}")
                c_moy.metric("Corrélation moyenne", f"{np.mean(off_diag):.3f}")
                c_median.metric("Corrélation médiane (hors diagonale)", f"{np.median(off_diag):.3f}")
                c_max.metric("Corrélation max", f"{np.max(off_diag):.3f}")

        fig_hrp_corr = px.imshow(
            corr_matrix,
            text_auto=".2f" if corr_matrix.shape[0] <= 25 else False,
            color_continuous_scale="RdYlGn",
            zmin=-1,
            zmax=1,
            aspect="auto"
        )
        fig_hrp_corr.update_layout(title="Matrice de corrélation (HRP)")
        st.plotly_chart(fig_hrp_corr, use_container_width=True, key="rpo_hrp_corr_plotly")
        st.caption(
            f"Dimensions : {corr_matrix.shape[0]}x{corr_matrix.shape[1]} | "
            f"Premiers tickers : {', '.join(map(str, corr_matrix.index[:5]))}"
        )