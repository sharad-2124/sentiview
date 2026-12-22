#!/usr/bin/env python3
"""Build the store-ready extension zip pointing at your deployed API.

    python scripts/package_extension.py --api-url https://sentiview-api.azurewebsites.net --version 1.0.1

Output: dist/sentiview-extension-<version>.zip (upload this to the Chrome Web Store).
The source in extension/ is not modified (it keeps pointing at localhost for dev).
"""
import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "extension"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", required=True, help="e.g. https://my-app.azurewebsites.net")
    ap.add_argument("--version", help="override manifest version, e.g. 1.0.1")
    a = ap.parse_args()

    if a.api_url.startswith("[") or "](" in a.api_url or ")" in a.api_url:
        sys.exit("Invalid API URL: provide a plain HTTPS URL without Markdown formatting.")

    u = urlparse(a.api_url)
    if (
        u.scheme != "https"
        or not u.netloc
        or u.path not in ("", "/")
        or u.query
        or u.fragment
        or u.username
        or u.password
    ):
        sys.exit("--api-url must be a plain HTTPS base URL.")
    base = "https://" + u.netloc

    manifest = json.loads((SRC / "manifest.json").read_text())
    manifest["host_permissions"] = [f"{base}/*"]
    if a.version:
        manifest["version"] = a.version

    config = (SRC / "config.js").read_text()
    config, n = re.subn(r'const API_BASE = ".*?";', f'const API_BASE = "{base}";', config)
    if n != 1:
        sys.exit("could not rewrite API_BASE in extension/config.js")

    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    target = out / f"sentiview-extension-{manifest['version']}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(SRC.rglob("*")):
            if f.is_dir() or f.name.startswith("."):
                continue
            rel = f.relative_to(SRC).as_posix()
            if rel == "manifest.json":
                z.writestr(rel, json.dumps(manifest, indent=2))
            elif rel == "config.js":
                z.writestr(rel, config)
            else:
                z.write(f, rel)

    assert "localhost" not in config and "localhost" not in json.dumps(manifest)
    print(f"Built {target}  (api: {base}, version {manifest['version']})")


if __name__ == "__main__":
    main()
