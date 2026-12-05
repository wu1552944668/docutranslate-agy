"""Install DocuTranslate-AGY into ~/.gemini/config/plugins/docutranslate-agy."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SRC = REPO_ROOT / "plugin"
UI_DIST_HTML = REPO_ROOT / "ui" / "dist" / "index.html"
TARGET_DIR = Path.home() / ".gemini" / "config" / "plugins" / "docutranslate-agy"


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def main() -> None:
    if not UI_DIST_HTML.exists():
        raise FileNotFoundError(
            f"UI bundle not found at {UI_DIST_HTML}. Build UI first: cd ui && npm install && npm run build"
        )

    TARGET_DIR.mkdir(parents=True, exist_ok=True)

    # Copy plugin manifest, assets, skills
    shutil.copy2(PLUGIN_SRC / "plugin.json", TARGET_DIR / "plugin.json")
    for sub in ("assets", "skills"):
        src_sub = PLUGIN_SRC / sub
        dst_sub = TARGET_DIR / sub
        if dst_sub.exists():
            shutil.rmtree(dst_sub)
        shutil.copytree(src_sub, dst_sub)

    # Copy bundled single-file MCP App UI HTML
    ui_dst_dir = TARGET_DIR / "ui"
    ui_dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(UI_DIST_HTML, ui_dst_dir / "index.html")

    # Build isolated Python venv inside the plugin directory so MCP server starts reliably
    venv_dir = TARGET_DIR / ".venv"
    uv_bin = shutil.which("uv")
    if uv_bin:
        run([uv_bin, "venv", str(venv_dir)])
        venv_python = (
            venv_dir / "Scripts" / "python.exe"
            if os.name == "nt"
            else venv_dir / "bin" / "python"
        )
        run([uv_bin, "pip", "install", "--python", str(venv_python), str(REPO_ROOT)])
    else:
        run([sys.executable, "-m", "venv", str(venv_dir)])
        venv_python = (
            venv_dir / "Scripts" / "python.exe"
            if os.name == "nt"
            else venv_dir / "bin" / "python"
        )
        run([str(venv_python), "-m", "pip", "install", str(REPO_ROOT)])

    rel_python = (
        "${PLUGIN_ROOT}/.venv/Scripts/python.exe"
        if os.name == "nt"
        else "${PLUGIN_ROOT}/.venv/bin/python"
    )

    mcp_config = {
        "mcpServers": {
            "docutranslate-agy": {
                "command": rel_python,
                "args": ["-m", "docutranslate_agy.server"],
                "env": {
                    "DOCUTRANSLATE_AGY_DATA_DIR": "${PLUGIN_DATA}",
                    "DOCUTRANSLATE_AGY_PLUGIN_ROOT": "${PLUGIN_ROOT}",
                    "DOCUTRANSLATE_AGY_APP_HTML": "${PLUGIN_ROOT}/ui/index.html",
                    "PYTHONUTF8": "1",
                },
            }
        }
    }
    (TARGET_DIR / "mcp_config.json").write_text(
        json.dumps(mcp_config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"\nInstalled DocuTranslate-AGY plugin to: {TARGET_DIR}")
    print("Antigravity discovers plugins under ~/.gemini/config/plugins/ automatically.")


if __name__ == "__main__":
    main()
