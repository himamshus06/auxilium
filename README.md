# AUXILIUM

Accessibility-aware pedestrian routing demo for Mangalore.

## Prerequisites

- Python 3.11+
- Node.js & npm

## 1. Install dependencies

**Linux / macOS:**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
```

**Windows (PowerShell):**
```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci
```

## 2. Configure environment

- Copy `backend/.env.example` to `backend/.env` and fill in your Firebase Admin credentials (or leave default for local fallback).
- Copy `frontend/.env.example` to `frontend/.env.local` and fill in your public `VITE_FIREBASE_*` values (leave `VITE_ROUTING_API_URL` empty for local dev).

## 3. Run

Start the backend and frontend in two separate terminals:

**Terminal 1 — Backend (`http://127.0.0.1:8000`):**
```bash
# Linux / macOS
.venv/bin/python -m backend.server

# Windows (PowerShell)
.\.venv\Scripts\python.exe -m backend.server
```

**Terminal 2 — Frontend:**
```bash
npm --prefix frontend run dev
```

Open the local URL printed by Vite in your browser.
