"""Sélection « un champion par cluster de corrélation », inspirée du HRP, pas un HRP complet."""
import numpy as np
import pandas as pd
try:
    from scipy.cluster.hierarchy import fcluster,linkage
    from scipy.spatial.distance import squareform
except ImportError:  # Dépendance scipy installée en production via requirements.txt.
    fcluster=linkage=squareform=None
from snapshot import load_price_matrix
from ranking_database import create_global_ranking


def _load_ranking_and_prices(top_n,years_history):
    """Charge le ranking calculé en mémoire et la matrice Parquet/SQL ajustée."""
    ranking=create_global_ranking()
    if ranking.empty:return ranking,pd.DataFrame()
    candidates=ranking.head(min(int(top_n),len(ranking))).copy()
    matrix=load_price_matrix(years_history=years_history)
    tickers=[t for t in candidates.Ticker if t in matrix.columns]
    return candidates,matrix[tickers]


def basket_diagnostics(corr: pd.DataFrame, returns: pd.DataFrame | None=None) -> dict:
    """Mesure corrélation moyenne, paris effectifs PCA/ENB et ratio de diversification."""
    n=len(corr)
    if n<2:return {"mean_correlation":np.nan,"effective_bets_pca":float(n),"effective_bets_enb":float(n),"diversification_ratio":np.nan}
    values=corr.to_numpy(dtype=float); off=values[~np.eye(n,dtype=bool)]
    eig=np.linalg.eigvalsh(np.nan_to_num(values,nan=0.0)); eig=np.clip(eig,0,None)
    norm=eig.sum(); enb=float(np.exp(-np.sum((eig/norm)*np.log(np.maximum(eig/norm,1e-15))))) if norm else 0.0
    pca=float(norm**2/(eig@eig)) if eig@eig else 0.0
    dr=np.nan
    if returns is not None and not returns.empty:
        vols=returns.std(ddof=1).to_numpy(); portfolio=returns.mean(axis=1).std(ddof=1)
        if portfolio>0:dr=float(np.mean(vols)/portfolio)
    return {"mean_correlation":float(np.nanmean(off)),"effective_bets_pca":pca,"effective_bets_enb":enb,"diversification_ratio":dr}


def hrp_selection(x=50,top_n=300,years_history=3):
    """Sélection par champions de clusters corrélation; diagnostic retourné dans le 3e résultat."""
    candidates,prices=_load_ranking_and_prices(top_n,years_history)
    empty=pd.DataFrame()
    if candidates.empty or prices.empty:return empty,empty,empty
    # Exiger couverture minimale sur la fenêtre et supprimer uniquement les lignes incomplètes communes.
    returns=prices.pct_change(fill_method=None)
    min_obs=max(2,int(len(returns)*0.8))
    returns=returns.dropna(axis=1,thresh=min_obs)
    if returns.shape[1]<2:
        selected=candidates[candidates.Ticker.isin(returns.columns)].head(x).reset_index(drop=True)
        return selected,pd.DataFrame(),pd.DataFrame()
    returns=returns.dropna(axis=0,how="any")
    if len(returns)<2:return empty,empty,empty
    corr=returns.corr().clip(-1,1)
    valid=corr.columns[corr.notna().all(axis=0)]
    corr=corr.loc[valid,valid]; returns=returns[valid]
    if len(valid)<2:return empty,empty,empty
    dist=np.sqrt(np.maximum(0,2*(1-corr.to_numpy()))); dist=(dist+dist.T)/2; np.fill_diagonal(dist,0)
    target=min(int(x)*2,len(valid))
    if fcluster is not None:
        clusters=fcluster(linkage(squareform(dist,checks=False),method="ward"),t=target,criterion="maxclust")
    else:
        # Repli local sans scipy : fusion agglomérative par distance minimale.
        groups=[{i} for i in range(len(valid))]
        while len(groups)>target:
            a,b=min(((i,j) for i in range(len(groups)) for j in range(i+1,len(groups))),key=lambda ij:min(dist[u,v] for u in groups[ij[0]] for v in groups[ij[1]]))
            groups[a]|=groups[b]; groups.pop(b)
        clusters=np.empty(len(valid),dtype=int)
        for label,group in enumerate(groups,1):
            for idx in group:clusters[idx]=label
    cmap=pd.DataFrame({"Ticker":valid,"Cluster":clusters})
    candidates=candidates[candidates.Ticker.isin(valid)].merge(cmap,on="Ticker",how="inner")
    selected=candidates.sort_values("GlobalScore",ascending=False).groupby("Cluster").head(1).sort_values("GlobalScore",ascending=False).head(x)
    if len(selected)<x:
        remaining=candidates[~candidates.Ticker.isin(selected.Ticker)].sort_values("GlobalScore",ascending=False)
        selected=pd.concat([selected,remaining.head(x-len(selected))])
    selected=selected.sort_values("GlobalScore",ascending=False).head(x).reset_index(drop=True)
    tickers=selected.Ticker.tolist(); selected_corr=corr.loc[tickers,tickers]
    diagnostics=basket_diagnostics(selected_corr,returns[tickers])
    diag=pd.DataFrame([diagnostics])
    diag["ClusterMap"]=None
    # Compatibilité: troisième valeur auparavant était la table cluster; diagnostic enrichi en attribut.
    diag.attrs["cluster_map"]=cmap[cmap.Ticker.isin(tickers)].reset_index(drop=True)
    diag.attrs["diagnostics"]=diagnostics
    return selected,selected_corr,diag
