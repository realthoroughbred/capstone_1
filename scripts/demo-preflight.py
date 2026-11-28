"""Read-only current AWS/GitHub observations; never archive credentials or kubeconfig."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from github_ci_loader import github_api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--state-directory", type=Path, required=True)
    parser.add_argument("--wsl", default="Ubuntu")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = {"observed_at": datetime.now(timezone.utc).isoformat(), "read_only": True, "region": "ap-northeast-2", "checks": {}}
    def command(name, cmd):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            if proc.returncode:
                error = proc.stderr.lower()
                reason = ("SessionExpired" if "expired" in error else "ResourceNotFound" if "resourcenotfoundexception" in error else "AccessDenied" if "accessdenied" in error else "CommandOrConnectionFailed")
                result["checks"][name] = {"status": "FAIL", "reason": reason, "exit_code": proc.returncode}
                return None
            try:
                value = json.loads(proc.stdout)
            except ValueError:
                value = proc.stdout.strip()
            result["checks"][name] = {"status": "PASS", "value": value}
            return value
        except (OSError, subprocess.TimeoutExpired):
            result["checks"][name] = {"status": "FAIL", "reason": "UnavailableOrTimeout"}
            return None
    prefix = ["wsl", "-d", args.wsl, "--"]
    aws = prefix + ["aws", "--profile", "team4", "--region", "ap-northeast-2", "--no-cli-pager", "--output", "json"]
    identity = command("aws_identity", aws + ["sts", "get-caller-identity"])
    command("aws_configured_region", prefix + ["aws", "configure", "get", "region", "--profile", "team4"])
    command("kubectl_context", prefix + ["kubectl", "config", "current-context"])
    command("docker_server", prefix + ["docker", "version", "--format", "{{json .Server}}"])
    command("git_status", ["git", "status", "--short", "--branch"])
    command("git_head", ["git", "rev-parse", "HEAD"])
    if identity and identity.get("Account") == "852093844554":
        cluster = command("eks_cluster", aws + ["eks", "describe-cluster", "--name", "team4-eks", "--query", "cluster.{name:name,status:status,version:version,arn:arn,endpoint:endpoint,access:resourcesVpcConfig}"])
        command("eks_clusters", aws + ["eks", "list-clusters"])
        command("project_vpcs", aws + ["ec2", "describe-vpcs", "--filters", "Name=tag:Project,Values=team4", "--query", "Vpcs[].{id:VpcId,cidr:CidrBlock}"])
        command("ecr_repositories", aws + ["ecr", "describe-repositories", "--query", "repositories[].{name:repositoryName,uri:repositoryUri}"])
        if cluster and cluster.get("status") == "ACTIVE":
            nodes = command("eks_nodes", prefix + ["kubectl", "--context", "team4-eks", "--request-timeout=20s", "get", "nodes", "-o", 'jsonpath={range .items[*]}{.metadata.name}{" "}{.status.conditions[?(@.type=="Ready")].status}{"\\n"}{end}'])
            ready = isinstance(nodes, str) and bool(nodes.strip()) and all(line.split()[-1] == "True" for line in nodes.splitlines())
            result["checks"]["eks_nodes_ready"] = {"status": "PASS" if ready else "FAIL"}
    else:
        result["checks"]["eks_cluster"] = {"status": "NOT_RUN", "reason": "AWS identity not verified; cluster existence UNKNOWN"}
    state = args.state_directory / "terraform.tfstate"
    if state.is_file():
        doc = json.loads(state.read_text(encoding="utf-8-sig"))
        addresses = [r.get("type", "") + "." + r.get("name", "") for r in doc.get("resources", []) if r.get("mode") == "managed"]
        result["checks"]["terraform_state"] = {"path": str(state), "serial": doc.get("serial"), "managed_resources": addresses, "warning": "Local state alone cannot prove remote resources are absent"}
    else:
        result["checks"]["terraform_state"] = {"status": "NOT_FOUND", "path": str(state)}
    for name, path in (("github_runners", "/actions/runners"), ("github_environment", "/environments/aws-demo"),
                       ("github_environment_branches", "/environments/aws-demo/deployment-branch-policies"),
                       ("github_variables", "/environments/aws-demo/variables"), ("github_branch_protection", "/branches/main/protection"),
                       ("github_rules", "/rules/branches/main"), ("github_oidc", "/actions/oidc/customization/sub")):
        try:
            value = github_api("realthoroughbred/capstone_1", path)
            if name == "github_variables":
                value = {v["name"]: v["value"] for v in value["variables"] if v["name"] in {"AWS_ACCOUNT_ID", "AWS_DEPLOY_ROLE_ARN", "ECR_REPOSITORY"}}
            result["checks"][name] = {"status": "PASS", "value": value}
        except RuntimeError as error:
            result["checks"][name] = {"status": "FAIL", "reason": str(error)}
    destination = args.output / ("preflight-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json")
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(destination)


if __name__ == "__main__":
    main()
