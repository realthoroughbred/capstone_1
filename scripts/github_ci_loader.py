"""Reuse the repository's existing safe Git credential helper API client."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("github_ci", Path(__file__).with_name("github-ci.py"))
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
github_api = _module.api
