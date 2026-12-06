"""Checkpoint 3: review acceptance pack (Markdown + PDF + GPX)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rv_host.acceptance_report import run_acceptance_report

ROOT = Path(__file__).resolve().parents[2]
CP_DIR = ROOT / "artifacts" / "checkpoints"
ACCEPT_DIR = ROOT / "artifacts" / "acceptance"


def _gpx_looks_valid(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    return "<gpx" in text and "<trkpt" in text and "lat=" in text


def _pdf_looks_valid(path: Path) -> bool:
    data = path.read_bytes()
    return data.startswith(b"%PDF") and b"%%EOF" in data[-1024:]


def _md_covers_scenarios(path: Path) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    return all(f"| {sid} " in text or f"|{sid}|" in text for sid in (f"S{i}" for i in range(1, 9)))


def run_checkpoint3(*, regenerate: bool = True) -> dict[str, Any]:
    """
    Generate (optional) acceptance pack then validate exports for user review gate.
    """
    pack = run_acceptance_report() if regenerate else None
    if pack is None:
        latest = ACCEPT_DIR / "LATEST.txt"
        if not latest.exists():
            pack = run_acceptance_report()
        else:
            out_dir = Path(latest.read_text(encoding="utf-8").strip())
            manifest_path = out_dir / "manifest.json"
            pack = json.loads(manifest_path.read_text(encoding="utf-8"))
            pack = {
                "passed": pack.get("passed"),
                "out_dir": str(out_dir),
                "markdown": pack["exports"]["markdown"],
                "pdf": pack["exports"]["pdf"],
                "gpx": pack["exports"]["gpx"],
                "geojson": pack["exports"]["geojson"],
                "scenarios": pack.get("scenarios") or [],
            }

    checks = []
    md = Path(pack["markdown"])
    pdf = Path(pack["pdf"])
    gpx = Path(pack["gpx"])
    geo = Path(pack["geojson"])

    checks.append({"name": "markdown_exists", "ok": md.is_file()})
    checks.append({"name": "markdown_covers_S1_S8", "ok": md.is_file() and _md_covers_scenarios(md)})
    checks.append({"name": "pdf_valid", "ok": pdf.is_file() and _pdf_looks_valid(pdf)})
    checks.append({"name": "gpx_valid", "ok": gpx.is_file() and _gpx_looks_valid(gpx)})
    checks.append({"name": "geojson_exists", "ok": geo.is_file() and geo.stat().st_size > 20})
    scenario_pass = all(s.get("passed") for s in (pack.get("scenarios") or []))
    checks.append({"name": "scenarios_all_pass", "ok": scenario_pass})

    passed = all(c["ok"] for c in checks)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    CP_DIR.mkdir(parents=True, exist_ok=True)
    report_path = CP_DIR / f"CP3_{ts}.md"
    report_path.write_text(
        "\n".join(
            [
                "# Checkpoint 3 — 验收包 PDF/GPX",
                "",
                f"- **结果**: {'通过' if passed else '失败'}",
                f"- **时间**: {ts} UTC",
                f"- **验收目录**: `{pack.get('out_dir')}`",
                "",
                "## 检查项",
                "",
                *[f"- `{c['name']}`: {'OK' if c['ok'] else 'FAIL'}" for c in checks],
                "",
                "## 导出物",
                "",
                f"- Markdown: `{pack.get('markdown')}`",
                f"- PDF: `{pack.get('pdf')}`",
                f"- GPX: `{pack.get('gpx')}`",
                f"- GeoJSON: `{pack.get('geojson')}`",
                "",
                "## 用户抽检建议（~5 分钟）",
                "",
                "1. 打开 Markdown，确认 S1–S8 结论表齐全。",
                "2. 打开 PDF，确认含路线摘要与风险要点。",
                "3. 用地图/导航工具导入 GPX，确认轨迹与航点可读。",
                "",
            ]
        ),
        encoding="utf-8",
    )

    return {
        "passed": passed,
        "checkpoint": 3,
        "checks": checks,
        "pack": {
            "out_dir": pack.get("out_dir"),
            "markdown": pack.get("markdown"),
            "pdf": pack.get("pdf"),
            "gpx": pack.get("gpx"),
            "geojson": pack.get("geojson"),
        },
        "scenarios_passed": scenario_pass,
        "report_path": str(report_path),
    }
