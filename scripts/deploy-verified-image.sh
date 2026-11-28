#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.tools/bin:$PATH"
: "${EXPECTED_ACCOUNT_ID:?}" "${AWS_REGION:?}" "${ECR_REPOSITORY:?}" "${COSIGN_IDENTITY:?}"
out="${EVIDENCE_DIR:-evidence/image}"
pub="${PUBLISH_DIR:-evidence}"
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT_ID" ]]
image="$(cat "$pub/deployed-image.txt")"
[[ "$image" == "$ECR_REPOSITORY@sha256:"* ]]
[[ "${image##*@}" =~ ^sha256:[0-9a-f]{64}$ ]]
cosign verify --certificate-identity "$COSIGN_IDENTITY" --certificate-oidc-issuer https://token.actions.githubusercontent.com "$image" > "$pub/cosign-verify.json"
cosign verify-attestation --certificate-identity "$COSIGN_IDENTITY" --certificate-oidc-issuer https://token.actions.githubusercontent.com --type cyclonedx "$image" > "$out/attestation-deploy-verify.json"
aws eks update-kubeconfig --name "${EKS_CLUSTER:-team4-eks}" --region "$AWS_REGION" --alias team4-eks
mkdir -p generated
if [[ "${IMAGE_PROFILE:-busybox}" == nginx ]]; then
  : "${NGINX_BASELINE:?}"
  [[ "$(cat "$out/variant.txt")" == B ]]
  python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["status"] == "PASS"' "$out/verdict.json"
  python3 scripts/nginx-policy.py evaluate "$out" --baseline "$NGINX_BASELINE"
  sed "s|image: team4-nginx-demo:verified|image: $image|g" k8s/nginx-demo.yaml > generated/nginx-demo-eks.yaml
  kubectl --context team4-eks get namespace demo >/dev/null
  kubectl --context team4-eks apply -f generated/nginx-demo-eks.yaml
  kubectl --context team4-eks -n demo rollout status deployment/nginx-demo --timeout=300s
  python3 scripts/verify-deployed-images.py --context team4-eks --namespace demo --image "$image" --deployments nginx-demo --evidence "$pub/deployment-runtime.json"
  kubectl --context team4-eks -n demo exec deployment/nginx-demo -c test -- wget -S -T 5 -qO- http://127.0.0.1:8080 > "$pub/deployment-http.txt" 2> "$pub/deployment-http-headers.txt"
  grep -F 'nginx-demo' "$pub/deployment-http.txt"
  grep -F "$(cat "$out/build-id.txt")" "$pub/deployment-http.txt"
  kubectl --context team4-eks -n demo get pods,deployments,services -o wide > "$pub/deployment-status.txt"
  exit 0
fi
sed "s|image: team4-test:v1|image: $image|g" k8s/workloads.yaml > generated/workloads-eks.yaml
# Namespace, ESO, admission policies and GitOps are operator bootstraps; deployment role cannot weaken them.
kubectl --context team4-eks get namespace demo >/dev/null
kubectl --context team4-eks apply -f generated/workloads-eks.yaml
for app in server client unauthorized; do
  kubectl --context team4-eks -n demo rollout status "deployment/$app" --timeout=300s
done
python3 scripts/verify-deployed-images.py --context team4-eks --namespace demo --image "$image"
kubectl --context team4-eks -n demo exec deployment/client -- wget -T 5 -qO- http://server:8080 | tee evidence/deployment-http.txt
grep -Fx 'team4 server ok' evidence/deployment-http.txt
kubectl --context team4-eks -n demo get pods,deployments -o wide > evidence/deployment-status.txt
