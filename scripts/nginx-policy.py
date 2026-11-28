"""Fail-closed Nginx release and vulnerability policy, with durable Korean evidence."""
import argparse
import csv
import hashlib
import html
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SOURCE = "https://nginx.org/en/download.html"


def releases(source):
    result = {}
    for channel, heading in (("stable", "Stable version"), ("mainline", "Mainline version")):
        match = re.search(r"<h4>" + heading + r"</h4>(.*?)(?:<h4>|$)", source, re.S)
        versions = set(re.findall(r'/download/nginx-(\d+\.\d+\.\d+)\.tar\.gz["\']', match[1] if match else ""))
        if len(versions) != 1:
            raise ValueError("Official release page structure/version is ambiguous: " + channel)
        result[channel] = versions.pop()
    return result


def fetch(directory):
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "baseline.json").exists():
        raise ValueError("Refusing to overwrite a previous baseline; use a new run directory")
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "team4-nginx-demo/1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.url != SOURCE:
            raise ValueError("Unexpected baseline redirect")
        raw = response.read()
    versions = releases(raw.decode("utf-8"))
    (directory / "nginx-download.html").write_bytes(raw)
    doc = {"source": SOURCE, "checked_at": datetime.now(timezone.utc).isoformat(),
           "source_sha256": hashlib.sha256(raw).hexdigest(), "versions": versions,
           "policy": "Current official stable/mainline exact latest patch; all image HIGH/CRITICAL = 0"}
    (directory / "baseline.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(doc))


def load_baseline(path, now=None):
    doc = json.loads(path.read_text(encoding="utf-8"))
    raw = (path.parent / "nginx-download.html").read_bytes()
    if doc["source"] != SOURCE or hashlib.sha256(raw).hexdigest() != doc["source_sha256"]:
        raise ValueError("Baseline source/hash mismatch")
    if releases(raw.decode("utf-8")) != doc["versions"]:
        raise ValueError("Baseline versions differ from the saved official page")
    age = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(doc["checked_at"])).total_seconds()
    if not 0 <= age <= 86400:
        raise ValueError("Baseline is stale or in the future (24-hour maximum)")
    return doc


def evaluate(directory, baseline_path, pipeline_exit=0, stage="complete"):
    result = {"status": "ERROR", "observed_at": datetime.now(timezone.utc).isoformat(),
              "evidence_kind": "LOCAL_IMAGE_SCAN", "installed_version": None, "baseline": None,
              "high": None, "critical": None, "nginx_high_critical": None, "nginx_high": None, "nginx_critical": None,
              "reasons": [], "errors": [], "pipeline_exit": pipeline_exit, "stage": stage}
    if pipeline_exit:
        result["errors"].append("검사 실행 오류: " + stage)
    try:
        result["baseline"] = load_baseline(baseline_path)
    except Exception as error:
        result["errors"].append("공식 패치 기준 확인 실패: " + str(error))
    try:
        version_text = (directory / "nginx-version.txt").read_text(encoding="utf-8")
        match = re.fullmatch(r"nginx version: nginx/(\d+\.\d+\.\d+)\s*", version_text.strip())
        if not match:
            raise ValueError("nginx -v did not identify exactly one release")
        version = result["installed_version"] = match[1]
        if result["baseline"]:
            latest = result["baseline"]["versions"]
            if version not in latest.values():
                result["reasons"].append("NGINX_PATCH_BELOW_BASELINE: 공식 stable/mainline 최신 패치 기준 미달")
    except Exception as error:
        result["errors"].append("Nginx 설치 버전 식별 실패: " + str(error))
    try:
        from verify_sbom_binding import verify_binding
        digest = (directory / "image-config-digest.txt").read_text().strip()
        verify_binding(directory / "sbom.cdx.json", directory / "sbom-link.json", digest)
        result["image_config_digest"] = digest
        components = json.loads((directory / "sbom.cdx.json").read_text())["components"]
        # Syft also catalogs individual files. Files have hashes, not package versions.
        packages = [c for c in components if c.get("type") != "file"]
        if not packages or any(not c.get("name") or not c.get("version") for c in packages):
            raise ValueError("SBOM component name/version missing")
        nginx = [c for c in packages if c["name"] == "nginx"]
        if not nginx or not all(re.match(r"^" + re.escape(result["installed_version"] or "UNKNOWN") + r"(?:$|[-+])", c["version"]) for c in nginx):
            raise ValueError("SBOM nginx package and running nginx -v disagree")
        result["sbom_component_count"] = len(components)
        result["sbom_package_count"] = len(packages)
        with (directory / "packages.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["패키지", "설치 버전", "PURL"])
            writer.writerows((c["name"], c["version"], c.get("purl", "")) for c in packages)
    except Exception as error:
        result["errors"].append("SBOM 식별/결합 검증 실패: " + str(error))
    try:
        report = json.loads((directory / "trivy.json").read_text())
        os_info = report.get("Metadata", {}).get("OS", {})
        packages = [p for r in report.get("Results", []) for p in r.get("Packages", [])]
        if not os_info.get("Family") or not packages:
            raise ValueError("No supported OS/package inventory")
        if os_info.get("EOSL"):
            result["reasons"].append("BASE_OS_EOL: 기반 OS 지원 종료")
        if not any(p.get("Name") == "nginx" for p in packages):
            raise ValueError("Trivy did not inventory nginx")
        vulns = [v for r in report["Results"] for v in (r.get("Vulnerabilities") or [])]
        result["high"] = sum(v.get("Severity") == "HIGH" for v in vulns)
        result["critical"] = sum(v.get("Severity") == "CRITICAL" for v in vulns)
        result["nginx_high_critical"] = sum(v.get("Severity") in {"HIGH", "CRITICAL"} and v.get("PkgName", "").startswith("nginx") for v in vulns)
        result["nginx_high"] = sum(v.get("Severity") == "HIGH" and v.get("PkgName", "").startswith("nginx") for v in vulns)
        result["nginx_critical"] = sum(v.get("Severity") == "CRITICAL" and v.get("PkgName", "").startswith("nginx") for v in vulns)
        gate_exit = int((directory / "trivy-gate-exit.txt").read_text())
        if gate_exit not in (0, 1) or bool(gate_exit) != bool(result["high"] + result["critical"]):
            raise ValueError("Trivy severity gate failed or disagrees with full report")
        if result["high"] + result["critical"]:
            result["reasons"].append("KNOWN_VULNERABILITIES: 이미지 전체 HIGH/CRITICAL 취약점 발견")
    except Exception as error:
        result["errors"].append("취약점 검사 오류: " + str(error))
    if result["errors"]:
        result["status"] = "ERROR"
    elif result["reasons"]:
        result["status"] = "BLOCK"
    else:
        result["status"] = "PASS"
        result["reasons"] = ["허용: 공식 최신 패치 충족, 이미지 전체 HIGH/CRITICAL 0, SBOM 검증 완료"]
    write_result(directory, result)
    return result


HEADERS = ["구분", "판정", "Nginx 설치 버전", "공식 지원 계열의 최신 패치 버전", "기준 출처·확인일", "HIGH/CRITICAL 취약점 수", "허용/차단 사유"]


def row(label, result):
    baseline = result.get("baseline") or {}
    versions = baseline.get("versions", {})
    counts = "미확인" if result["high"] is None else f'이미지 전체 H {result["high"]} / C {result["critical"]}; Nginx H {result.get("nginx_high", "미기록")} / C {result.get("nginx_critical", "미기록")}'
    status = {"PASS": "허용 (PASS)", "BLOCK": "차단 (BLOCK)", "ERROR": "오류로 차단 (ERROR)"}[result["status"]]
    return [label, status, result["installed_version"] or "식별 실패",
            "; ".join(f"{k} {v}" for k, v in versions.items()) or "확인 실패",
            f'{baseline.get("source", SOURCE)} / {baseline.get("checked_at", "미확인")}', counts,
            "; ".join(result["reasons"] + result["errors"])]


def table(rows):
    def cells(values, tag):
        css = "pass" if tag == "td" and "PASS" in values[1] else "block" if tag == "td" else "heading"
        return f'<tr class="{css}">' + "".join(f"<{tag}>{html.escape(str(v))}</{tag}>" for v in values) + "</tr>"
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>Nginx A/B 판정</title>'
            '<style>body{font:18px system-ui;margin:24px;color:#16243a;min-width:1400px}table{border-collapse:collapse;width:100%;table-layout:fixed}'
            'th,td{border:1px solid #aab6c8;padding:12px;text-align:left;word-break:keep-all;overflow-wrap:break-word}th{background:#e8eef6}'
            'td:nth-child(2),td:nth-child(3){white-space:nowrap}td:nth-child(5){overflow-wrap:anywhere}'
            '.pass td:nth-child(2){background:#d9f6e7;color:#075232;font-weight:bold}.block td:nth-child(2){background:#ffe1df;color:#831818;font-weight:bold}'
            'h1{font-size:32px}p{line-height:1.6}</style><h1>Nginx 이미지 배포 판정</h1>'
            '<p>패치 기준과 알려진 취약점은 별도 검사입니다. ERROR·BLOCK은 서명/게시/배포 금지입니다.<br>'
            'PASS는 로컬 이미지 검사 결과입니다. EKS 배포 성공은 별도 runtime·HTTP 증적으로 확인합니다.</p><table>'
            '<colgroup><col style="width:4%"><col style="width:10%"><col style="width:10%"><col style="width:15%"><col style="width:20%"><col style="width:16%"><col style="width:25%"></colgroup>'
            + cells(HEADERS, "th") + "".join(cells(r, "td") for r in rows) + "</table></html>")


def write_result(directory, result):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "verdict.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    values = row(directory.name, result)
    (directory / "verdict.html").write_text(table([values]), encoding="utf-8")
    (directory / "verdict.md").write_text("| " + " | ".join(HEADERS) + " |\n|" + "---|" * len(HEADERS) + "\n| " + " | ".join(str(v).replace("|", "/").replace("\n", " ") for v in values) + " |\n", encoding="utf-8")


def compare(directory):
    results = {name: json.loads((directory / name / "verdict.json").read_text(encoding="utf-8")) for name in ("A", "B")}
    links = '<p><a href="execution-status.json">서명·EKS 실행 상태</a> · <a href="baseline/nginx-download.html">확인한 공식 기준 원문</a></p>'
    for variant in ("A", "B"):
        links += f'<p>{variant}: ' + ' · '.join(f'<a href="{variant}/{file}">{label}</a>' for file, label in
                 (("sbom.cdx.json", "전체 SBOM"), ("packages.csv", "패키지·설치 버전"), ("trivy-gate.txt", "취약점 원본 표"),
                  ("trivy.json", "취약점 원본 JSON"), ("pipeline.log", "실행 원본 로그"), ("http-response.txt", "검사한 HTTP 응답"))) + '</p>'
    (directory / "comparison.html").write_text(table([row(k, v) for k, v in results.items()]).replace("</html>", links + "</html>"), encoding="utf-8")
    a, b = results["A"], results["B"]
    valid = (a["status"] == "BLOCK" and any(r.startswith("NGINX_PATCH_BELOW_BASELINE") for r in a["reasons"])
             and b["status"] == "PASS" and a["baseline"] == b["baseline"])
    (directory / "comparison.json").write_text(json.dumps({"scope": "LOCAL_IMAGE_SCAN_ONLY", "expected_outcome_verified": valid, "A": a["status"], "B": b["status"]}, indent=2) + "\n")
    return valid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch", "evaluate", "compare"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--pipeline-exit", type=int, default=0)
    parser.add_argument("--stage", default="complete")
    args = parser.parse_args()
    if args.command == "fetch":
        fetch(args.directory)
    elif args.command == "compare":
        return 0 if compare(args.directory) else 1
    else:
        result = evaluate(args.directory, args.baseline or args.directory.parent / "baseline/baseline.json", args.pipeline_exit, args.stage)
        print(result["status"], "; ".join(result["reasons"] + result["errors"]))
        return 0 if result["status"] == "PASS" else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
