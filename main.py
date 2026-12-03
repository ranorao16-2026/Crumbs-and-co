"""Crumb & Co. API and web server.  Run from this folder:  uvicorn main:app --reload --port 8000"""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import db
import security

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
ADMIN_PAGE = ROOT / "admin" / "admin.html"


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    yield


app = FastAPI(title="Crumb & Co. API", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
origins = ["http://127.0.0.1:5500", "http://localhost:5500", "http://127.0.0.1:3000", "http://localhost:3000"]
origins += [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Content-Type", "Authorization"])

post_limit = security.RateLimiter(20, 600)    # public forms: 20 per 10 minutes per IP
login_limit = security.RateLimiter(10, 600)   # admin login: 10 tries per 10 minutes per IP


def guard(request: Request, limiter):
    ip = request.client.host if request.client else "unknown"
    if not limiter.allow(ip):
        raise HTTPException(429, "Too many requests. Please try again later.")


def run(fn, *args):
    """Run a db function in one transaction and turn its errors into HTTP errors."""
    try:
        with db.db() as con:
            return fn(con, *args)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except db.NotFound as e:
        raise HTTPException(404, str(e))
    except db.Conflict as e:
        raise HTTPException(409, str(e))


def admin(authorization: str = Header(default="")):
    user = security.read_token(authorization.removeprefix("Bearer ").strip())
    if not user:
        raise HTTPException(401, "Please log in.")
    return user


# ---------- public ----------
@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/menu")
def public_menu():
    return run(db.get_menu)


@app.post("/api/orders", status_code=201)
def new_order(request: Request, payload: dict = Body(...)):
    guard(request, post_limit)
    if payload.get("hp"):
        return {"ok": True}
    oid, total = run(db.create_order, payload)
    return {"ok": True, "orderNo": oid, "total": total}


@app.post("/api/requests", status_code=201)
def new_request(request: Request, payload: dict = Body(...)):
    guard(request, post_limit)
    fields = payload.get("fields")
    if isinstance(fields, dict) and fields.get("hp"):
        return {"ok": True}
    return {"ok": True, "id": run(db.create_request, payload)}


# ---------- admin ----------
@app.post("/api/admin/login")
def login(request: Request, payload: dict = Body(...)):
    guard(request, login_limit)
    user, pw = str(payload.get("username", "")), str(payload.get("password", ""))
    with db.db() as con:
        row = con.execute("select pw_hash from admins where username=?", (user,)).fetchone()
    if not (row and security.verify_password(pw, row["pw_hash"])):
        raise HTTPException(401, "Wrong username or password.")
    return {"token": security.make_token(user)}


@app.get("/api/admin/orders")
def admin_orders(status: str = "", user: str = Depends(admin)):
    return run(db.list_orders, status or None)


@app.patch("/api/admin/orders/{oid}")
def admin_order_status(oid: int, payload: dict = Body(...), user: str = Depends(admin)):
    run(db.set_status, "orders", oid, payload.get("status"))
    return {"ok": True}


@app.get("/api/admin/requests")
def admin_requests(status: str = "", user: str = Depends(admin)):
    return run(db.list_requests, status or None)


@app.patch("/api/admin/requests/{rid}")
def admin_request_status(rid: int, payload: dict = Body(...), user: str = Depends(admin)):
    run(db.set_status, "requests", rid, payload.get("status"))
    return {"ok": True}


@app.get("/api/admin/menu")
def admin_menu(user: str = Depends(admin)):
    return run(db.get_menu, True)


@app.post("/api/admin/menu/items", status_code=201)
def admin_add_item(payload: dict = Body(...), user: str = Depends(admin)):
    return {"ok": True, "id": run(db.create_item, payload)}


@app.put("/api/admin/menu/items/{iid}")
def admin_put_item(iid: str, payload: dict = Body(...), user: str = Depends(admin)):
    run(db.put_item, iid, payload)
    return {"ok": True}


@app.patch("/api/admin/menu/items/{iid}")
def admin_patch_item(iid: str, payload: dict = Body(...), user: str = Depends(admin)):
    run(db.patch_item, iid, payload)
    return {"ok": True}


@app.delete("/api/admin/menu/items/{iid}")
def admin_delete_item(iid: str, user: str = Depends(admin)):
    run(db.delete_item, iid)
    return {"ok": True}


# ---------- pages (registered last so /api and /admin win) ----------
@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(ADMIN_PAGE)


app.mount("/", StaticFiles(directory=FRONT, html=True), name="site")
