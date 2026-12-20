import pandas as pd

df = pd.read_csv("PortfolioFA.csv")
df.to_excel("PortfolioFAEX.xlsx", index=False)
