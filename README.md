# RCOA

Standalone RCOA application extracted from Regalytics: the React RCOA workspace,
FastAPI RCOA services, LDAP/JWT authentication, and pooled Teradata access.

## Features

- GL-SL, term-deposit, loan-type, SL-RCOA, TFC/Sukuk, manual-data, and adjustment mappings
- Date-scoped search, pagination, editing, insertion, and batch updates
- Start/end reporting and Excel report downloads
- Authenticated access and request-level operational logs

## Local setup

Use Python 3.12+ and Node.js 22+.

### Backend

From `backend/`:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item app/.env.example app/.env
Copy-Item app/services/user_permissions.example.json app/services/user_permissions.json
python generate_keys.py
```

Fill in the LDAP and Teradata settings in `app/.env`. Replace the example
username in `app/services/user_permissions.json` with the directory users who
should have the `RCOA` permission. Then start the API:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

API documentation: `http://127.0.0.1:8000/docs`.

### Frontend

From `frontend/`:

```powershell
npm ci
npm run dev
```

Open `http://127.0.0.1:8082`. The frontend uses `/api/`, which Vite proxies to
the backend on port 8000. `VITE_API_BASE_URL` can override the API location.

## Checks

```powershell
# From backend/
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests

# From frontend/
npm run lint
npm run build
```

Backend tests use synthetic data and dependency overrides.

## Container deployment

From the repository root:

```powershell
docker build -t rcoa .
docker run --rm -p 8080:8080 --env-file backend/app/.env -v "${PWD}/backend/app/services/user_permissions.json:/app/backend/app/services/user_permissions.json:ro" -v "${PWD}/backend/keys:/app/backend/keys:ro" rcoa
```

The container serves the frontend and `/api/` through Nginx on port 8080.

## Code map

- `frontend/src/pages/Rcoa/`: RCOA workspace
- `frontend/src/services/rcoaService.ts`: RCOA API client
- `backend/app/routes/rcoa.py`: HTTP endpoints
- `backend/app/services/rcoa/`: queries, mutations, and reporting
- `backend/app/schemas/rcoa/`: metadata and validation
- `backend/app/core/`, `backend/app/db/`: shared authentication, logging, and database support

Detailed RCOA documentation: [backend/app/services/rcoa/README.md](backend/app/services/rcoa/README.md).
