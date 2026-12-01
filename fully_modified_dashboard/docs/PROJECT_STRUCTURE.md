# Project structure

This repository combines three things: a browser application, two portal servers, and the original model research workspaces. The root is intentionally the runtime document root: both portal servers use explicit allowlists and relative asset paths such as `dashboard.html`, `dashboard.js`, and `data/`. Moving those files casually will break routing or role checks.

```text
fully_modified_dashboard/
├── index.html, login.html, dashboard.html, farmer.html, user.html  # portal pages
├── *.js, *.css                                                    # UI, models, packaged snapshots
├── portal_server.py                                               # local role-gated server
├── production_app.py, wsgi.py, deployment_init.py                 # hosted Flask/WSGI app
├── START_PORTALS.bat, run_staging.py                              # Windows/local launchers
├── tests/                                                          # portal and UI regression checks
├── data/, dashboard_data/                                         # dashboard inputs and exports
├── gis_handoff/                                                    # supplied GIS/AHP source data
├── groundwater_v3/, MAIN-EL-CLAUDE/                               # groundwater research
├── lake_v2/, lake_v3/, lake_hybrid/, lake_upgrade/                 # lake research
├── LAKE MODEL AND CSV/                                             # original lake pipeline
├── doddabele_stp_model/                                            # treatment plant model
├── reuse_optimization/                                             # reuse model and supporting data
├── docs/                                                           # repository and contributor notes
├── render.yaml, requirements-deploy.txt                             # current hosted deployment
└── README.md                                                       # quick start
```

## Runtime and research files

- The root HTML, CSS, JavaScript, and generated `*_snapshot.js` files are served directly by the portals. The local and production servers maintain separate role allowlists; keep them aligned when adding a page or data asset.
- `portal_state/` is created at runtime for local SQLite accounts and is ignored by Git.
- `dashboard_data/`, `data/`, and the model directories contain packaged inputs, generated results, and original research scripts. Some files are large source datasets; review licensing, provenance, and repository size before pushing them to GitHub.
- `build_dashboard.py`, `build_gis.py`, `build_user_portal.py`, and `export_dashboard_data.py` regenerate packaged snapshots from the research inputs. They currently live at the root because the scripts and their consumers use the repository root as their data root.
- `tests/` contains the portal and UI checks. JavaScript checks resolve fixtures from the repository root; focused research tests remain in their model workspaces.
- Snapshot builders and data exporters remain at the root for now because their output paths are shared directly by both local and hosted portals. They can be moved as a separate, coordinated refactor that updates imports, route allowlists, and build/deploy commands together.

## Hosting

`render.yaml` deploys `production_app.py` through `wsgi.py` with a PostgreSQL database. `portal_server.py` is for local use only and binds to loopback. Vercel configuration is not present yet; treat a Vercel migration as a separate engineering task, especially for the authenticated pages, database lifecycle, and role-protected downloads.

