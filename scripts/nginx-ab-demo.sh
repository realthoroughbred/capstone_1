#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.tools/bin:$PATH"
run="${DEMO_RUN_DIR:-evidence/nginx-demo-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
[[ ! -e "$run" ]] || { echo 'Refusing to overwrite an earlier A/B run' >&2; exit 1; }
mkdir -p "$run" .tools
exec > >(tee "$run/run.log") 2>&1
printf '%s\n' "$run" > .tools/current-nginx-demo.txt
echo "Evidence directory: $run"
finish_run() {
  rc=$?
  trap - EXIT
  for variant in A B; do
    if [[ ! -f "$run/$variant/verdict.json" ]]; then
      python3 scripts/nginx-policy.py evaluate "$run/$variant" --pipeline-exit 1 --stage setup || true
    fi
  done
  python3 scripts/nginx-policy.py compare "$run" || rc=1
  exit "$rc"
}
trap finish_run EXIT
git rev-parse HEAD > "$run/source-commit.txt"
git status --short > "$run/source-status.txt"
sha256sum containers/nginx-demo/* scripts/image-security.sh scripts/nginx-policy.py > "$run/source.sha256"
python3 scripts/nginx-policy.py fetch "$run/baseline"
# Fetch once into a run-specific cache; both variants use exactly the same database.
export TRIVY_CACHE_DIR="$(cd "$run" && pwd)/.trivy-cache"
trivy image --download-db-only --no-progress > "$run/trivy-db-download.log" 2>&1
trivy --version > "$run/trivy-db-version.txt"
export TRIVY_SKIP_DB_UPDATE=true
stable="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["versions"]["stable"])' "$run/baseline/baseline.json")"
build="${DEMO_BUILD_ID:-$(git rev-parse --short=12 HEAD)-$(date -u +%Y%m%dT%H%M%SZ)}"
export NGINX_BASELINE="$run/baseline/baseline.json" IMAGE_PROFILE=nginx BUILD_ID="$build"
# Both variants always run. A policy rejection is expected; an operational error is not.
for variant in A B; do
  base="nginx:1.30.0-alpine"
  [[ "$variant" == A ]] || base="nginx:$stable-alpine"
  rc=0
  EVIDENCE_DIR="$run/$variant" BASE_IMAGE="$base" DEMO_VARIANT="$variant" bash scripts/image-security.sh || rc=$?
  printf '%s\n' "$rc" > "$run/$variant/process-exit.txt"
done
python3 scripts/nginx-policy.py compare "$run"
echo "PASS: A was blocked for patch policy; B passed the identical baseline and vulnerability gate."
echo "Publish/deploy are separate main-only workflow stages. Evidence: $run/comparison.html"
