#!/usr/bin/env bash
# Zip the watcher extension for upload to the Chrome Web Store (developer dashboard -> Upload new package).
#
#     extension/package.sh            writes dist/practiceos-watcher-<version>.zip at the repo root
#     extension/package.sh OUT.zip    writes OUT.zip
#
# Only the files the extension runs are packed (no README, store copy or this script). Before zipping it checks
# what the store would reject: valid manifest JSON, a description of at most 132 characters, every file the
# manifest and pages name, and PNG icons of the right sizes. Needs python3 only (no zip tool).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:-}"

exec python3 -I - "$here" "$out" <<'PY'
import json, os, re, struct, sys, zipfile

src, out = sys.argv[1], sys.argv[2]
fail = []
with open(os.path.join(src, "manifest.json")) as f:
    m = json.load(f)
version = m["version"]
out = out or os.path.join(os.path.dirname(src), "dist", f"practiceos-watcher-{version}.zip")

files = {"manifest.json", "pagehook.js", "managed_schema.json"}  # pagehook.js is injected by background.js
files.add(m["background"]["service_worker"])
for cs in m.get("content_scripts", []):
    files.update(cs.get("js", []) + cs.get("css", []))
files.add(m["action"]["default_popup"])
files.add(m["options_ui"]["page"])
files.update(m["icons"].values())
files.update(m["action"].get("default_icon", {}).values())
for page in [m["action"]["default_popup"], m["options_ui"]["page"]]:
    with open(os.path.join(src, page)) as f:
        for ref in re.findall(r'(?:src|href)="([^"#:]+)"', f.read()):
            files.add(ref)

if len(m.get("description", "")) > 132:
    fail.append(f"manifest description is {len(m['description'])} characters; the store allows 132")
if m.get("manifest_version") != 3:
    fail.append("the store takes Manifest V3 only")
if not re.fullmatch(r"\d+(\.\d+){0,3}", version):
    fail.append(f"version {version!r} must be 1 to 4 dot-separated numbers")
for rel in sorted(files):
    if not os.path.isfile(os.path.join(src, rel)):
        fail.append(f"missing: {rel}")
for size, rel in m["icons"].items():
    p = os.path.join(src, rel)
    if os.path.isfile(p):
        with open(p, "rb") as f:
            head = f.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", head[16:24]) != (int(size), int(size)):
            fail.append(f"{rel} must be a {size}x{size} PNG")
if fail:
    sys.exit("not packaged:\n  " + "\n  ".join(fail))

os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
tmp = out + ".part"
with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
    for rel in sorted(files):
        info = zipfile.ZipInfo(rel, date_time=(2020, 1, 1, 0, 0, 0))  # same input, same zip
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        with open(os.path.join(src, rel), "rb") as f:
            z.writestr(info, f.read())
os.replace(tmp, out)
print(f"{out}  (version {version}, {len(files)} files)")
print("\n".join("  " + r for r in sorted(files)))
print("Next: bump \"version\" in manifest.json for every new upload; see extension/STORE.md for the listing.")
PY
