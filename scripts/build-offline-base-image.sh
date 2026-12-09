#!/usr/bin/env bash
# Build a Docker base image WITHOUT pulling anything from a registry.
#
# When you need this: a network that blocks Docker Hub. University and
# corporate networks often do, and so does a locked-down CI sandbox. The normal
# path is `docker compose build`, which pulls python:3.12-slim-bookworm and runs
# pip; use that whenever it works.
#
# What this does instead: assembles a minimal root filesystem from the Python
# already installed on this machine — the interpreter, the standard library, the
# handful of packages the test suite needs, a small set of shell utilities, and
# every shared library resolved with ldd — then imports it with `docker import`.
# No registry, no pip, no network.
#
# The result is tagged serverless-online-exam-dev:latest, which is the image
# name docker-compose.yml expects, so afterwards this works normally:
#
#   docker compose run --rm tests
#   docker compose run --rm validate
#   docker compose run --rm package
#
# Caveat worth stating in a report: this image is assembled from the host, so it
# does NOT verify the Dockerfile's apt and pip layers. It verifies the compose
# wiring and that the suite passes in a container. For the Dockerfile itself you
# need a network.
set -euo pipefail

IMAGE="${IMAGE:-serverless-online-exam-dev:latest}"
STAGE="${STAGE_DIR:-/tmp/exam-rootfs}"
TAR="${STAGE}.tar"

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found." >&2; exit 1; }
docker info >/dev/null 2>&1 || {
  echo "ERROR: the Docker daemon is not reachable." >&2
  echo "       Start Docker Desktop, or on Linux: sudo dockerd &" >&2
  exit 1; }

echo "Assembling a minimal root filesystem in ${STAGE} ..."
rm -rf "${STAGE}" "${TAR}"
mkdir -p "${STAGE}"

python3 - "${STAGE}" <<'PY'
import importlib.util, os, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(sys.argv[1])
libs = set()

def ldd(binary):
    try:
        out = subprocess.run(["ldd", str(binary)], capture_output=True,
                             text=True, timeout=20).stdout
    except Exception:
        return []
    return [p for line in out.splitlines() for p in line.split()
            if p.startswith("/") and os.path.exists(p)]

def put(src, rel=None):
    src = pathlib.Path(src)
    if not src.exists():
        return
    dst = ROOT / (rel or str(src).lstrip("/"))
    if dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst, follow_symlinks=True)

def put_with_libs(binary):
    put(binary)
    for dep in ldd(binary):
        if dep not in libs:
            libs.add(dep)
            put(dep)
            for extra in ldd(dep):
                if extra not in libs:
                    libs.add(extra)
                    put(extra)

BINS = ["bash","sh","env","ls","cat","cp","mv","rm","rmdir","mkdir","chmod","chown",
        "find","zip","unzip","wc","sed","grep","head","tail","sort","uniq","awk",
        "date","tr","cut","xargs","sleep","tee","touch","dirname","basename","which",
        "id","pwd","true","false","printf","echo","uname","df","du","ln","mktemp","curl"]
for name in BINS:
    for d in ("/bin", "/usr/bin", "/sbin", "/usr/sbin"):
        p = pathlib.Path(d) / name
        if p.exists():
            put_with_libs(p)
            # On Ubuntu /bin is a symlink to /usr/bin, so a file found at /bin
            # lands only at /bin in the image. Place it under /usr/bin as well,
            # or a "#!/usr/bin/env ..." shebang fails with the famously opaque
            # "cannot execute: required file not found".
            put(p, "usr/bin/%s" % name)
            put(p, "bin/%s" % name)
            break

interpreter = pathlib.Path(sys.executable).resolve()
put_with_libs(interpreter)
put(interpreter, "usr/local/bin/python3")
put(interpreter, "usr/local/bin/python")

stdlib = pathlib.Path(sys.prefix) / "lib" / ("python3.%d" % sys.version_info.minor)
SKIP = {"site-packages","dist-packages","test","tests","idlelib","tkinter",
        "turtledemo","lib2to3","__pycache__","ensurepip","pydoc_data"}
for src in stdlib.rglob("*"):
    if not src.is_file():
        continue
    rel = src.relative_to(stdlib)
    if any(part in SKIP for part in rel.parts):
        continue
    put(src)
    if src.suffix == ".so":
        for dep in ldd(src):
            if dep not in libs:
                libs.add(dep); put(dep)

# Import everything the suite needs, then copy the resulting module closure.
for mod in ["pytest", "_pytest.compat", "jwt", "yaml", "requests", "pydantic",
            "dotenv", "cryptography", "cryptography.hazmat.primitives.hashes",
            "unittest", "sqlite3", "decimal", "zipfile", "csv", "ast", "hmac"]:
    try:
        importlib.import_module(mod)
    except Exception:
        pass

for module in list(sys.modules.values()):
    spec = getattr(module, "__spec__", None)
    origin = getattr(spec, "origin", None)
    if not origin or origin in ("built-in", "frozen") or not os.path.exists(origin):
        continue
    targets = [pathlib.Path(origin)]
    locations = getattr(spec, "submodule_search_locations", None)
    if locations:
        for p in locations:
            pp = pathlib.Path(p)
            if pp.is_dir():
                targets = [t for t in pp.rglob("*") if t.is_file()]
                break
    for t in targets:
        if "__pycache__" in t.parts:
            continue
        put(t)
        if t.suffix == ".so":
            for dep in ldd(t):
                if dep not in libs:
                    libs.add(dep); put(dep)

for script in ("pytest", "py.test"):
    for d in ("/usr/local/bin", "/usr/bin"):
        p = pathlib.Path(d) / script
        if p.exists():
            put(p); break

for f in ("/etc/passwd","/etc/group","/etc/hosts","/etc/resolv.conf",
          "/etc/nsswitch.conf","/etc/ssl/certs/ca-certificates.crt","/etc/localtime"):
    put(f)
for d in ("tmp","proc","sys","dev","app","var/run"):
    (ROOT / d).mkdir(parents=True, exist_ok=True)
os.chmod(ROOT / "tmp", 0o1777)

total = sum(f.stat().st_size for f in ROOT.rglob("*") if f.is_file())
print("  python %s, %d shared libraries, %.0f MB"
      % (".".join(map(str, sys.version_info[:3])), len(libs), total / 1e6))
PY

echo "Packing ..."
tar -cf "${TAR}" -C "${STAGE}" .

echo "Importing as ${IMAGE} ..."
docker import \
  -c 'ENV PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin' \
  -c 'ENV PYTHONDONTWRITEBYTECODE=1' \
  -c 'ENV PYTHONUNBUFFERED=1' \
  -c 'ENV PYTHONPATH=/app/src' \
  -c 'WORKDIR /app' \
  "${TAR}" "${IMAGE}" >/dev/null

rm -rf "${STAGE}" "${TAR}"
docker images "${IMAGE}"

echo
echo "Checking the image can actually run the project ..."
docker run --rm -v "$(pwd)":/app -w /app -e PYTHONPATH=/app/src -e LOG_LEVEL=CRITICAL \
  "${IMAGE}" python3 -m pytest tests/unit -q

cat <<EOF

Done. The compose services now work without a registry:
  docker compose run --rm tests
  docker compose run --rm validate
  docker compose run --rm package
EOF
