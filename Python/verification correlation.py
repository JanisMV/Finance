import pandas as pd
import numpy as np
import yfinance as yf
import seaborn as sns
import matplotlib.pyplot as plt

# ==========================================
# PARAMETRES
# ==========================================

INPUT_FILE = "Metrics/HRP_Selected.csv"
YEARS_HISTORY = 1

# ==========================================
# CHARGEMENT
# ==========================================

selected = pd.read_csv(INPUT_FILE)

tickers = selected["Ticker"].tolist()

print("Tickers sélectionnés :")
print(tickers)

# ==========================================
# HISTORIQUE
# ==========================================

prices = yf.download(
    tickers,
    period=f"{YEARS_HISTORY}y",
    auto_adjust=True,
    progress=False
)

if isinstance(prices.columns, pd.MultiIndex):
    prices = prices["Close"]

returns = prices.pct_change(fill_method=None).dropna()

# ==========================================
# MATRICE DE CORRELATION
# ==========================================

corr = returns.corr()

print("\n===== MATRICE DE CORRELATION =====\n")
print(corr.round(3))

# ==========================================
# HEATMAP
# ==========================================

plt.figure(figsize=(12, 10))

sns.heatmap(
    corr,
    cmap="RdYlGn_r",
    center=0,
    vmin=-1,
    vmax=1,
    square=True
)

corr_values = corr.values
# ==========================================
# STATISTIQUES DE CORRELATION
# ==========================================

corr_values = corr.values

# on retire la diagonale (=1)
upper = corr_values[
    np.triu_indices_from(corr_values, k=1)
]

avg_corr = upper.mean()
min_corr = upper.min()
max_corr = upper.max()

print("\n===== STATISTIQUES =====\n")

print(f"Corrélation moyenne : {avg_corr:.3f}")
print(f"Corrélation minimum : {min_corr:.3f}")
print(f"Corrélation maximum : {max_corr:.3f}")

plt.title("Matrice de corrélation - Portefeuille HRP")
plt.tight_layout()
plt.show()