# Settled

Movie rating prediction. Flask serves the API and, in production, the built React app. In development, Vite serves the page and proxies `/api` to Flask.

## Run locally

Terminal 1, from the repository root (virtualenv activated, dependencies installed):

```bash
python3 app.py
```

Terminal 2:

```bash
cd frontend && npm install && npm run dev
```

Open the URL Vite prints. The dev server proxies `/api` to Flask at `http://127.0.0.1:5000`.

`python3 app.py` listens on port 5000. To use another port, set `PORT` for Flask and `API_PROXY_TARGET` when starting Vite.

## Production

The Dockerfile is a two-stage build. Node builds `frontend/dist`, then the Python image copies that build in and Flask serves it. Set `DATABASE_URL` and `PORT` in the host environment.
