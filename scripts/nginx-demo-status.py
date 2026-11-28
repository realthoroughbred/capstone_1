"""Keep local scan, registry signing, and actual EKS runtime outcomes separate."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for name in ("scan", "publish", "deploy"):
        parser.add_argument("--" + name, default="not_run", choices=["success", "failure", "skipped", "cancelled", "not_run"])
    args = parser.parse_args()
    labels = {"success": "SUCCESS", "failure": "FAILURE", "skipped": "NOT_RUN", "cancelled": "CANCELLED", "not_run": "NOT_RUN"}
    report = {"observed_at": datetime.now(timezone.utc).isoformat(),
              "scan": labels[args.scan], "publish_and_sign": labels[args.publish],
              "eks_deployment": labels[args.deploy], "runtime_digest_and_http": "NOT_RUN"}
    if args.deploy == "success":
        try:
            pub = args.directory / "publication"
            image = (pub / "deployed-image.txt").read_text().strip()
            runtime = json.loads((pub / "deployment-runtime.json").read_text())
            binding = json.loads((pub / "registry-binding.json").read_text())
            build = (args.directory / "B/build-id.txt").read_text().strip()
            response = (pub / "deployment-http.txt").read_text(encoding="utf-8")
            if (runtime["status"] != "VERIFIED" or binding["image_reference"] != image
                    or not runtime["deployments"] or any(d["verified_image"] != image for d in runtime["deployments"])
                    or not build or build not in response or "nginx-demo" not in response):
                raise ValueError("Runtime evidence does not agree")
            report.update(runtime_digest_and_http="SUCCESS", image_reference=image, build_id=build)
        except (OSError, ValueError, KeyError):
            report.update(eks_deployment="FAILURE", runtime_digest_and_http="FAILURE")
    args.directory.mkdir(parents=True, exist_ok=True)
    (args.directory / "execution-status.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return int(args.deploy == "success" and report["eks_deployment"] != "SUCCESS")


if __name__ == "__main__":
    raise SystemExit(main())
