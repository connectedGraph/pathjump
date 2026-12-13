#!/usr/bin/env python3
"""把 02_source 打包成单文件 01_tool/pathjump.py。

源码是唯一真源：前端改动后重跑本脚本，standalone 与源码同步。
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "01_tool" / "pathjump.py"
WEB = ROOT / "web"
SERVER = ROOT / "lib" / "pathjump" / "server.py"


def asset_literal() -> str:
    parts = ["ASSETS = {"]
    for name in ("index.html", "style.css", "app.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        if '"""' in text:
            raise SystemExit(f"{name} 含三引号，无法内嵌")
        parts.append(
            f'    "/{name}": r"""' + text.rstrip("\n") + '""".encode("utf-8"),'
        )
    parts.append("}")
    return "\n".join(parts)


def main() -> None:
    source = SERVER.read_text(encoding="utf-8")
    source = source.replace(
        'WEB = os.path.join(BASE, "web")',
        'WEB = None  # standalone：资源已内嵌',
    )
    source = source.replace("ASSETS = load_assets()", asset_literal())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(source, encoding="utf-8")
    OUT.chmod(0o755)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
