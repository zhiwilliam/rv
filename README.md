# RV Travel Planner

Python monorepo for the three-layer RV travel planning agents.

See:

- `docs/ENGINEERING_PROGRESS.md` — implementation progress
- `RV_Travel_Planner_Dev_Spec.md` — architecture & contracts

## Quick start

```bash
python -m venv .venv
# Windows
.\.venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
```

Optional browser automation:

```bash
pip install -e ".[web]"
playwright install chromium
```
