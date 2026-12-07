-- À exécuter une fois dans Supabase avant la prochaine synchronisation/calcul.
-- Fondamentaux yfinance sont gardés dans stocks, source de référence du classement.
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS trailing_pe double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS enterprise_to_ebitda double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS return_on_equity double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS profit_margin double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS total_debt double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS total_cash double precision;
ALTER TABLE stocks ADD COLUMN IF NOT EXISTS ebitda double precision;

-- Aucune migration de momentum12m requise : le nom historique reste en DB pour compatibilité.
-- L'application le charge sous momentum12_1 et le calcule bien en fenêtre 12-1.
