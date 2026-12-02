import os
from contextlib import contextmanager
from decimal import Decimal
import psycopg2
from psycopg2.extras import RealDictCursor


def get_database_url() -> str:
    """Récupère l'URL de connexion PostgreSQL depuis l'environnement ou Streamlit secrets."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url

    try:
        import streamlit as st
        if "DATABASE_URL" in st.secrets:
            return st.secrets["DATABASE_URL"]
        if "postgres" in st.secrets:
            pg = st.secrets["postgres"]
            return (
                f"postgresql://{pg['user']}:{pg['password']}"
                f"@{pg['host']}:{pg.get('port', 5432)}/{pg['dbname']}"
            )
    except Exception:
        pass

    return "postgresql://postgres:evbYwdacAy3fn05z@localhost:5432/finance_analyzer"


@contextmanager
def get_connection():
    """Context manager de connexion PostgreSQL avec psycopg2."""
    conn = psycopg2.connect(get_database_url())
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_watchlist_tables() -> None:
    """Crée les tables watchlists et watchlist_items si elles n'existent pas."""
    sql = """
    CREATE TABLE IF NOT EXISTS watchlists (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        user_id BIGINT NOT NULL,
        name VARCHAR(100) NOT NULL,
        description TEXT,
        is_default BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

        CONSTRAINT fk_watchlists_user
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        CONSTRAINT uq_user_watchlist_name
            UNIQUE (user_id, name)
    );

    CREATE TABLE IF NOT EXISTS watchlist_items (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        watchlist_id BIGINT NOT NULL,
        ticker VARCHAR(25) NOT NULL,
        asset_type VARCHAR(20),
        target_price NUMERIC(18, 6),
        notes VARCHAR(255),
        position INTEGER NOT NULL DEFAULT 0,
        added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

        CONSTRAINT fk_items_watchlist
            FOREIGN KEY (watchlist_id) REFERENCES watchlists(id) ON DELETE CASCADE,
        CONSTRAINT uq_watchlist_ticker
            UNIQUE (watchlist_id, ticker)
    );
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)


def get_user_watchlists(user_id: int) -> list[dict]:
    """Retourne toutes les watchlists d'un utilisateur."""
    query = """
    SELECT id, user_id, name, description, is_default, created_at, updated_at
    FROM watchlists
    WHERE user_id = %s
    ORDER BY is_default DESC, name ASC
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id,))
            return [dict(row) for row in cur.fetchall()]


def create_watchlist(
    user_id: int,
    name: str,
    description: str | None = None,
    is_default: bool = False,
) -> dict:
    """Crée une nouvelle watchlist pour un utilisateur et retourne la ligne créée."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Le nom de la watchlist ne peut pas être vide.")

    clean_desc = description.strip() if description and description.strip() else None

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if is_default:
                cur.execute(
                    "UPDATE watchlists SET is_default = FALSE, updated_at = NOW() WHERE user_id = %s",
                    (user_id,),
                )

            query = """
            INSERT INTO watchlists (user_id, name, description, is_default)
            VALUES (%s, %s, %s, %s)
            RETURNING id, user_id, name, description, is_default, created_at, updated_at
            """
            cur.execute(query, (user_id, clean_name, clean_desc, is_default))
            return dict(cur.fetchone())


def delete_watchlist(watchlist_id: int, user_id: int) -> None:
    """Supprime une watchlist appartenant à l'utilisateur."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM watchlists WHERE id = %s AND user_id = %s",
                (watchlist_id, user_id),
            )


def get_watchlist_items(watchlist_id: int) -> list[dict]:
    """Retourne les actifs d'une watchlist."""
    query = """
    SELECT id, watchlist_id, ticker, asset_type, target_price, notes, position, added_at
    FROM watchlist_items
    WHERE watchlist_id = %s
    ORDER BY position ASC, added_at DESC
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (watchlist_id,))
            return [dict(row) for row in cur.fetchall()]


def upsert_watchlist_item(
    watchlist_id: int,
    ticker: str,
    asset_type: str | None = None,
    target_price: float | None = None,
    notes: str | None = None,
) -> dict:
    """Ajoute un actif à une watchlist ou met à jour ses infos s'il existe déjà."""
    clean_ticker = ticker.strip().upper()
    if not clean_ticker:
        raise ValueError("Le ticker est obligatoire.")

    clean_type = asset_type.strip().upper() if asset_type and asset_type.strip() else None
    clean_notes = notes.strip() if notes and notes.strip() else None
    price_val = Decimal(str(target_price)) if target_price is not None else None

    query = """
    INSERT INTO watchlist_items (watchlist_id, ticker, asset_type, target_price, notes)
    VALUES (%s, %s, %s, %s, %s)
    ON CONFLICT (watchlist_id, ticker)
    DO UPDATE SET
        asset_type = COALESCE(EXCLUDED.asset_type, watchlist_items.asset_type),
        target_price = EXCLUDED.target_price,
        notes = EXCLUDED.notes
    RETURNING id, watchlist_id, ticker, asset_type, target_price, notes, position, added_at
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                query,
                (watchlist_id, clean_ticker, clean_type, price_val, clean_notes),
            )
            item = dict(cur.fetchone())
            cur.execute(
                "UPDATE watchlists SET updated_at = NOW() WHERE id = %s",
                (watchlist_id,),
            )
            return item


def delete_watchlist_item(item_id: int) -> None:
    """Supprime un actif d'une watchlist."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM watchlist_items WHERE id = %s", (item_id,))