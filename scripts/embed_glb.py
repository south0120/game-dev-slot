#!/usr/bin/env python3
"""
Embeds gzipped base64 of assets/slot_cabinet.glb into the standalone HTML
so it works 100% offline (artifact file://) and on GitHub Pages, then syncs
to index.html and validates JS syntax via `node --check`.
"""
import base64
import gzip
import os
import re
import shutil
import subprocess
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLB_PATH = os.path.join(REPO_DIR, "assets", "slot_cabinet.glb")
INDEX_HTML = os.path.join(REPO_DIR, "index.html")
ARTIFACT_HTML = "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/e44c6677-b291-4ee3-ad2a-e7dbc1f7b163/game-dev-slot.html"


def main():
    with open(GLB_PATH, "rb") as f:
        raw = f.read()
    gz = gzip.compress(raw, compresslevel=9)
    b64 = base64.b64encode(gz).decode("ascii")

    target_src = ARTIFACT_HTML if os.path.exists(ARTIFACT_HTML) else INDEX_HTML
    with open(target_src, "r", encoding="utf-8") as f:
        html = f.read()

    pattern = re.compile(r'const EMBEDDED_GLB_GZ_B64 = "[^"]*";')
    if not pattern.search(html):
        raise RuntimeError("Could not find EMBEDDED_GLB_GZ_B64 declaration in HTML")

    updated = pattern.sub(f'const EMBEDDED_GLB_GZ_B64 = "{b64}";', html, count=1)

    if os.path.exists(os.path.dirname(ARTIFACT_HTML)):
        with open(ARTIFACT_HTML, "w", encoding="utf-8") as f:
            f.write(updated)
    with open(INDEX_HTML, "w", encoding="utf-8") as f:
        f.write(updated)

    # Validate inline JS syntax
    scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", updated)
    if not scripts:
        raise RuntimeError("No inline <script> found")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(scripts[-1])
        js_path = tf.name
    try:
        res = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"JS syntax error:\n{res.stderr}")
    finally:
        os.unlink(js_path)

    print(
        f"OK! Embedded {os.path.basename(GLB_PATH)} "
        f"(raw={len(raw)/1024:.1f} KB -> gz={len(gz)/1024:.1f} KB -> b64={len(b64)/1024:.1f} KB). "
        f"Total HTML={len(updated.encode('utf-8'))/1024:.1f} KB. JS syntax OK!"
    )


if __name__ == "__main__":
    main()
