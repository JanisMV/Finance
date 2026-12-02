import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import warnings
from pathlib import Path
from users_database_manager import user_interface
import watchlist_database_manager as wdb
import rpo_engine as rpo
import os


"""
Vérifier que rpo_engine fait pas des calcules notamment sur le global rankings (a quoi sert defaul weight...)
Y a des calculs c nimporte quoi CAGR de 97 wtf
Afficher moy min max de Matrice de corrélation

Ajout Portfolio

Markowitz et Hierarchical Risk Parity -> comprendre (on utilise HRP)

Réflechir à quand est ce qu'on change les investissements ?

Selection de compo portfolio puis sauvegarde

Benchmark MSCI World

MONTECARLO -> aussi sur les coefficients de calcul du globalscore
notamment, via les matrices de corrélations, le nombre/les proportions en fonction du classement et des plus independantes
|||||||||||||||||||||||||| backtest sur n'importe quelle date et comparer benchmark MSCI World

Backtest h24 avec les portfolios


(et plus tard on créera Portfolio ou faudra juste créer un compte et ca enregistre ton portfolio et te fait un
rapport journalier via notifications mais bref cest dans longtemps). Dans RPO (recherche portfolio optimisé) on va intégrer nos
fonctions pythons pour afficher la liste des "meilleures" actions, avec le graphe de leur valeur pour chaque caractéristiques et
la matrice des corrélations
"""

BASE_DIR = Path(__file__).parent
LOGO = BASE_DIR / "Designer.png"

warnings.filterwarnings("ignore")

st.set_page_config(
    page_title="Finance Analyzer",
    page_icon=str(LOGO),
    layout="wide"
)

# Initialisation des tables watchlists côté BDD
try:
    wdb.init_watchlist_tables()
except Exception as e:
    st.error(f"Erreur initialisation tables watchlists : {e}")


def get_current_user_id() -> int | None:
    """Récupère l'ID de l'utilisateur connecté depuis st.session_state."""
    for key in ("user_id", "id", "current_user_id"):
        val = st.session_state.get(key)
        if isinstance(val, int):
            return val
        if isinstance(val, str) and val.isdigit():
            return int(val)

    for user_key in ("user", "current_user", "utilisateur"):
        user_obj = st.session_state.get(user_key)
        if isinstance(user_obj, dict) and "id" in user_obj:
            return int(user_obj["id"])
        if hasattr(user_obj, "id"):
            return int(user_obj.id)

    return None


def is_user_connected() -> bool:
    """Vérifie si l'utilisateur est connecté via la session ou get_current_user_id()."""
    if st.session_state.get("connected") is True:
        return True
    return get_current_user_id() is not None


# ==================================================
# SESSION
# ==================================================

if "tickers" not in st.session_state:
    st.session_state.tickers = []

if "donnees" not in st.session_state:
    st.session_state.donnees = {}

if "types_actifs" not in st.session_state:
    st.session_state.types_actifs = {}

if "afficher_ajout_watchlist" not in st.session_state:
    st.session_state.afficher_ajout_watchlist = False

if "ticker_a_ajouter" not in st.session_state:
    st.session_state.ticker_a_ajouter = None

if "derniere_recherche" not in st.session_state:
    st.session_state.derniere_recherche = ""

if "ouvrir_creer_watchlist" not in st.session_state:
    st.session_state.ouvrir_creer_watchlist = False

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
# ONGLETS (Connexion / Inscription obligatoirement en dernier)
# ==================================================

tab_recherche, tab_rpo, tab_watchlists, tab_auth = st.tabs(
    [
        "Recherche",
        "Recherche Portfolio Optimisé",
        "Watchlists",
        "Connexion / Inscription"
    ]
)

# ==================================================
# RECHERCHE
# ==================================================

with tab_recherche:

    st.header("Recherche")

    recherche = st.text_input("Nom d'un actif, indice, ETF...")

    # Dès qu'une nouvelle recherche est faite, on referme le cadre d'ajout à la watchlist
    if recherche != st.session_state.derniere_recherche:
        st.session_state.derniere_recherche = recherche
        st.session_state.afficher_ajout_watchlist = False

    if recherche:
        try:
            search = yf.Search(recherche)
            resultats = search.quotes[:20]

            choix = {}
            types_trouves = {}

            for r in resultats:
                symbole = r.get("symbol", "N/A")
                nom = r.get("shortname", "N/A")
                typ = r.get("quoteType", "N/A")
                texte = f"{symbole} | {typ} | {nom}"
                choix[texte] = symbole
                types_trouves[symbole] = typ

            selection = st.multiselect("Résultats", list(choix.keys()))

            if st.button("Ajouter sélection"):
                st.session_state.afficher_ajout_watchlist = False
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
        st.session_state.afficher_ajout_watchlist = False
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
                        auto_adjust=True,
                        progress=False
                    )
                    if not data.empty:
                        donnees[ticker] = data["Close"].squeeze()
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

        # Courbes brutes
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

        # Base 100 et corrélations (si au moins 2 actifs)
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

        # Performances annuelles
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

        # Statistiques avancées
        stats = []
        for ticker, close in donnees.items():
            close = close.dropna()
            returns = close.pct_change().dropna()

            nb_annees = (close.index[-1] - close.index[0]).days / 365.25
            cagr = (
                ((close.iloc[-1] / close.iloc[0]) ** (1 / nb_annees)) - 1
            ) * 100 if nb_annees > 0 else 0.0

            volatilite_ann = returns.std() * (252 ** 0.5)
            volatilite_pct = volatilite_ann * 100

            rendement_annuel = returns.mean() * 252
            sharpe = (
                rendement_annuel / volatilite_ann
                if volatilite_ann != 0 else None
            )

            cumulative_max = close.cummax()
            drawdown = (close / cumulative_max) - 1
            max_drawdown = drawdown.min() * 100

            downside_returns = returns[returns < 0]
            if len(downside_returns) > 0:
                downside_vol = downside_returns.std() * (252 ** 0.5)
                sortino = (
                    rendement_annuel / downside_vol
                    if downside_vol != 0 else None
                )
            else:
                sortino = None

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
        # DASHBOARD + BOUTON AJOUTER A LA WATCHLIST
        # ==================================================

        dash_titre_col, dash_btn_col = st.columns([6, 2])
        with dash_titre_col:
            st.header("Dashboard")
        with dash_btn_col:
            st.write("")
            if st.button("Ajouter à la watchlist", use_container_width=True, key="btn_open_wl"):
                st.session_state.afficher_ajout_watchlist = not st.session_state.afficher_ajout_watchlist

        if st.session_state.afficher_ajout_watchlist:
            with st.container(border=True):
                st.subheader("Ajouter un actif recherché à une watchlist")

                actifs_disponibles = list(
                    dict.fromkeys(list(donnees.keys()) + st.session_state.tickers)
                )

                if not actifs_disponibles:
                    st.info("Aucune action disponible.")
                else:
                    st.markdown("**Clique sur une action recherchée :**")
                    cols_actions = st.columns(min(len(actifs_disponibles), 6))
                    for idx, tkr in enumerate(actifs_disponibles):
                        with cols_actions[idx % len(cols_actions)]:
                            if st.button(tkr, key=f"pick_wl_{tkr}", use_container_width=True):
                                st.session_state.ticker_a_ajouter = tkr

                    if st.session_state.ticker_a_ajouter not in actifs_disponibles:
                        st.session_state.ticker_a_ajouter = actifs_disponibles[0]

                    actif_choisi = st.session_state.ticker_a_ajouter
                    user_id = get_current_user_id()

                    if user_id is None:
                        st.warning(
                            "Vous devez être connecté pour ajouter un actif à une watchlist. Rendez-vous dans l'onglet « Connexion / Inscription »."
                        )
                    else:
                        watchlists_user = wdb.get_user_watchlists(user_id)
                        wl_options = {
                            f"{w['name']}": w["id"] for w in watchlists_user
                        }
                        creer_nouvelle_key = "+ Créer une nouvelle watchlist"
                        choix_wl_labels = list(wl_options.keys()) + [creer_nouvelle_key]

                        with st.form(key=f"form_add_wl_{actif_choisi}"):
                            st.markdown(f"**Actif sélectionné : `{actif_choisi}`**")

                            wl_choisie = st.selectbox(
                                "Watchlist cible",
                                choix_wl_labels
                            )

                            nouvelle_wl_nom = st.text_input(
                                "Nom de la nouvelle watchlist (si création)",
                                placeholder="Ex. Tech US, ETF Long Terme..."
                            )

                            nouvelle_wl_desc = st.text_input(
                                "Description de la nouvelle watchlist (optionnel)",
                                placeholder="Ex. Suivi trimestriel"
                            )

                            # Type conservé automatiquement par défaut (pas d'input modifiable)
                            type_defaut = st.session_state.types_actifs.get(actif_choisi)

                            target_price_input = st.number_input(
                                "Prix cible / alerte (0 si aucun)",
                                min_value=0.0,
                                value=0.0,
                                step=0.5,
                                format="%.4f"
                            )

                            notes_input = st.text_input(
                                "Note",
                                placeholder="Ex. Attendre un repli sous 180$"
                            )

                            submitted = st.form_submit_button("Enregistrer dans la watchlist")

                            if submitted:
                                try:
                                    if wl_choisie == creer_nouvelle_key:
                                        if not nouvelle_wl_nom.strip():
                                            st.error("Indique un nom pour la nouvelle watchlist.")
                                        else:
                                            created = wdb.create_watchlist(
                                                user_id=user_id,
                                                name=nouvelle_wl_nom,
                                                description=nouvelle_wl_desc
                                            )
                                            wdb.upsert_watchlist_item(
                                                watchlist_id=created["id"],
                                                ticker=actif_choisi,
                                                asset_type=type_defaut,
                                                target_price=target_price_input if target_price_input > 0 else None,
                                                notes=notes_input
                                            )
                                            st.session_state.afficher_ajout_watchlist = False
                                            st.success(
                                                f"`{actif_choisi}` ajouté à la nouvelle watchlist **{created['name']}**."
                                            )
                                            st.rerun()
                                    else:
                                        target_wl_id = wl_options[wl_choisie]
                                        wdb.upsert_watchlist_item(
                                            watchlist_id=target_wl_id,
                                            ticker=actif_choisi,
                                            asset_type=type_defaut,
                                            target_price=target_price_input if target_price_input > 0 else None,
                                            notes=notes_input
                                        )
                                        st.session_state.afficher_ajout_watchlist = False
                                        st.success(
                                            f"`{actif_choisi}` enregistré dans **{wl_choisie}**."
                                        )
                                        st.rerun()
                                except Exception as e:
                                    st.error(f"Erreur d'enregistrement : {e}")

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

    if not is_user_connected():
        st.warning(
            "Vous devez être connecté pour accéder à cette fonctionnalité. "
            "Rendez-vous dans l'onglet « Connexion / Inscription »."
        )
    else:
        if "rpo_stock_file" not in st.session_state:
            st.session_state.rpo_stock_file = None
        if "rpo_stocks_df" not in st.session_state:
            st.session_state.rpo_stocks_df = None
        if "rpo_metrics_df" not in st.session_state:
            st.session_state.rpo_metrics_df = None
        if "rpo_rankings" not in st.session_state:
            st.session_state.rpo_rankings = {}
        if "rpo_global_df" not in st.session_state:
            st.session_state.rpo_global_df = None
        if "rpo_hrp_selected" not in st.session_state:
            st.session_state.rpo_hrp_selected = None
        if "rpo_hrp_corr" not in st.session_state:
            st.session_state.rpo_hrp_corr = None

        # 1. Source des actions (import CSV/XLSX ou europe_stocks.csv)
        st.subheader("1. Source des actions")
        st.caption(
            "Format attendu : un fichier `.csv`, `.xlsx` ou `.xls` contenant "
            "au minimum les colonnes `YahooTicker` et `Name`."
        )

        col_src1, col_src2 = st.columns([2, 1])
        with col_src1:
            uploaded_stocks = st.file_uploader(
                "Importer un fichier d'actions (CSV / XLSX)",
                type=["csv", "xlsx", "xls"],
                key="rpo_file_uploader"
            )
        with col_src2:
            st.write("")
            st.write("")
            if st.button("Actions européennes", use_container_width=True, key="btn_rpo_europe"):
                try:
                    csv_path, df_eu = rpo.resolve_stock_file(
                        uploaded_file=None,
                        default_csv_path="europe_stocks.csv"
                    )
                    st.session_state.rpo_stock_file = csv_path
                    st.session_state.rpo_stocks_df = df_eu
                    st.success(f"Chargé {len(df_eu)} actions depuis `europe_stocks.csv`.")
                except Exception as e:
                    st.error(f"Erreur chargement Actions européennes : {e}")

        if uploaded_stocks is not None:
            try:
                csv_path, df_up = rpo.resolve_stock_file(uploaded_file=uploaded_stocks)
                st.session_state.rpo_stock_file = csv_path
                st.session_state.rpo_stocks_df = df_up
                st.success(f"Fichier « {uploaded_stocks.name} » chargé ({len(df_up)} actions).")
            except Exception as e:
                st.error(f"Erreur import fichier : {e}")

        if st.session_state.rpo_stocks_df is not None:
            st.dataframe(
                st.session_state.rpo_stocks_df.head(20),
                use_container_width=True,
                hide_index=True
            )

        # 2. Calcul des métriques via metrics.generate_metrics()
        st.subheader("2. Calcul des métriques")
        col_m1, col_m2, col_m3 = st.columns(3)
        with col_m1:
            data_folder_input = st.text_input(
                "Dossier des CSV historiques",
                value="Stocks Data",
                key="rpo_data_folder"
            )
        with col_m2:
            metrics_folder_input = st.text_input(
                "Dossier de sortie métriques",
                value="Metrics",
                key="rpo_metrics_folder"
            )
        with col_m3:
            rf_input = st.number_input(
                "Risk-Free Rate",
                min_value=0.0,
                max_value=0.2,
                value=0.02,
                step=0.005,
                key="rpo_rf"
            )

        if st.button("Calculer les métriques", key="btn_rpo_calc_metrics"):
            if st.session_state.rpo_stock_file is None:
                st.warning("Importe un fichier ou clique sur « Actions européennes ».")
            else:
                try:
                    with st.spinner("Calcul des métriques en cours..."):
                        df_m, ranks = rpo.run_metrics(
                            stock_file=st.session_state.rpo_stock_file,
                            data_folder=data_folder_input,
                            metrics_folder=metrics_folder_input,
                            risk_free_rate=rf_input
                        )
                    st.session_state.rpo_metrics_df = df_m
                    st.session_state.rpo_rankings = ranks
                    st.success(f"Métriques calculées pour {len(df_m)} actions.")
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

        # 4. Global Ranking avec curseurs de pondération
        if st.session_state.rpo_metrics_df is not None and not st.session_state.rpo_metrics_df.empty:
            st.subheader("4. Classement Global (pondérations)")
            st.caption("Ajuste les curseurs pour pondérer chaque métrique dans le GlobalScore.")

            weights = {}
            w_cols = st.columns(3)
            for idx, (m_name, default_w) in enumerate(rpo.DEFAULT_WEIGHTS.items()):
                with w_cols[idx % 3]:
                    weights[m_name] = st.slider(
                        f"Poids {m_name}",
                        min_value=0.0,
                        max_value=5.0,
                        value=float(default_w),
                        step=0.25,
                        key=f"rpo_weight_{m_name}"
                    )

            if st.button("Calculer Global Ranking", key="btn_rpo_global"):
                try:
                    with st.spinner("Calcul du classement global..."):
                        global_df, _ = rpo.run_global_ranking(
                            metrics_dir=metrics_folder_input,
                            weights=weights
                        )
                    st.session_state.rpo_global_df = global_df
                    st.success("Classement global calculé.")
                except Exception as e:
                    st.error(f"Erreur classement global : {e}")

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
                    value=1,
                    step=1,
                    key="rpo_hrp_years"
                )

            if st.button("Lancer HRP", key="btn_rpo_hrp"):
                try:
                    ranking_path = os.path.join(metrics_folder_input, "Global_Ranking.csv")
                    output_path = os.path.join(metrics_folder_input, "HRP_Selected.csv")
                    with st.spinner("Exécution de hrp_selection..."):
                        sel_df, corr_df, _ = rpo.run_hrp(
                            ranking_file=ranking_path,
                            output_file=output_path,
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
            st.dataframe(
                st.session_state.rpo_hrp_selected,
                use_container_width=True,
                hide_index=True
            )

        if st.session_state.rpo_hrp_corr is not None and not st.session_state.rpo_hrp_corr.empty:
            corr_matrix = st.session_state.rpo_hrp_corr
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

# ==================================================
# WATCHLISTS
# ==================================================

with tab_watchlists:

    st.header("Watchlists")

    user_id = get_current_user_id()

    if not is_user_connected() or user_id is None:
        st.warning("Vous devez être connecté pour accéder à vos watchlists. Rendez-vous dans l'onglet « Connexion / Inscription ».")
    else:
        try:
            watchlists = wdb.get_user_watchlists(user_id)
        except Exception as e:
            st.error(f"Erreur chargement watchlists : {e}")
            watchlists = []

        # Bouton pour ouvrir/fermer le bloc de création (fermé par défaut)
        if st.button(
            "Fermer le formulaire" if st.session_state.ouvrir_creer_watchlist else "+ Créer une nouvelle watchlist",
            key="btn_toggle_create_wl"
        ):
            st.session_state.ouvrir_creer_watchlist = not st.session_state.ouvrir_creer_watchlist
            st.rerun()

        if st.session_state.ouvrir_creer_watchlist:
            with st.container(border=True):
                st.subheader("Nouvelle watchlist")
                with st.form("form_create_watchlist_tab"):
                    nom_wl = st.text_input("Nom de la watchlist")
                    desc_wl = st.text_area("Description (optionnel)")
                    defaut_wl = st.checkbox("Définir comme watchlist par défaut")
                    if st.form_submit_button("Créer"):
                        try:
                            wdb.create_watchlist(
                                user_id=user_id,
                                name=nom_wl,
                                description=desc_wl,
                                is_default=defaut_wl
                            )
                            st.session_state.ouvrir_creer_watchlist = False
                            st.success("Watchlist créée.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Impossible de créer la watchlist : {e}")

        if not watchlists:
            st.info("Tu n'as encore aucune watchlist.")
        else:
            wl_map = {
                f"{w['name']} ({'Défaut' if w['is_default'] else 'Perso'})": w
                for w in watchlists
            }

            def on_change_watchlist():
                # Referme le formulaire de création lorsqu'on change ou consulte une watchlist
                st.session_state.ouvrir_creer_watchlist = False

            wl_selection_label = st.selectbox(
                "Sélectionner une watchlist",
                list(wl_map.keys()),
                key="select_watchlist_tab",
                on_change=on_change_watchlist
            )

            wl_active = wl_map[wl_selection_label]

            if wl_active.get("description"):
                st.caption(wl_active["description"])

            try:
                items = wdb.get_watchlist_items(wl_active["id"])
            except Exception as e:
                st.error(f"Erreur chargement des actions : {e}")
                items = []

            st.subheader(f"Actions dans « {wl_active['name']} »")

            if not items:
                st.info("Aucune action dans cette watchlist pour le moment.")
            else:
                df_items = pd.DataFrame(
                    [
                        {
                            "ID": it["id"],
                            "Ticker": it["ticker"],
                            "Type": it["asset_type"] or "-",
                            "Prix cible": float(it["target_price"]) if it["target_price"] is not None else None,
                            "Note": it["notes"] or "-",
                            "Ajouté le": str(it["added_at"])[:19]
                        }
                        for it in items
                    ]
                )

                st.dataframe(
                    df_items.drop(columns=["ID"]),
                    use_container_width=True,
                    hide_index=True
                )

                with st.expander("Retirer une action de cette watchlist"):
                    item_labels = {
                        f"{it['ticker']} ({it['asset_type'] or 'N/A'}) - {it['notes'] or 'Sans note'}": it["id"]
                        for it in items
                    }
                    item_to_delete = st.selectbox(
                        "Action à supprimer",
                        list(item_labels.keys()),
                        key="del_item_select"
                    )
                    if st.button("Supprimer l'action", key="btn_del_item"):
                        try:
                            wdb.delete_watchlist_item(item_labels[item_to_delete])
                            st.session_state.ouvrir_creer_watchlist = False
                            st.success("Action retirée.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Erreur suppression : {e}")

            with st.expander("Supprimer cette watchlist"):
                st.warning(f"Supprimer définitivement « {wl_active['name']} » et toutes ses actions ?")
                if st.button("Confirmer la suppression", key="btn_del_wl"):
                    try:
                        wdb.delete_watchlist(wl_active["id"], user_id)
                        st.session_state.ouvrir_creer_watchlist = False
                        st.success("Watchlist supprimée.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erreur suppression watchlist : {e}")

# ==================================================
# CONNEXION / INSCRIPTION (DERNIER ONGLET)
# ==================================================

with tab_auth:

    st.header("Connexion / Inscription")
    connected = user_interface()
    st.session_state.connected = bool(connected)
