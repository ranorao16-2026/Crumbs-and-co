"""SQLite data layer for Crumb & Co. Standard library only. All prices are whole rupees."""
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import security

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CRUMB_DATA_DIR", BASE / "data"))
DB_PATH = DATA / "crumb.db"
SEED = BASE / "seed_menu.json"
TAGS = {"bestseller", "new", "eggless", "vegetarian", "spicy"}
ORDER_STATUSES = ("new", "confirmed", "preparing", "ready", "out_for_delivery", "completed", "cancelled")
REQUEST_STATUSES = ("new", "quoted", "advance_paid", "confirmed", "completed", "cancelled")


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


SCHEMA = """
create table if not exists categories(
  id text primary key, name text not null, sort_order integer not null default 0);
create table if not exists menu_items(
  id text primary key,
  category_id text not null references categories(id),
  name text not null, description text not null default '',
  price integer not null check(price >= 0), price_from integer not null default 0,
  serving text not null default '', image text not null default '', alt text not null default '',
  tags text not null default '[]', available integer not null default 1,
  sold_out integer not null default 0, sort_order integer not null default 0);
create table if not exists option_groups(
  item_id text not null references menu_items(id) on delete cascade,
  gid text not null, label text not null, sort_order integer not null default 0,
  primary key(item_id, gid));
create table if not exists option_choices(
  item_id text not null, gid text not null, cid text not null, label text not null,
  price_delta integer not null default 0, sort_order integer not null default 0,
  primary key(item_id, gid, cid),
  foreign key(item_id, gid) references option_groups(item_id, gid) on delete cascade);
create table if not exists orders(
  id integer primary key autoincrement,
  created_at text not null default (datetime('now')),
  name text not null, phone text not null,
  fulfilment text not null check(fulfilment in ('pickup','delivery')),
  address text not null default '', preferred_time text not null default '',
  notes text not null default '', subtotal integer not null,
  status text not null default 'new');
create table if not exists order_items(
  id integer primary key autoincrement,
  order_id integer not null references orders(id) on delete cascade,
  item_id text not null, name text not null, options text not null default '[]',
  unit_price integer not null, qty integer not null, line_total integer not null);
create table if not exists requests(
  id integer primary key autoincrement,
  created_at text not null default (datetime('now')),
  kind text not null check(kind in ('cake','contact')),
  name text not null, contact text not null, data text not null,
  status text not null default 'new');
create table if not exists admins(username text primary key, pw_hash text not null);
"""


def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys = on")
    return con


@contextmanager
def db():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# ---------- setup ----------
def init_schema():
    with db() as con:
        con.executescript(SCHEMA)


def init_db():
    init_schema()
    with db() as con:
        seed_menu(con)
        ensure_admin(con)


def seed_menu(con):
    if con.execute("select 1 from categories").fetchone() or not SEED.exists():
        return
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    for c in seed["categories"]:
        con.execute("insert into categories(id,name,sort_order) values(?,?,?)", (c["id"], c["name"], c["order"]))
    for i, item in enumerate(seed["items"]):
        save_item(con, clean_item(con, item), sort=i)


def ensure_admin(con):
    if con.execute("select 1 from admins").fetchone():
        return
    user = os.environ.get("ADMIN_USERNAME", "admin")
    pw = os.environ.get("ADMIN_PASSWORD")
    generated = not pw
    if generated:
        pw = secrets.token_urlsafe(9)
    con.execute("insert into admins(username,pw_hash) values(?,?)", (user, security.hash_password(pw)))
    if generated:
        print("\n" + "=" * 56)
        print(f" FIRST ADMIN CREATED  username: {user}   password: {pw}")
        print(" Save this now. Change it with: python manage.py set-admin " + user)
        print("=" * 56 + "\n")


# ---------- validation helpers ----------
def _s(v, field, mx, required=False):
    v = "" if v is None else str(v).strip()
    if required and not v:
        raise ValueError(f"{field} is required.")
    if len(v) > mx:
        raise ValueError(f"{field} is too long.")
    return v


def _int(v, field, lo=0, hi=1_000_000):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
        raise ValueError(f"{field} must be a whole number.")
    v = int(v)
    if not lo <= v <= hi:
        raise ValueError(f"{field} is out of range.")
    return v


def _ident(v, field):
    v = _s(v, field, 30, True)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", v):
        raise ValueError(f"{field} may use letters, numbers, dash and underscore only.")
    return v


def clean_item(con, d):
    if not isinstance(d, dict):
        raise ValueError("Invalid item.")
    iid = _s(d.get("id"), "id", 60, True).lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,59}", iid):
        raise ValueError("id may use lowercase letters, numbers and dashes only.")
    cat = _s(d.get("category"), "category", 40, True)
    if not con.execute("select 1 from categories where id=?", (cat,)).fetchone():
        raise ValueError("Unknown category.")
    tags = d.get("tags") or []
    if not isinstance(tags, list) or any(t not in TAGS for t in tags):
        raise ValueError("Tags must be from: " + ", ".join(sorted(TAGS)) + ".")
    opts_in = d.get("options") or []
    if not isinstance(opts_in, list) or len(opts_in) > 5:
        raise ValueError("Invalid options.")
    opts = []
    for g in opts_in:
        chs = g.get("choices") if isinstance(g, dict) else None
        if not isinstance(chs, list) or not 1 <= len(chs) <= 10 or not all(isinstance(c, dict) for c in chs):
            raise ValueError("Each option needs 1 to 10 choices.")
        opts.append({
            "id": _ident(g.get("id"), "option id"),
            "label": _s(g.get("label"), "option label", 60, True),
            "choices": [{
                "id": _ident(c.get("id"), "choice id"),
                "label": _s(c.get("label"), "choice label", 60, True),
                "priceDelta": _int(c.get("priceDelta", 0), "priceDelta", -1_000_000, 1_000_000),
            } for c in chs],
        })
    return {
        "id": iid, "name": _s(d.get("name"), "name", 100, True), "category": cat,
        "description": _s(d.get("description"), "description", 300),
        "price": _int(d.get("price"), "price"), "priceFrom": bool(d.get("priceFrom", False)),
        "serving": _s(d.get("serving"), "serving", 100), "image": _s(d.get("image"), "image", 300),
        "alt": _s(d.get("alt"), "alt", 150), "tags": tags,
        "available": bool(d.get("available", True)), "soldOut": bool(d.get("soldOut", False)),
        "options": opts,
    }


# ---------- menu ----------
def save_item(con, it, sort=None):
    if sort is None:
        row = con.execute("select sort_order from menu_items where id=?", (it["id"],)).fetchone()
        sort = row["sort_order"] if row else con.execute("select coalesce(max(sort_order),0)+1 from menu_items").fetchone()[0]
    con.execute(
        """insert into menu_items(id,category_id,name,description,price,price_from,serving,image,alt,tags,available,sold_out,sort_order)
           values(?,?,?,?,?,?,?,?,?,?,?,?,?)
           on conflict(id) do update set category_id=excluded.category_id, name=excluded.name,
             description=excluded.description, price=excluded.price, price_from=excluded.price_from,
             serving=excluded.serving, image=excluded.image, alt=excluded.alt, tags=excluded.tags,
             available=excluded.available, sold_out=excluded.sold_out""",
        (it["id"], it["category"], it["name"], it["description"], it["price"], int(it["priceFrom"]),
         it["serving"], it["image"], it["alt"], json.dumps(it["tags"]), int(it["available"]),
         int(it["soldOut"]), sort))
    con.execute("delete from option_groups where item_id=?", (it["id"],))
    for gi, g in enumerate(it["options"]):
        con.execute("insert into option_groups(item_id,gid,label,sort_order) values(?,?,?,?)", (it["id"], g["id"], g["label"], gi))
        for ci, c in enumerate(g["choices"]):
            con.execute("insert into option_choices(item_id,gid,cid,label,price_delta,sort_order) values(?,?,?,?,?,?)",
                        (it["id"], g["id"], c["id"], c["label"], c["priceDelta"], ci))


def create_item(con, d):
    it = clean_item(con, d)
    if con.execute("select 1 from menu_items where id=?", (it["id"],)).fetchone():
        raise Conflict("An item with this id already exists.")
    save_item(con, it)
    return it["id"]


def put_item(con, iid, d):
    if not con.execute("select 1 from menu_items where id=?", (iid,)).fetchone():
        raise NotFound("Item not found.")
    save_item(con, clean_item(con, {**d, "id": iid}))


PATCHABLE = {"name": "name", "description": "description", "price": "price", "serving": "serving",
             "image": "image", "alt": "alt", "priceFrom": "price_from", "available": "available", "soldOut": "sold_out"}
BOOLS = ("priceFrom", "available", "soldOut")


def patch_item(con, iid, d):
    if not con.execute("select 1 from menu_items where id=?", (iid,)).fetchone():
        raise NotFound("Item not found.")
    sets, vals = [], []
    for k, col in PATCHABLE.items():
        if k not in d:
            continue
        v = d[k]
        if k in BOOLS:
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false.")
            v = int(v)
        elif k == "price":
            v = _int(v, "price")
        else:
            v = _s(v, k, 300, required=(k == "name"))
        sets.append(f"{col}=?")
        vals.append(v)
    if not sets:
        raise ValueError("Nothing to update.")
    con.execute(f"update menu_items set {', '.join(sets)} where id=?", (*vals, iid))


def delete_item(con, iid):
    if not con.execute("delete from menu_items where id=?", (iid,)).rowcount:
        raise NotFound("Item not found.")


def get_menu(con, include_hidden=False):
    cats = [{"id": r["id"], "name": r["name"], "order": r["sort_order"]}
            for r in con.execute("select * from categories order by sort_order")]
    q = "select * from menu_items" + ("" if include_hidden else " where available=1") + " order by sort_order, name"
    items = []
    for r in con.execute(q).fetchall():
        it = {"id": r["id"], "name": r["name"], "category": r["category_id"], "description": r["description"],
              "price": r["price"], "priceFrom": bool(r["price_from"]), "serving": r["serving"],
              "image": r["image"], "alt": r["alt"], "tags": json.loads(r["tags"]),
              "available": bool(r["available"]), "soldOut": bool(r["sold_out"])}
        groups = con.execute("select gid,label from option_groups where item_id=? order by sort_order", (r["id"],)).fetchall()
        if groups:
            it["options"] = [{"id": g["gid"], "label": g["label"], "choices": [
                {"id": c["cid"], "label": c["label"], "priceDelta": c["price_delta"]}
                for c in con.execute("select cid,label,price_delta from option_choices where item_id=? and gid=? order by sort_order",
                                     (r["id"], g["gid"]))]} for g in groups]
        items.append(it)
    return {"categories": cats, "items": items}


# ---------- orders ----------
def create_order(con, d):
    """Validate an order and recompute every price from the database (client prices are never trusted)."""
    name = _s(d.get("name"), "name", 100, True)
    phone = _s(d.get("phone"), "phone", 30, True)
    if len(re.sub(r"\D", "", phone)) < 10:
        raise ValueError("Please enter a valid phone number.")
    ful = d.get("type")
    if ful not in ("pickup", "delivery"):
        raise ValueError("type must be pickup or delivery.")
    addr = _s(d.get("address"), "address", 300)
    if ful == "delivery" and not addr:
        raise ValueError("Delivery address is required.")
    when, notes = _s(d.get("time"), "time", 100), _s(d.get("notes"), "notes", 300)
    lines = d.get("items")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise ValueError("An order needs 1 to 50 items.")
    rows, subtotal = [], 0
    for ln in lines:
        if not isinstance(ln, dict):
            raise ValueError("Invalid item line.")
        iid, qty = str(ln.get("itemId", "")), ln.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 20:
            raise ValueError("Quantity must be between 1 and 20.")
        it = con.execute("select * from menu_items where id=?", (iid,)).fetchone()
        if not it or not it["available"]:
            raise ValueError(f"Item is not available: {iid}")
        if it["sold_out"]:
            raise ValueError(f"{it['name']} is sold out today.")
        opts = ln.get("options") or []
        if not isinstance(opts, list) or len(opts) > 10:
            raise ValueError("Invalid options.")
        unit, labels = it["price"], []
        for o in opts:
            gid, _, cid = str(o).partition(":")
            ch = con.execute("select label,price_delta from option_choices where item_id=? and gid=? and cid=?",
                             (iid, gid, cid)).fetchone()
            if not ch:
                raise ValueError(f"Invalid option for {it['name']}.")
            unit += ch["price_delta"]
            labels.append(ch["label"])
        rows.append((iid, it["name"], json.dumps(labels), unit, qty, unit * qty))
        subtotal += unit * qty
    oid = con.execute("insert into orders(name,phone,fulfilment,address,preferred_time,notes,subtotal) values(?,?,?,?,?,?,?)",
                      (name, phone, ful, addr, when, notes, subtotal)).lastrowid
    con.executemany("insert into order_items(order_id,item_id,name,options,unit_price,qty,line_total) values(?,?,?,?,?,?,?)",
                    [(oid, *r) for r in rows])
    return oid, subtotal


def list_orders(con, status=None, limit=200):
    if status and status not in ORDER_STATUSES:
        raise ValueError("Unknown status.")
    q = "select * from orders" + (" where status=?" if status else "") + " order by id desc limit ?"
    out = []
    for o in con.execute(q, ((status,) if status else ()) + (limit,)).fetchall():
        d = dict(o)
        d["items"] = [{"name": i["name"], "qty": i["qty"], "unit_price": i["unit_price"], "options": json.loads(i["options"])}
                      for i in con.execute("select * from order_items where order_id=? order by id", (o["id"],))]
        out.append(d)
    return out


def set_status(con, table, ident, status):
    allowed = {"orders": ORDER_STATUSES, "requests": REQUEST_STATUSES}[table]
    if status not in allowed:
        raise ValueError("Unknown status.")
    if not con.execute(f"update {table} set status=? where id=?", (status, ident)).rowcount:
        raise NotFound("Not found.")


# ---------- requests (custom cake and contact) ----------
CAKE_FIELDS = ("name", "phone", "occasion", "product", "size", "flavour", "notes", "date", "time", "fulfil", "budget", "allergy")
CAKE_REQUIRED = ("name", "phone", "occasion", "product", "size", "flavour", "date", "time", "fulfil")
CONTACT_FIELDS = ("name", "contact", "subject", "message")


def create_request(con, d):
    kind, f = d.get("kind"), d.get("fields")
    if kind not in ("cake", "contact") or not isinstance(f, dict):
        raise ValueError("Invalid request.")
    allowed, required = (CAKE_FIELDS, CAKE_REQUIRED) if kind == "cake" else (CONTACT_FIELDS, CONTACT_FIELDS)
    data = {k: _s(f.get(k), k, 500) for k in allowed if f.get(k) not in (None, "")}
    for k in required:
        if not data.get(k):
            raise ValueError(f"{k} is required.")
    if kind == "cake" and len(re.sub(r"\D", "", data["phone"])) < 10:
        raise ValueError("Please enter a valid phone number.")
    contact = data["phone"] if kind == "cake" else data["contact"]
    return con.execute("insert into requests(kind,name,contact,data) values(?,?,?,?)",
                       (kind, data["name"], contact, json.dumps(data))).lastrowid


def list_requests(con, status=None, limit=200):
    if status and status not in REQUEST_STATUSES:
        raise ValueError("Unknown status.")
    q = "select * from requests" + (" where status=?" if status else "") + " order by id desc limit ?"
    out = []
    for r in con.execute(q, ((status,) if status else ()) + (limit,)).fetchall():
        d = dict(r)
        d["data"] = json.loads(d["data"])
        out.append(d)
    return out
