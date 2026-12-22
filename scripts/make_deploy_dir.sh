#!/usr/bin/env bash
# Build dist/deploy/ containing ONLY what the Function App needs (allowlist),
# so secrets (config.env), the extension, tests and caches can never be uploaded.
#   scripts/make_deploy_dir.sh && (cd dist/deploy && func azure functionapp publish <app> --python)
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=dist/deploy
rm -rf "$OUT" && mkdir -p "$OUT"
cp function_app.py host.json requirements.txt "$OUT"/
for d in backend core services config; do
  mkdir -p "$OUT/$d"
  cp "$d"/*.py "$OUT/$d"/
done

# safety net: refuse to continue if anything sensitive slipped in
if find "$OUT" \( -name 'config.env' -o -name 'local.settings.json' -o -name '*.env' -o -name '*.pyc' -o -name '__pycache__' \) | grep -q .; then
  echo "ERROR: sensitive or junk files found in $OUT" >&2; exit 1
fi

echo "Deploy folder ready: $OUT"
(cd "$OUT" && find . -type f | sort)
