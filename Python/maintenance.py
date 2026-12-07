"""Maintenance PostgreSQL à lancer séparément, hors transaction applicative."""
from db import get_connection


def vacuum_analyze():
    """Exécute VACUUM ANALYZE via une connexion autocommit dédiée."""
    from db import _configuration
    import psycopg2
    conn=psycopg2.connect(**_configuration())
    try:
        conn.autocommit=True
        with conn.cursor() as cur:
            cur.execute("VACUUM (ANALYZE) stock_prices")
            cur.execute("ANALYZE stocks")
    finally:
        conn.close()

if __name__ == "__main__":
    vacuum_analyze()
