# Vrishabhavathi Water Intelligence

An offline-capable research dashboard for groundwater, lake water quality, wastewater treatment, watershed screening, and water reuse in Bengaluru’s Vrishabhavathi Valley.

## Run locally on Windows

**Requirements:** Windows 10/11 and Python 3.10 or newer. No Python packages are needed for the local portal.

1. Open this folder in File Explorer: `fully_modified_dashboard` (the folder containing `portal_server.py`).
2. Double-click `START_PORTALS.bat`. Keep the terminal window open while using the site.
3. Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in Chrome, Edge, or Brave. This is the public home page.
4. Choose **User portal** for public maps. Choose **Farmer portal** or **Developer portal** to sign in.

To start from PowerShell instead:

```powershell
Set-Location "C:\path\to\fully_modified_dashboard"
python --version
python -u portal_server.py
```

The server prints the local URL when it is ready. Press `Ctrl+C` in that terminal to stop it. If port 8000 is occupied, use `python -u portal_server.py --port 8100` and open `http://127.0.0.1:8100/`.

### Accounts

The local demo uses `portal_state/accounts.sqlite3`, which is excluded from Git. If no developer account exists, the first server launch prompts you to create one (username 3–40 characters; password 10–128 characters). Farmers can register from the login page. To add another developer, run `python portal_server.py create-developer`.

Accounts and sessions belong to this local demo server. They are not shared with a hosted deployment.

## Project structure

See [docs/PROJECT_STRUCTURE.md](docs/PROJECT_STRUCTURE.md) for the repository map, which files are served by the portals, where model research artifacts live, and the current hosting setup.

## Deployment status

The repository currently includes a **Render Blueprint** (`render.yaml`) and a production Flask/WSGI app (`production_app.py`, `wsgi.py`) backed by PostgreSQL. It is not yet configured as a Vercel project. The role-gated portals require server-side sessions and database-backed accounts; do not publish this folder as a static Vercel site or replace `portal_server.py` with a static file server. Review [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) before hosting. Vercel support needs a deliberate serverless/database adaptation before deployment.

Do not commit `portal_state/`, passwords, invitation codes, `.env` files, or logs. Keep hosted secrets in the hosting provider’s environment settings.

## Checks

Run the offline regression checks from the repository root. Node.js 18+ is needed for the JavaScript checks; the production portal checks need `requirements-deploy.txt` installed.

```powershell
node tests/test_landing.js
node tests/test_dashboard.js
python -m unittest discover -s tests -p "test_*.py"
```

The full list of focused checks is in `tests/`; Python research pipeline tests remain alongside their respective model workspaces.

## Research limitations

The dashboard presents archived observations and research model outputs. It is not a live monitoring service, operational water-safety advisory, or verified water-delivery recommendation. Read the in-app provenance and limitations for each model.

