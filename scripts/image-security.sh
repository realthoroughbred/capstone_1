#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.tools/bin:$PATH"
out="${EVIDENCE_DIR:-evidence/image}"
profile="${IMAGE_PROFILE:-busybox}"
if [[ "$profile" == nginx ]]; then
  # This is the same build/archive/SBOM/Trivy path, with a separate application policy.
  : "${BASE_IMAGE:?}" "${BUILD_ID:?}" "${DEMO_VARIANT:?}" "${NGINX_BASELINE:?}"
  [[ "$BUILD_ID" =~ ^[a-zA-Z0-9_.-]+$ ]] && [[ "$DEMO_VARIANT" =~ ^[AB]$ ]]
  [[ ! -e "$out" ]] || { echo 'Use a fresh evidence directory' >&2; exit 1; }
  mkdir -p "$out"
  exec > >(tee "$out/pipeline.log") 2>&1
  cid=''
  stage=build
  finish_nginx() {
    rc=$?
    trap - EXIT
    if [[ -n "$cid" ]]; then
      docker logs "$cid" > "$out/container.log" 2>&1 || true
      docker rm -f "$cid" >/dev/null 2>&1 || true
    fi
    python3 scripts/nginx-policy.py evaluate "$out" --baseline "$NGINX_BASELINE" --pipeline-exit "$rc" --stage "$stage"
    verdict_rc=$?
    [[ "$rc" == 0 ]] || exit "$rc"
    exit "$verdict_rc"
  }
  trap finish_nginx EXIT
  docker pull --platform linux/amd64 "$BASE_IMAGE"
  base_digest="$(docker image inspect "$BASE_IMAGE" --format '{{index .RepoDigests 0}}')"
  [[ "$base_digest" =~ @sha256:[0-9a-f]{64}$ ]]
  printf '%s\n' "$base_digest" > "$out/base-image.txt"
  printf '%s\n' "$BUILD_ID" > "$out/build-id.txt"
  printf '%s\n' "$DEMO_VARIANT" > "$out/variant.txt"
  tag="team4-nginx-demo:${DEMO_VARIANT,,}-$BUILD_ID"
  docker build --platform linux/amd64 --provenance=false --sbom=false \
    --build-arg "BASE_IMAGE=$base_digest" --build-arg "BUILD_ID=$BUILD_ID" \
    --build-arg "DEMO_VARIANT=$DEMO_VARIANT" -t "$tag" containers/nginx-demo
  docker image inspect "$tag" > "$out/image-inspect.json"
  store_id="$(docker image inspect "$tag" --format '{{.Id}}')"
  printf '%s\n' "$store_id" > "$out/image-store-id.txt"
  stage=version
  docker run --rm --read-only --network none --cap-drop ALL --security-opt no-new-privileges "$store_id" -v > "$out/nginx-version.txt" 2>&1
  stage=http
  cid="$(docker run -d --read-only --tmpfs /tmp:rw,noexec,nosuid,size=16m --cap-drop ALL --security-opt no-new-privileges "$store_id")"
  for attempt in $(seq 1 20); do
    if docker exec "$cid" wget -T 2 -qO- http://127.0.0.1:8080 > "$out/http-response.txt"; then break; fi
    sleep 1
  done
  grep -F 'nginx-demo' "$out/http-response.txt"
  grep -F "$BUILD_ID" "$out/http-response.txt"
  stage=archive
  docker save "$store_id" -o "$out/image.tar"
  python3 scripts/archive-config-digest.py "$out/image.tar" > "$out/image-config-digest.txt"
  sha256sum "$out/image.tar" > "$out/image-tar.sha256"
  stage=sbom
  syft "docker-archive:$out/image.tar" -o "cyclonedx-json=$out/sbom.cdx.json"
  python3 scripts/validate-sbom.py "$out/sbom.cdx.json" "$out/image-config-digest.txt" "$out/sbom-link.json"
  stage=trivy
  trivy image --input "$out/image.tar" --scanners vuln --ignore-unfixed=false --ignorefile /dev/null --no-progress --list-all-pkgs --format json --output "$out/trivy.json"
  trivy --version > "$out/trivy-version.txt"
  # Keep the full inventory and report even for a deliberately blocked A image.
  gate_rc=0
  trivy image --input "$out/image.tar" --scanners vuln --ignore-unfixed=false --ignorefile /dev/null --no-progress --severity HIGH,CRITICAL --exit-code 1 --format table > "$out/trivy-gate.txt" 2>&1 || gate_rc=$?
  printf '%s\n' "$gate_rc" > "$out/trivy-gate-exit.txt"
  stage=complete
  exit 0
fi
[[ "$profile" == busybox ]] || { echo 'Unknown IMAGE_PROFILE' >&2; exit 1; }
mkdir -p "$out"
# Alpine still uses BusyBox httpd/wget, while its APK database makes scans auditable.
# The original bare BusyBox image has no Trivy package inventory (see baseline evidence).
base="${BASE_IMAGE:-alpine:3.23.6}"
docker pull --platform linux/amd64 "$base"
base_digest="$(docker image inspect "$base" --format '{{index .RepoDigests 0}}')"
[[ "$base_digest" =~ @sha256:[0-9a-f]{64}$ ]]
printf '%s\n' "$base_digest" > "$out/base-image.txt"
docker build --platform linux/amd64 --provenance=false --sbom=false --build-arg "BASE_IMAGE=$base_digest" -t team4-test:v1 containers/test
docker image inspect team4-test:v1 > "$out/image-inspect.json"
docker image inspect team4-test:v1 --format '{{.Id}}' > "$out/image-store-id.txt"
cid="$(docker run -d --read-only --cap-drop ALL --security-opt no-new-privileges team4-test:v1)"
cleanup() { docker logs "$cid" > "$out/container.log" 2>&1; docker rm -f "$cid" >/dev/null; }
trap cleanup EXIT
for attempt in $(seq 1 20); do
  if docker exec "$cid" wget -T 2 -qO- http://127.0.0.1:8080 > "$out/http-response.txt"; then break; fi
  sleep 1
done
grep -Fx 'team4 server ok' "$out/http-response.txt"
docker save "$(cat "$out/image-store-id.txt")" -o "$out/image.tar"
python3 scripts/archive-config-digest.py "$out/image.tar" > "$out/image-config-digest.txt"
sha256sum "$out/image.tar" > "$out/image-tar.sha256"
# Always retain a complete report before enforcing severity. Operational errors fail closed.
trivy image --input "$out/image.tar" --scanners vuln --list-all-pkgs --quiet --format json --output "$out/trivy.json"
python3 scripts/check-image-report.py "$out/trivy.json"
syft "docker-archive:$out/image.tar" -o "cyclonedx-json=$out/sbom.cdx.json"
python3 scripts/validate-sbom.py "$out/sbom.cdx.json" "$out/image-config-digest.txt" "$out/sbom-link.json"
trivy image --input "$out/image.tar" --scanners vuln --severity HIGH,CRITICAL --exit-code 1 --format table > "$out/trivy-gate.txt"
printf 'PASS: build, HTTP, vulnerability gate and SBOM. Registry signature is a separate stage.\n'
