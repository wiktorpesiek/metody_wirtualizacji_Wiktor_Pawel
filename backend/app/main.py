from decimal import Decimal
from typing import Literal

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field

from app.db import get_conn

app = FastAPI(title="Mini Marketplace API")

# kolumny zwracane w odpowiedziach o ogłoszeniach
COLUMNS = "id, title, description, price, city, category_id, created_at"

# SELECT z JOIN-em: każde ogłoszenie dostaje nazwę swojej kategorii (relacja 1-N)
LIST_SQL = """
SELECT l.id, l.title, l.description, l.price, l.city, l.category_id,
       c.name AS category, l.created_at
FROM listings l
LEFT JOIN categories c ON c.id = l.category_id
"""

# ORDER BY nie da się sparametryzować -> dozwolone tylko wartości z tej białej listy
SORTS = {
    "newest": "l.created_at DESC",
    "price_asc": "l.price ASC",
    "price_desc": "l.price DESC",
}


class ListingIn(BaseModel):
    """Dane ogłoszenia przysyłane przez klienta. Nie ufamy im -> walidujemy każde pole."""
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    city: str | None = Field(default=None, max_length=100)
    category_id: int | None = None


#obsługa błędów 

@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    """Błędne dane wejściowe -> 400 z listą pól, które nie przeszły walidacji."""
    errors = [
        {"field": ".".join(str(part) for part in err["loc"][1:]), "message": err["msg"]}
        for err in exc.errors()
    ]
    return JSONResponse(status_code=400, content={"detail": "Błędne dane wejściowe", "errors": errors})


@app.exception_handler(psycopg.OperationalError)
async def db_unavailable(request: Request, exc: psycopg.OperationalError):
    """Baza nie odpowiada -> 503 zamiast ogólnego 500."""
    return JSONResponse(status_code=503, content={"detail": "Baza danych niedostępna"})


# ---------- endpointy ----------

@app.get("/health")
def health():
    with get_conn() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}



@app.get("/listings")
def search_listings(
    q: str | None = Query(None, max_length=100),
    category_id: int | None = None,
    city: str | None = None,
    min_price: Decimal | None = Query(None, ge=0),
    max_price: Decimal | None = Query(None, ge=0),
    sort: Literal["newest", "price_asc", "price_desc"] = "newest",
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Lista ogłoszeń z filtrami i nazwą kategorii. Wartości zawsze przez %s."""
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(400, "min_price nie może być większe niż max_price")

    where, params = [], []
    if q:
        where.append("(l.title ILIKE %s OR l.description ILIKE %s)")
        params += [f"%{q}%", f"%{q}%"]
    if category_id is not None:
        where.append("l.category_id = %s")
        params.append(category_id)
    if city:
        where.append("l.city ILIKE %s")
        params.append(city)
    if min_price is not None:
        where.append("l.price >= %s")
        params.append(min_price)
    if max_price is not None:
        where.append("l.price <= %s")
        params.append(max_price)

    sql = LIST_SQL
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {SORTS[sort]} LIMIT %s OFFSET %s"
    params += [limit, offset]

    with get_conn() as conn:
        return conn.execute(sql, params).fetchall()

    

@app.get("/listings/{listing_id}")
def get_listing(listing_id: int):
    with get_conn() as conn:
        row = conn.execute(LIST_SQL + " WHERE l.id = %s", (listing_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Ogłoszenie nie istnieje")
    return row



@app.get("/categories")
def list_categories():
    with get_conn() as conn:
        return conn.execute("SELECT id, name FROM categories ORDER BY name").fetchall()


@app.post("/listings", status_code=201)
def create_listing(data: ListingIn):
    try:
        with get_conn() as conn:
            return conn.execute(
                f"""INSERT INTO listings (title, description, price, city, category_id)
                    VALUES (%s, %s, %s, %s, %s) RETURNING {COLUMNS}""",
                (data.title, data.description, data.price, data.city, data.category_id),
            ).fetchone()
    except ForeignKeyViolation:
        raise HTTPException(400, "Kategoria nie istnieje")
@app.put("/listings/{listing_id}")
def update_listing(listing_id: int, data: ListingIn):
    """Pełna aktualizacja ogłoszenia (PUT = podmieniamy wszystkie pola)."""
    try:
        with get_conn() as conn:
            row = conn.execute(
                f"""UPDATE listings
                    SET title = %s, description = %s, price = %s, city = %s, category_id = %s
                    WHERE id = %s RETURNING {COLUMNS}""",
                (data.title, data.description, data.price, data.city,
                 data.category_id, listing_id),
            ).fetchone()
    except ForeignKeyViolation:
        raise HTTPException(400, "Kategoria nie istnieje")
    if row is None:
        raise HTTPException(404, "Ogłoszenie nie istnieje")
    return row
@app.delete("/listings/{listing_id}", status_code=204)
def delete_listing(listing_id: int):
    with get_conn() as conn:
        deleted = conn.execute(
            "DELETE FROM listings WHERE id = %s RETURNING id", (listing_id,)
        ).fetchone()
    if deleted is None:
        raise HTTPException(404, "Ogłoszenie nie istnieje")
    return Response(status_code=204)



@app.get("/categories/{category_id}/listings")
def category_listings(category_id: int):
    """Relacja 1-N: kategoria i wszystkie jej ogłoszenia; 404 gdy kategoria nie istnieje."""
    with get_conn() as conn:
        category = conn.execute(
            "SELECT id, name FROM categories WHERE id = %s", (category_id,)
        ).fetchone()
        if category is None:
            raise HTTPException(404, "Kategoria nie istnieje")
        listings = conn.execute(
            LIST_SQL + " WHERE l.category_id = %s ORDER BY l.created_at DESC", (category_id,)
        ).fetchall()
    return {"category": category, "listings": listings}
