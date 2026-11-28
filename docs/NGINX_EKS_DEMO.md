# Nginx A B 검사와 EKS 시연

2026-11-28 실행 결과: **A 차단과 B 통과는 실제 Docker 빌드·검사로 확인했다. ECR 서명·게시와 EKS 배포는 미실행이다.** AWS `team4` 로그인은 만료됐고 저장소에 등록된 runner는 0대다. 인증 실패를 클러스터 없음으로 판정하지 않는다.

## 오늘 확인한 결과

| 항목 | 실제 결과 | 증적 |
| --- | --- | --- |
| A Nginx 1.30.0 | 차단: 최신 패치 미달 + 이미지 전체 HIGH 64 / CRITICAL 1 | [A 판정](../evidence/nginx-demo-20261128T020816Z-3798/A/verdict.json) |
| B Nginx 1.30.8 | 통과: 이미지 전체 HIGH 0 / CRITICAL 0 | [B 판정](../evidence/nginx-demo-20261128T020816Z-3798/B/verdict.json) |
| 공통 공식 기준 | stable 1.30.8, mainline 1.31.10, 11:08:19 KST 확인 | [원문과 확인 시각](../evidence/nginx-demo-20261128T020816Z-3798/baseline/baseline.json) |
| 공통 취약점 DB | 2026-11-28 01:04:49 UTC 갱신, Trivy 0.74.0 | [DB 버전](../evidence/nginx-demo-20261128T020816Z-3798/trivy-db-version.txt) |
| 전체 SBOM | A 패키지 73개, B 패키지 72개. 파일 구성요소도 별도 보존 | [A SBOM](../evidence/nginx-demo-20261128T020816Z-3798/A/sbom.cdx.json), [B SBOM](../evidence/nginx-demo-20261128T020816Z-3798/B/sbom.cdx.json) |
| Python 테스트 | 171개 통과 | [테스트 로그](../evidence/today-preflight/unit-tests-final.txt) |
| Terraform | validate 통과, 모의 테스트 12개 통과 | [validate](../evidence/today-preflight/terraform-validate.json), [모의 테스트](../evidence/today-preflight/terraform-tests.txt) |
| AWS 인증 | 실패: SessionExpired | [현재 상태](../evidence/today-preflight/preflight-20261128T020114Z.json) |
| EKS 존재·ACTIVE·노드 Ready | 인증 미복구로 미확인 | 같은 현재 상태 파일 |
| ECR 서명·게시 / EKS 실행 검증 | 미실행 | [단계별 상태](../evidence/nginx-demo-20261128T020816Z-3798/execution-status.json) |

[발표용 한글 판정표](../evidence/nginx-demo-20261128T020816Z-3798/comparison.html)에서 원본 Trivy 로그와 SBOM, 패키지별 설치 버전 CSV를 클릭할 수 있다. Nginx 패키지 자체에 매칭된 HIGH/CRITICAL은 A/B 모두 0이다. A의 패치 정책 차단과 이미지의 다른 패키지 취약점 차단은 독립 사유다.

이 문서의 `evidence/` 링크는 실행한 PC의 로컬 증적이며 Git 커밋에 포함하지 않는다. 다른 PC에서는 제공한 증적 ZIP 또는 해당 GitHub Actions artifact를 내려받는다.

최초 B 후보에서도 libxml2 HIGH 6건이 발견됐다. [그 실패 결과](../evidence/nginx-demo-20261128T014006Z-2104/B/verdict.json)를 보존하고, B의 libxml2를 `2.13.9-r5`로 갱신한 뒤 같은 기준으로 재검사했다. 새 검사마다 별도 디렉터리를 사용한다. 버전 식별 실패, 스캐너 오류, SBOM 불일치, 기준 원문 변조·24시간 초과는 통과하지 못한다.

현재 [http://127.0.0.1:18080](http://127.0.0.1:18080)은 **검사한 B의 로컬 Docker 미리보기**다. EKS 주소가 아니다. 빌드 식별자는 `93807c3154dd-20261128T020926Z`이며 [로컬 화면](../evidence/nginx-demo-20261128T020816Z-3798/local-preview.png)을 저장했다. 로컬 config digest를 ECR manifest digest로 표시하지 않는다.

## EKS 배포를 이어가는 위치

1. Windows 터미널에서 `wsl -d Ubuntu -- aws login --profile team4`로 재인증한다. 키·토큰·kubeconfig를 증적이나 채팅에 넣지 않는다. 아래 읽기 전용 조회로 계정 `852093844554`, 리전 `ap-northeast-2`를 확인한다.

   ```sh
   aws sts get-caller-identity --profile team4 --region ap-northeast-2
   aws eks describe-cluster --profile team4 --region ap-northeast-2 --name team4-eks \
     --query 'cluster.{name:name,status:status,version:version}'
   ```

   `ResourceNotFoundException`을 인증 성공 후 실제로 받았을 때만 클러스터 부재로 분류한다. ACTIVE이면 기존 클러스터를 재사용한다. 현재 확인한 state는 `D:/Downloads/team4-startup-guide/team4-startup/infra/terraform.tfstate`, serial 157, 관리 자원 0개다. 이 작업 폴더에는 기존 state가 없으며, 빈 state만 보고 중복 생성하지 않는다. 현재 실제 AWS plan은 인증 문제로 미실행이다. 클러스터가 없으면 기존 state·원격 자원·현재 운영자/runner의 `/32` IP를 대조하고 생성 자원·비용·정리 범위를 담은 plan을 만든 뒤 사용자 확인을 받아 apply한다. [기존 인프라 절차](../AWS_DEPLOYMENT_GUIDE.md)와 [비용·정리 절차](../COST_AND_CLEANUP.md)의 과거 실행 결과는 오늘의 증거가 아니다. 이번 시연 자원은 교수님 시연까지 유지하고 자동 삭제하지 않는다.

2. [PR 목록](https://github.com/realthoroughbred/capstone_1/pulls)에서 `codex/nginx-eks-ab-demo` PR의 `validate`, `image`, `nginx-demo` CI를 검토하고 main에 병합한다. 현재 로컬 검증은 main 반영이나 AWS 배포 성공을 뜻하지 않는다.

3. [Settings → Actions → Runners](https://github.com/realthoroughbred/capstone_1/settings/actions/runners)에서 전용 Linux x64 runner를 연결한다. 필수 라벨은 `self-hosted, linux, x64, team4-deploy`다. 개인 AWS 로그인 cache·kubeconfig·Windows 드라이브를 공유하지 않는 기존 [전용 runner 절차](GITHUB_SETUP.md)를 따른다. runner가 EKS의 허용된 API 경로에 도달해야 한다. API를 전체 공개하거나 인증서를 다른 identity로 바꾸지 않는다.

4. [Settings → Environments → aws-demo](https://github.com/realthoroughbred/capstone_1/settings/environments)에서 `AWS_ACCOUNT_ID`, `AWS_DEPLOY_ROLE_ARN`, `ECR_REPOSITORY`가 실제 자원과 일치하는지 확인한다. 현재 main 전용 환경 규칙은 있지만 required reviewer는 설정되어 있지 않다. 추후 승인자가 구성되면 Actions의 **Review deployments → aws-demo**에서 해당 승인자가 승인한다. 기존 규칙을 우회하지 않는다.

5. [Actions → Approved EKS deployment](https://github.com/realthoroughbred/capstone_1/actions/workflows/deploy.yml) → **Run workflow → main**을 실행한다. A/B 검사 성공 후 기존 BusyBox와 Nginx B를 각각 기존 [서명 스크립트](../scripts/publish-signed-image.sh)로 게시한다. Nginx는 저장된 이미지 archive·config digest·SBOM을 검사하고, ECR manifest의 config digest가 일치할 때 서명한다. [배포 스크립트](../scripts/deploy-verified-image.sh)는 main workflow 서명과 attestation을 다시 검증한 뒤 digest로 `nginx-demo`를 배포한다. BusyBox `server/client/unauthorized`, 네트워크 시험과 자동복구 코드는 유지한다.

6. 성공 run의 **Artifacts → deployment-evidence**를 다운로드한다. 새 `nginx-demo-실행번호-시도번호/publication/`의 `registry-binding.json`, `cosign-verify.json`, `deployment-runtime.json`, `deployment-http.txt`와 `execution-status.json`을 확인한다. 새 run에서 재검사한 이미지를 배포하므로, 발표에는 그 run의 A/B 판정표를 사용한다. `deployed-image.txt`만 존재하는 것으로 EKS 성공을 주장하지 않는다.

## 교수님 앞에서 3분 시연

아래 3~6단계는 **EKS 배포가 성공한 뒤에만 실행한다.** 현재 즉시 시연 가능한 범위는 1~2단계와 별도 로컬 HTTP 미리보기다. 터미널은 저장소 루트의 WSL Bash를 사용하고, 배포 run 증적의 실제 경로를 `RUN`에 지정해 둔다.

| 시간 | 클릭할 화면 또는 명령 | 보여줄 증거 |
| --- | --- | --- |
| 0:00–0:30 | 해당 run의 `comparison.html`에서 A 행과 A 취약점 원본 표 클릭 | 이전 Nginx 패치 미달과 취약점 차단이 별개임을 설명 |
| 0:30–1:00 | B 행 → B SBOM·패키지 버전·원본 검사 결과 클릭 | 최신 Nginx + libxml2 수정 후 전체 HIGH/CRITICAL 0 |
| 1:00–1:25 | [AWS EKS 서울 콘솔](https://ap-northeast-2.console.aws.amazon.com/eks/home?region=ap-northeast-2#/clusters/team4-eks) → `team4-eks`, 아래 상태 명령 | 현재 ACTIVE와 실제 노드 Ready |
| 1:25–2:10 | 아래 기존 검증 스크립트 실행, `publication/registry-binding.json`과 결과 JSON 열기 | ECR manifest digest = Deployment 참조 = 실제 Pod imageID |
| 2:10–2:40 | 아래 port-forward 실행, 브라우저 [http://127.0.0.1:8080](http://127.0.0.1:8080) 열기 | EKS의 `nginx-demo`, B, 실제 빌드 식별자 |
| 2:40–3:00 | 별도 터미널에서 `curl -i http://127.0.0.1:8080` | HTTP 200과 동일 빌드 식별자 |

```sh
export AWS_PROFILE=team4 AWS_REGION=ap-northeast-2
aws eks describe-cluster --name team4-eks --query 'cluster.{name:name,status:status,version:version}'
aws eks update-kubeconfig --name team4-eks --alias team4-eks
kubectl --context team4-eks get nodes -o wide
kubectl --context team4-eks wait --for=condition=Ready nodes --all --timeout=60s

# RUN은 다운로드한 실제 배포 run의 nginx-demo-실행번호-시도번호 디렉터리다.
IMAGE="$(cat "$RUN/publication/deployed-image.txt")"
python3 scripts/verify-deployed-images.py --context team4-eks --namespace demo \
  --deployments nginx-demo --image "$IMAGE" --evidence "$RUN/publication/live-runtime.json"
kubectl --context team4-eks -n demo get pods -l app=nginx-demo \
  -o 'custom-columns=NAME:.metadata.name,IMAGE:.spec.containers[0].image,RUNTIME:.status.containerStatuses[0].imageID,READY:.status.containerStatuses[0].ready'
kubectl --context team4-eks -n demo port-forward --address 127.0.0.1 service/nginx-demo 8080:8080
```

Service는 ClusterIP이며 공개 LoadBalancer를 만들지 않는다. port-forward 터미널은 브라우저 시연 중 계속 열어 둔다. port-forward 종료는 클러스터 삭제가 아니다. 키·토큰·kubeconfig·Terraform state·tfvars는 발표 자료와 artifact에서 제외한다.
