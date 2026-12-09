"""Calcul des scores techniques, de risque, de valeur, de qualité et global."""
from __future__ import annotations
import numpy as np
import pandas as pd
DEFAULT_SCORE_WEIGHTS={"technical":{"RSI":20,"MM200Distance":25,"MM200Slope":20,"Momentum3M":15,"Momentum6M":10,"Momentum12_1":10},"risk":{"Volatility":25,"MaxDrawdown":30,"DownsideVolatility":20,"CVaR95":25},"value":{"PER":50,"EV_EBITDA":50},"quality":{"ROE":34,"ProfitMargin":33,"NetDebtToEbitda":33},"global":{"CAGR":19,"Sharpe":14,"Sortino":14,"Calmar":10,"RiskScore":10,"TechnicalHealthScore":10,"ValueScore":12,"QualityScore":11}}

def normalize_weights(weights=None):
    if weights is None:return {k:v.copy() for k,v in DEFAULT_SCORE_WEIGHTS.items()}
    if not isinstance(weights,dict) or set(weights)!=set(DEFAULT_SCORE_WEIGHTS):raise ValueError("Structure des poids invalide.")
    out={}
    for pillar,defaults in DEFAULT_SCORE_WEIGHTS.items():
        values=weights[pillar]
        if not isinstance(values,dict) or set(values)!=set(defaults):raise ValueError(f"Poids {pillar}: métriques requises {list(defaults)}.")
        if any(not np.isfinite(float(w)) or float(w)<0 for w in values.values()) or sum(float(w) for w in values.values())<=0:raise ValueError(f"Poids {pillar} invalides.")
        total=sum(float(w) for w in values.values())
        if not np.isclose(total,100.0,rtol=0.0,atol=1e-6):raise ValueError(f"Poids {pillar}: la somme doit être égale à 100 (somme actuelle : {total:g}).")
        out[pillar]={k:float(v) for k,v in values.items()}
    return out

def _weighted_average(frame,weights):
    numerator=pd.Series(0.,index=frame.index);denom=pd.Series(0.,index=frame.index)
    for metric,w in weights.items():
        if w<=0 or metric not in frame:continue
        val=pd.to_numeric(frame[metric],errors="coerce");valid=val.notna()&np.isfinite(val)
        numerator+=val.where(valid,0)*w;denom+=valid.astype(float)*w
    return numerator/denom.where(denom>0)

def _percentile(series):return pd.to_numeric(series,errors="coerce").rank(pct=True)*100
def _oriented_percentile(series,higher_is_better=True):return pd.to_numeric(series,errors="coerce").rank(pct=True,ascending=higher_is_better)*100
def _interp(s,xp,fp):
    x=pd.to_numeric(s,errors="coerce");return pd.Series(np.interp(x.fillna(0),xp,fp),index=x.index).where(x.notna())
def _rsi_health(s):return _interp(s,[0,20,30,40,50,60,65,70,80,90,100],[0,15,30,50,70,90,100,95,75,60,45])
def _mm200_distance_health(s):return _interp(s,[-40,-20,-10,0,5,10,15,25,40],[0,10,25,55,80,95,100,85,65])
def _mm200_slope_health(s):return _interp(s,[-10,-5,0,5,10],[0,25,50,75,100])
def _momentum_health(s):return _interp(s,[-30,-15,0,15,30],[0,25,50,75,100])

def apply_scores(df,weights=None):
    """Ajoute les scores techniques/risque/valeur/qualité et leur couverture.

    La couverture de chaque score est la part de ses poids configurés
    correspondant à des composantes disponibles pour une ligne.
    """
    if df.empty:return df.copy()
    cfg=normalize_weights(weights);out=df.copy();tech=pd.DataFrame(index=out.index)
    for m,fn in [("RSI",_rsi_health),("MM200Distance",_mm200_distance_health),("MM200Slope",_mm200_slope_health),("Momentum3M",_momentum_health),("Momentum6M",_momentum_health),("Momentum12_1",_momentum_health)]:
        if m in out:tech[m]=fn(out[m])
    out["TechnicalHealthScore"]=_weighted_average(tech,cfg["technical"])
    risk=pd.DataFrame(index=out.index)
    for m in cfg["risk"]:
        if m in out:
            raw=pd.to_numeric(out[m],errors="coerce");risk[m]=_percentile(raw.abs() if m=="MaxDrawdown" else raw)
    out["RiskScore"]=_weighted_average(risk,cfg["risk"])
    per=pd.to_numeric(out.get("TrailingPE",pd.Series(np.nan,index=out.index)),errors="coerce").where(lambda x:x>0)
    ev=pd.to_numeric(out.get("EnterpriseToEbitda",pd.Series(np.nan,index=out.index)),errors="coerce")
    ebitda=pd.to_numeric(out.get("EBITDA",pd.Series(np.nan,index=out.index)),errors="coerce")
    ev=ev.where((ev>0)&(ebitda>0))
    value=pd.DataFrame({"PER":_oriented_percentile(per,False),"EV_EBITDA":_oriented_percentile(ev,False)},index=out.index)
    out["ValueScore"]=_weighted_average(value,cfg["value"])
    roe=pd.to_numeric(out.get("ReturnOnEquity",pd.Series(np.nan,index=out.index)),errors="coerce")
    margin=pd.to_numeric(out.get("ProfitMargin",pd.Series(np.nan,index=out.index)),errors="coerce")
    leverage=pd.to_numeric(out.get("NetDebtToEbitda",pd.Series(np.nan,index=out.index)),errors="coerce")
    quality=pd.DataFrame({"ROE":_oriented_percentile(roe),"ProfitMargin":_oriented_percentile(margin),"NetDebtToEbitda":_oriented_percentile(leverage,False)},index=out.index)
    out["QualityScore"]=_weighted_average(quality,cfg["quality"])
    for name,frame,pillar in [("TechnicalScoreCoverage",tech,"technical"),("RiskScoreCoverage",risk,"risk")]:
        w=cfg[pillar];out[name]=sum(w[m]*frame[m].notna() for m in w if m in frame)/sum(w.values())*100
    for name,frame,pillar in [("ValueScoreCoverage",value,"value"),("QualityScoreCoverage",quality,"quality")]:
        w=cfg[pillar];total=sum(w.values())
        out[name]=sum(w[m]*frame[m].notna() for m in w if m in frame)/total*100
    return out

def coverage_for_global(inputs,weights):
    """Part (en %) du poids GlobalScore couvert par des percentiles disponibles.

    Le dénominateur inclut tous les poids configurés, y compris ceux dont la
    métrique est absente; le score lui-même est recalculé sur les entrées
    disponibles et renormalisé par _weighted_average.
    """
    total=sum(weights.values())
    return sum(w*inputs[m].notna() for m,w in weights.items() if m in inputs)/total*100 if total>0 else pd.Series(np.nan,index=inputs.index)

def add_global_score(df,weights=None):
    if df.empty:return df.copy()
    cfg=normalize_weights(weights);out=apply_scores(df,cfg)
    for m in ["CAGR","Sharpe","Sortino","Calmar","TechnicalHealthScore","ValueScore","QualityScore"]:
        if m in out:out[f"{m}_Pct"]=pd.to_numeric(out[m],errors="coerce").rank(pct=True)*100
    if "RiskScore" in out:out["RiskScore_Pct"]=out["RiskScore"].rank(pct=True,ascending=False)*100
    inputs=pd.DataFrame(index=out.index)
    for m in cfg["global"]:
        if f"{m}_Pct" in out:inputs[m]=out[f"{m}_Pct"]
    # ValueScore/QualityScore_Pct sont explicitement inclus dans inputs et
    # pondérés ici selon les poids GlobalScore transmis par l'appelant.
    out["GlobalScore"]=_weighted_average(inputs,cfg["global"]);out["GlobalScoreCoverage"]=coverage_for_global(inputs,cfg["global"])
    out=out.sort_values("GlobalScore",ascending=False,na_position="last").reset_index(drop=True);out["Rank"]=np.arange(1,len(out)+1)
    return out
