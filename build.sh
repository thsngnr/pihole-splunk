#!/usr/bin/env bash
# Build dist/TA-pihole6-<ver>.tar.gz and dist/pihole6_app-<ver>.tar.gz
# Needs ucc-gen on PATH (pip install splunk-add-on-ucc-framework).
set -euo pipefail
VER="${1:-1.1.0}"
cd "$(dirname "$0")"
export COPYFILE_DISABLE=1   # macOS: no AppleDouble (._*) files, Splunkbase rejects them
rm -rf build && mkdir -p dist
(cd TA-pihole6 && ucc-gen build --source package --ta-version "$VER" -o ../build --python-binary-name python3)
rm -f build/TA-pihole6/VERSION   # build artefact, AppInspect flags it as unnecessary
python3 pihole6_app/tools/build_dashboards.py
find build pihole6_app -name '._*' -delete
xattr -rc build pihole6_app 2>/dev/null || true
tar --no-xattrs -C build -czf "dist/TA-pihole6-$VER.tar.gz" TA-pihole6
tar --no-xattrs --exclude tools -czf "dist/pihole6_app-$VER.tar.gz" pihole6_app
ls -l dist
