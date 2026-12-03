"""Run:  python tests/test_backend.py   (from the backend folder). Tests the data layer and security, no server needed."""
import os, sys, tempfile
from pathlib import Path

os.environ["CRUMB_DATA_DIR"] = tempfile.mkdtemp()
os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"] = "boss", "correct-horse-1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db, security  # noqa: E402


def raises(fn, exc, text=""):
    try:
        fn()
    except exc as e:
        assert text in str(e), (text, str(e))
        return
    raise AssertionError("expected " + exc.__name__)


db.init_db()
with db.db() as con:
    m = db.get_menu(con)
    assert len(m["items"]) == 12 and len(m["categories"]) == 7
    cake = next(i for i in m["items"] if i["id"] == "cake-choc-001")
    assert cake["options"][0]["choices"][1]["priceDelta"] == 1700 and cake["priceFrom"] is True
    assert next(i for i in m["items"] if i["id"] == "drink-shake-002")["soldOut"] is True

    # order: prices come from the database, 2 x (1800 + 1700) + 3 x 220
    oid, total = db.create_order(con, {"name": "Ayesha", "phone": "0300 1234567", "type": "delivery", "address": "House 12",
        "items": [{"itemId": "cake-choc-001", "qty": 2, "options": ["size:2lb"]}, {"itemId": "bread-milk-001", "qty": 3}],
        "price": 1, "total": 1})
    assert total == 2 * 3500 + 3 * 220, total
    o = db.list_orders(con)[0]
    assert o["id"] == oid and o["subtotal"] == total and len(o["items"]) == 2 and o["items"][0]["options"] == ["2 lb"]

    base = {"name": "A", "phone": "03001234567", "type": "pickup", "items": [{"itemId": "bread-milk-001", "qty": 1}]}
    raises(lambda: db.create_order(con, {**base, "phone": "123"}), ValueError, "phone")
    raises(lambda: db.create_order(con, {**base, "type": "delivery"}), ValueError, "address")
    raises(lambda: db.create_order(con, {**base, "items": []}), ValueError, "1 to 50")
    raises(lambda: db.create_order(con, {**base, "items": [{"itemId": "drink-shake-002", "qty": 1}]}), ValueError, "sold out")
    raises(lambda: db.create_order(con, {**base, "items": [{"itemId": "nope", "qty": 1}]}), ValueError, "not available")
    raises(lambda: db.create_order(con, {**base, "items": [{"itemId": "bread-milk-001", "qty": 21}]}), ValueError, "Quantity")
    raises(lambda: db.create_order(con, {**base, "items": [{"itemId": "cake-choc-001", "qty": 1, "options": ["size:9lb"]}]}), ValueError, "option")

    # requests
    cake_req = {"kind": "cake", "fields": {"name": "A", "phone": "03001234567", "occasion": "Birthday", "product": "Cake", "size": "1 lb",
                "flavour": "Vanilla", "date": "2026-12-01", "time": "18:00", "fulfil": "Pickup", "evil": "x"}}
    rid = db.create_request(con, cake_req)
    r = db.list_requests(con)[0]
    assert r["id"] == rid and "evil" not in r["data"] and r["contact"] == "03001234567"
    raises(lambda: db.create_request(con, {"kind": "cake", "fields": {"name": "A"}}), ValueError, "required")
    db.create_request(con, {"kind": "contact", "fields": {"name": "B", "contact": "b@x.com", "subject": "General", "message": "Hi"}})

    # status changes
    db.set_status(con, "orders", oid, "confirmed")
    assert db.list_orders(con, "confirmed")[0]["id"] == oid
    raises(lambda: db.set_status(con, "orders", oid, "bogus"), ValueError)
    raises(lambda: db.set_status(con, "orders", 9999, "new"), db.NotFound)

    # admin menu management
    db.patch_item(con, "bread-milk-001", {"price": 250, "soldOut": True})
    raises(lambda: db.patch_item(con, "bread-milk-001", {"price": "free"}), ValueError)
    assert next(i for i in db.get_menu(con)["items"] if i["id"] == "bread-milk-001")["price"] == 250
    db.create_item(con, {"id": "cake-van-003", "name": "Test Cake", "category": "cakes", "price": 999, "tags": ["new"],
                         "options": [{"id": "size", "label": "Size", "choices": [{"id": "s", "label": "S", "priceDelta": 0}]}]})
    raises(lambda: db.create_item(con, {"id": "cake-van-003", "name": "x", "category": "cakes", "price": 1}), db.Conflict)
    raises(lambda: db.create_item(con, {"id": "bad id!", "name": "x", "category": "cakes", "price": 1}), ValueError)
    raises(lambda: db.create_item(con, {"id": "okid-1", "name": "x", "category": "nope", "price": 1}), ValueError, "category")
    db.patch_item(con, "cake-van-003", {"available": False})
    assert "cake-van-003" not in [i["id"] for i in db.get_menu(con)["items"]]
    assert "cake-van-003" in [i["id"] for i in db.get_menu(con, True)["items"]]
    db.delete_item(con, "cake-van-003")
    raises(lambda: db.delete_item(con, "cake-van-003"), db.NotFound)

# security
with db.db() as con:
    row = con.execute("select pw_hash from admins where username='boss'").fetchone()
assert security.verify_password("correct-horse-1", row["pw_hash"]) and not security.verify_password("wrong", row["pw_hash"])
tok = security.make_token("boss")
import base64
forged = base64.urlsafe_b64encode(b"evil|9999999999|" + base64.urlsafe_b64decode(tok.encode()).decode().rsplit("|", 1)[1].encode()).decode()
assert security.read_token(tok) == "boss" and security.read_token(forged) is None and security.read_token("junk") is None
assert security.read_token(security.make_token("boss", hours=-1)) is None
rl = security.RateLimiter(3, 60)
assert [rl.allow("ip") for _ in range(4)] == [True, True, True, False] and rl.allow("other")
print("ALL BACKEND TESTS PASSED")
