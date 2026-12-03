# Crumb & Co. Website (frontend + backend + database)

```
crumb-and-co/
  frontend/   index.html           (the website, one file)
  backend/    FastAPI server, SQLite database (created on first run), tests
  admin/      admin.html               (admin panel, served at /admin)
```

## Run everything (recommended): frontend + backend + database together
1. Install Python 3.10 or newer.
2. Open the `crumb-and-co` folder in VS Code, open a terminal (Terminal > New Terminal) and run:
   ```
   cd backend
   python -m venv venv
   venv\Scripts\activate          (Windows)   |   source venv/bin/activate   (Mac/Linux)
   pip install -r requirements.txt
   uvicorn main:app --reload --port 8000
   ```
3. Open http://localhost:8000 for the website and http://localhost:8000/admin for the admin panel.
4. On the very first start the terminal prints the admin username and a random password. Save it.
   To choose your own: `python manage.py set-admin admin` (or set ADMIN_USERNAME and ADMIN_PASSWORD before the first start).
5. API documentation: http://localhost:8000/api/docs

## Run only the frontend (no backend)
From the `frontend` folder run `python -m http.server 8000` (or `npx serve .`, or VS Code Live Server) and open the address shown.
Without the backend the site uses the menu stored inside index.html and orders still go to WhatsApp.
If you run the frontend on one port and the backend on another, set `"apiBase":"http://127.0.0.1:8000"` in the CFG block of index.html.

## How frontend and backend are connected
- On load the site fetches the menu from `GET /api/menu`. If the backend is not reachable it falls back to the menu inside index.html.
- "Send on WhatsApp" first saves the order with `POST /api/orders`, then opens WhatsApp as before. Prices are recalculated on the server from the database; prices sent by the browser are ignored.
- The cake request and contact forms save with `POST /api/requests`, then open WhatsApp.
- In the admin panel you log in, see orders and requests, change their status, and edit the menu (price, name, hide an item, mark sold out, add or delete items). Menu changes show on the website after a refresh.

## Before going live
- Replace SAMPLE data in `frontend/index.html` (CFG block: name, address, phone, WhatsApp number, hours) and in the admin Menu tab. The seed menu in `backend/seed_menu.json` is only used the first time the database is created.
- Delete `backend/data/crumb.db` to start again with a fresh database.
- Set a strong admin password. Run behind HTTPS. If you use a proxy, rate limiting sees the proxy address, so configure it to pass the real client IP.
- SQLite is one file: back up `backend/data/crumb.db` and keep `backend/data/secret.key` private. Choose a host with a persistent disk.
- Delivery fee is not stored in the database (it is only shown in the WhatsApp message); orders save the item subtotal.

## Tests
`cd backend` then `python tests/test_backend.py` checks the database logic, price recalculation, validation, admin password hashing, tokens and rate limiting.
