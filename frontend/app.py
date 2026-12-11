import os
import requests
import streamlit as st
API = os.environ["BACKEND_URL"]
SORT_LABELS = {"newest": "Najnowsze", "price_asc": "Cena rosnąco", "price_desc": "Cena malejąco"}
st.set_page_config(page_title="Mini Marketplace", layout="wide")
def api(method, path, **kwargs):
    """Jedyne miejsce, z którego frontend łączy się z backendem."""
    try:
        return requests.request(method, f"{API}{path}", timeout=5, **kwargs)
    except requests.RequestException:
        st.error("Backend niedostępny — serwer API nie odpowiada.")
        st.stop()
def show_error(response):
    """Pokazuje błąd zwrócony przez backend: 503, 400 z listą pól albo inny kod."""
    if response.status_code == 503:
        st.warning("Backend działa, ale baza danych jest niedostępna.")
        return
    body = response.json()
    st.error(body.get("detail", f"Błąd {response.status_code}"))
    for err in body.get("errors", []):
        st.write(f"- **{err['field']}**: {err['message']}")
# kategorie z API: id -> nazwa (do wyświetlania) i nazwa -> id (do formularzy)
r = api("GET", "/categories")
if r.status_code != 200:
    show_error(r)
    st.stop()
categories = {c["id"]: c["name"] for c in r.json()}
category_ids = {name: cid for cid, name in categories.items()}
st.sidebar.title("Mini Marketplace")
view = st.sidebar.radio("Widok", ["Ogłoszenia", "Szczegóły ogłoszenia", "Dodaj ogłoszenie"])
# Wyszukiwarka i lista
if view == "Ogłoszenia":
    st.title("Ogłoszenia")
    q = st.text_input("Czego szukasz?")
    c1, c2, c3, c4 = st.columns(4)
    category = c1.selectbox("Kategoria", ["Wszystkie", *category_ids])
    min_price = c2.number_input("Cena od (zł)", min_value=0.0, step=10.0)
    max_price = c3.number_input("Cena do (zł), 0 = bez limitu", min_value=0.0, step=10.0)
    sort = c4.selectbox("Sortuj", list(SORT_LABELS), format_func=SORT_LABELS.get)
    params = {"sort": sort}
    if q:
        params["q"] = q
    if category != "Wszystkie":
        params["category_id"] = category_ids[category]
    if min_price > 0:
        params["min_price"] = min_price
    if max_price > 0:
        params["max_price"] = max_price
    r = api("GET", "/listings", params=params)
    if r.status_code != 200:
        show_error(r)
        st.stop()
    listings = r.json()
    st.caption(f"Wyniki: {len(listings)}")
    for item in listings:
        with st.container(border=True):
            st.subheader(f"#{item['id']} {item['title']} — {item['price']} zł")
            st.caption(f"{categories.get(item['category_id'], 'bezkategorii')} · {item.get('city') or '—'}")
            st.write(item["description"] or "Brak opisu")
# Szczegóły jednego ogłoszenia
elif view == "Szczegóły ogłoszenia":
    st.title("Szczegóły ogłoszenia")
    listing_id = int(st.number_input("Numer ogłoszenia (id)", min_value=1, step=1, value=1))
    r = api("GET", f"/listings/{listing_id}")
    if r.status_code != 200:
        show_error(r)
        st.stop()
    item = r.json()
    st.subheader(item["title"])
    st.metric("Cena", f"{item['price']} zł")
    st.write(f"**Kategoria:** {categories.get(item['category_id'], 'bez kategorii')})")
    st.write(f"**Miasto:** {item.get('city') or '—'}")
    st.write(f"**Dodano:** {item['created_at'][:16].replace('T', ' ')}")
    st.write(item["description"] or "Brak opisu")
    if st.button("Usuń ogłoszenie", type="primary"):
        r = api("DELETE", f"/listings/{listing_id}")
        if r.status_code == 204:
            st.success("Usunięto ogłoszenie.")
        else:
            show_error(r)
# Formularz dodawania
else:
    st.title("Dodaj ogłoszenie")
    with st.form("new_listing", clear_on_submit=True):
        title = st.text_input("Tytuł")
        description = st.text_area("Opis")
        price = st.number_input("Cena (zł)", min_value=0.0, step=1.0)
        city = st.text_input("Miasto")
        category = st.selectbox("Kategoria", list(category_ids))
        submitted = st.form_submit_button("Dodaj ogłoszenie")
    if submitted:
        r = api("POST", "/listings", json={"title": title, "description": description, "price": price, "city": city or None, "category_id": category_ids[category], })
        if r.status_code == 201:
            st.success(f"Dodano ogłoszenie #{r.json()['id']}")
        else:
            show_error(r)