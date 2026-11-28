#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.tools/bin:$PATH"
: "${EXPECTED_ACCOUNT_ID:?set expected account}" "${ECR_REPOSITORY:?set repository URL}" "${AWS_REGION:?set region}" "${COSIGN_IDENTITY:?set exact trusted workflow identity}"
tag="${1:?supply immutable unique tag}"
out="${EVIDENCE_DIR:-evidence/image}"
pub="${PUBLISH_DIR:-evidence}"
mkdir -p "$pub"
[[ "$tag" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]]
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT_ID" ]]
[[ "$ECR_REPOSITORY" == "$EXPECTED_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/"* ]]
test -s "$out/sbom-link.json"
if [[ "${IMAGE_PROFILE:-busybox}" == nginx ]]; then
  : "${NGINX_BASELINE:?}"
  [[ "$(cat "$out/variant.txt")" == B ]]
  python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["status"] == "PASS"' "$out/verdict.json"
  python3 scripts/nginx-policy.py evaluate "$out" --baseline "$NGINX_BASELINE"
fi
config_digest="$(cat "$out/image-config-digest.txt")"
store_id="$(cat "$out/image-store-id.txt")"
[[ "$config_digest" =~ ^sha256:[0-9a-f]{64}$ ]]
sha256sum --check "$out/image-tar.sha256"
test "$(python3 scripts/archive-config-digest.py "$out/image.tar")" = "$config_digest"
test "$(docker image inspect "$store_id" --format '{{.Id}}')" = "$store_id"
python3 scripts/verify_sbom_binding.py "$out/sbom.cdx.json" "$out/sbom-link.json" "$config_digest"
# Re-evaluate the exact saved image, not a mutable remote tag.
trivy image --input "$out/image.tar" --scanners vuln --ignore-unfixed=false --ignorefile /dev/null --severity HIGH,CRITICAL --exit-code 1
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "${ECR_REPOSITORY%%/*}"
docker tag "$store_id" "$ECR_REPOSITORY:$tag"
docker push "$ECR_REPOSITORY:$tag"
digest="$(aws ecr describe-images --region "$AWS_REGION" --repository-name "${ECR_REPOSITORY#*/}" --image-ids "imageTag=$tag" --query 'imageDetails[0].imageDigest' --output text)"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
image="$ECR_REPOSITORY@$digest"
aws ecr batch-get-image --region "$AWS_REGION" --repository-name "${ECR_REPOSITORY#*/}" --image-ids "imageDigest=$digest" > "$out/registry-manifest.json"
python3 - "$config_digest" "$out/registry-manifest.json" <<'PY'
import json, sys
from pathlib import Path
response=json.loads(Path(sys.argv[2]).read_text())
manifest=json.loads(response['images'][0]['imageManifest'])
if manifest['config']['digest'] != sys.argv[1]:
    raise SystemExit('Registry manifest differs from scanned image')
PY
trivy image --scanners vuln --ignore-unfixed=false --ignorefile /dev/null --severity HIGH,CRITICAL --exit-code 1 "$image"
cosign sign --yes "$image"
python3 scripts/verify_sbom_binding.py "$out/sbom.cdx.json" "$out/sbom-link.json" "$config_digest"
cosign attest --yes --predicate "$out/sbom.cdx.json" --type cyclonedx "$image"
cosign verify --certificate-identity "$COSIGN_IDENTITY" --certificate-oidc-issuer https://token.actions.githubusercontent.com "$image" > "$pub/cosign-verify.json"
cosign verify-attestation --certificate-identity "$COSIGN_IDENTITY" --certificate-oidc-issuer https://token.actions.githubusercontent.com --type cyclonedx "$image" > "$out/attestation-verify.json"
printf '%s\n' "$image" > "$pub/deployed-image.txt"
python3 - "$image" "$out/sbom-link.json" "$pub/registry-binding.json" <<'PY'
import json, sys
from pathlib import Path
doc=json.loads(Path(sys.argv[2]).read_text())
doc['registry_manifest_digest']=sys.argv[1].split('@')[1]
doc['image_reference']=sys.argv[1]
Path(sys.argv[3]).write_text(json.dumps(doc, indent=2)+'\n')
PY
