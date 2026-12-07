"""Opérations SQL des watchlists utilisateur."""
from decimal import Decimal
from psycopg2.extras import RealDictCursor
from db import get_connection


def get_user_watchlists(user_id: int) -> list[dict]:
    """Retourne les watchlists d'un utilisateur."""
    with get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT id,user_id,name,description,is_default,created_at,updated_at FROM watchlists WHERE user_id=%s ORDER BY is_default DESC,name ASC", (user_id,))
        return [dict(r) for r in cur.fetchall()]


def create_watchlist(user_id: int, name: str, description: str | None = None, is_default: bool = False) -> dict:
    """Crée une watchlist."""
    name = name.strip()
    if not name: raise ValueError("Le nom de la watchlist ne peut pas être vide.")
    desc = description.strip() if description and description.strip() else None
    with get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        if is_default: cur.execute("UPDATE watchlists SET is_default=FALSE,updated_at=NOW() WHERE user_id=%s", (user_id,))
        cur.execute("INSERT INTO watchlists(user_id,name,description,is_default) VALUES(%s,%s,%s,%s) RETURNING *", (user_id,name,desc,is_default))
        return dict(cur.fetchone())


def delete_watchlist(watchlist_id: int, user_id: int) -> None:
    """Supprime une watchlist appartenant à l'utilisateur."""
    with get_connection() as conn, conn.cursor() as cur: cur.execute("DELETE FROM watchlists WHERE id=%s AND user_id=%s", (watchlist_id,user_id))


def get_watchlist_items(watchlist_id: int) -> list[dict]:
    """Retourne le contenu d'une watchlist."""
    with get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT id,watchlist_id,ticker,asset_type,target_price,notes,position,added_at FROM watchlist_items WHERE watchlist_id=%s ORDER BY position,added_at DESC", (watchlist_id,))
        return [dict(r) for r in cur.fetchall()]


def upsert_watchlist_item(watchlist_id: int, ticker: str, asset_type: str | None = None, target_price: float | None = None, notes: str | None = None) -> dict:
    """Ajoute un actif ou actualise ses métadonnées."""
    ticker = ticker.strip().upper()
    if not ticker: raise ValueError("Le ticker est obligatoire.")
    asset_type = asset_type.strip().upper() if asset_type and asset_type.strip() else None
    notes = notes.strip() if notes and notes.strip() else None
    price = Decimal(str(target_price)) if target_price is not None else None
    with get_connection() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("INSERT INTO watchlist_items(watchlist_id,ticker,asset_type,target_price,notes) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(watchlist_id,ticker) DO UPDATE SET asset_type=COALESCE(EXCLUDED.asset_type,watchlist_items.asset_type),target_price=EXCLUDED.target_price,notes=EXCLUDED.notes RETURNING *", (watchlist_id,ticker,asset_type,price,notes))
        item = dict(cur.fetchone())
        cur.execute("UPDATE watchlists SET updated_at=NOW() WHERE id=%s", (watchlist_id,))
        return item


def delete_watchlist_item(item_id: int) -> None:
    """Supprime un élément de watchlist."""
    with get_connection() as conn, conn.cursor() as cur: cur.execute("DELETE FROM watchlist_items WHERE id=%s", (item_id,))
