"""Exercise fail-closed decisions, separate patch/CVE causes, and immutable baselines."""
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("nginx_policy", SCRIPTS / "nginx-policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class NginxPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "B"
        self.out.mkdir()
        baseline = self.root / "baseline"
        baseline.mkdir()
        raw = b'<h4>Mainline version</h4><a href="/download/nginx-1.31.10.tar.gz">x</a><h4>Stable version</h4><a href="/download/nginx-1.30.8.tar.gz">x</a><h4>Legacy versions</h4><a href="/download/nginx-1.28.3.tar.gz">x</a>'
        (baseline / "nginx-download.html").write_bytes(raw)
        self.baseline = baseline / "baseline.json"
        self.baseline.write_text(json.dumps({"source": policy.SOURCE, "checked_at": datetime.now(timezone.utc).isoformat(), "source_sha256": hashlib.sha256(raw).hexdigest(), "versions": {"stable": "1.30.8", "mainline": "1.31.10"}}))
        self.write_image("1.30.8", [])

    def write_image(self, version, vulnerabilities):
        digest = "sha256:" + "a" * 64
        (self.out / "nginx-version.txt").write_text("nginx version: nginx/" + version + "\n")
        (self.out / "image-config-digest.txt").write_text(digest)
        sbom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": [{"name": "nginx", "version": version + "-r0", "type": "application"}]}
        sbom_path = self.out / "sbom.cdx.json"
        sbom_path.write_text(json.dumps(sbom))
        (self.out / "sbom-link.json").write_text(json.dumps({"image_config_digest": digest, "sbom_sha256": hashlib.sha256(sbom_path.read_bytes()).hexdigest(), "component_count": 1, "schema_version": "1.6"}))
        report = {"Metadata": {"OS": {"Family": "alpine", "EOSL": False}}, "Results": [{"Packages": [{"Name": "nginx", "Version": version}], "Vulnerabilities": vulnerabilities}]}
        (self.out / "trivy.json").write_text(json.dumps(report))
        (self.out / "trivy-gate-exit.txt").write_text("1" if vulnerabilities else "0")

    def evaluate(self, **kwargs):
        return policy.evaluate(self.out, self.baseline, **kwargs)

    def test_clean_latest_passes(self):
        self.assertEqual(self.evaluate()["status"], "PASS")

    def test_mainline_latest_passes(self):
        self.write_image("1.31.10", [])
        self.assertEqual(self.evaluate()["status"], "PASS")

    def test_old_patch_is_blocked_even_without_cves(self):
        self.write_image("1.30.0", [])
        result = self.evaluate()
        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["high"], 0)
        self.assertTrue(result["reasons"][0].startswith("NGINX_PATCH_BELOW_BASELINE"))

    def test_latest_with_os_cve_is_blocked(self):
        self.write_image("1.30.8", [{"PkgName": "libssl3", "Severity": "HIGH"}])
        result = self.evaluate()
        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["nginx_high_critical"], 0)
        self.assertTrue(result["reasons"][0].startswith("KNOWN_VULNERABILITIES"))

    def test_patch_and_cve_are_separate(self):
        self.write_image("1.30.0", [{"PkgName": "nginx", "Severity": "CRITICAL"}])
        result = self.evaluate()
        self.assertEqual(len(result["reasons"]), 2)
        self.assertEqual(result["nginx_high_critical"], 1)

    def test_missing_inventory_never_passes(self):
        (self.out / "trivy.json").write_text('{"Results": []}')
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_unidentified_version_never_passes(self):
        (self.out / "nginx-version.txt").write_text("nginx: command failed")
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_sbom_and_runtime_version_must_agree(self):
        (self.out / "nginx-version.txt").write_text("nginx version: nginx/1.31.10")
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_failed_http_is_not_approved_by_clean_scan(self):
        self.assertEqual(self.evaluate(pipeline_exit=1, stage="http")["status"], "ERROR")
        self.assertTrue((self.out / "verdict.html").is_file())

    def test_scanner_error_never_passes(self):
        (self.out / "trivy-gate-exit.txt").write_text("2")
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_stale_baseline_never_passes(self):
        doc = json.loads(self.baseline.read_text())
        doc["checked_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        self.baseline.write_text(json.dumps(doc))
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_edited_baseline_cannot_lower_policy(self):
        doc = json.loads(self.baseline.read_text())
        doc["versions"]["stable"] = "1.30.0"
        self.baseline.write_text(json.dumps(doc))
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_modified_sbom_never_passes(self):
        with (self.out / "sbom.cdx.json").open("a") as handle:
            handle.write(" ")
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_file_components_do_not_need_package_versions(self):
        path = self.out / "sbom.cdx.json"
        doc = json.loads(path.read_text())
        doc["components"].append({"name": "/etc/nginx/nginx.conf", "type": "file"})
        path.write_text(json.dumps(doc))
        link_path = self.out / "sbom-link.json"
        link = json.loads(link_path.read_text())
        link.update(component_count=2, sbom_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        link_path.write_text(json.dumps(link))
        result = self.evaluate()
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["sbom_package_count"], 1)

    def test_package_without_version_is_an_error(self):
        path = self.out / "sbom.cdx.json"
        doc = json.loads(path.read_text())
        doc["components"][0].pop("version")
        path.write_text(json.dumps(doc))
        link_path = self.out / "sbom-link.json"
        link = json.loads(link_path.read_text())
        link["sbom_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        link_path.write_text(json.dumps(link))
        self.assertEqual(self.evaluate()["status"], "ERROR")

    def test_legacy_section_is_not_current_support(self):
        self.write_image("1.28.3", [])
        self.assertEqual(self.evaluate()["status"], "BLOCK")

    def test_malformed_official_page_rejected(self):
        with self.assertRaises(ValueError):
            policy.releases("<h4>Stable version</h4>no release")


if __name__ == "__main__":
    unittest.main()
