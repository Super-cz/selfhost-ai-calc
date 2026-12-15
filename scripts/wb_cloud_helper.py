#!/usr/bin/env python3
"""
WorkBuddy Cloud Sandbox Helper for SelfHostCalc.
Pure Python 3 standard library only — zero external dependencies.

Subcommands:
  fetch-next --repo Super-cz/selfhost-ai-calc
  validate   /tmp/wb_guide_output.json
  publish    /tmp/wb_guide_output.json --repo Super-cz/selfhost-ai-calc
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ALLOWED_CATEGORIES = {
    "Workflow Automation",
    "AI Agents",
    "LLM Inference",
    "AI Gateway",
    "RAG & Vector DB",
    "MCP Servers",
}

FORBIDDEN_PLACEHOLDERS = (
    "lorem ipsum",
    "[todo]",
    "todo:",
    "tbd",
    "insert here",
    "coming soon",
    "placeholder text",
    "replace me",
)


def get_token(token_file: str | None = None) -> str:
    for env_key in ("GITHUB_PAT", "GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    candidates = []
    if token_file:
        candidates.append(Path(token_file).expanduser())
    candidates.extend([
        Path.home() / ".config" / "selfhostcalc" / "github_pat",
        Path("/tmp/github_pat.txt"),
    ])
    for p in candidates:
        if p.exists():
            content = p.read_text(encoding="utf-8").strip()
            if content:
                return content
    return ""


def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> tuple[int, str]:
    req_headers = {"User-Agent": "SelfHostCalc-WB-Helper/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.status, resp.read().decode("utf-8", errors="replace")


def http_put_json(url: str, body: dict[str, Any], headers: dict[str, str], timeout: int = 20) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req_headers = {
        "User-Agent": "SelfHostCalc-WB-Helper/1.0",
        "Content-Type": "application/json",
    }
    req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="PUT")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, json.loads(raw)


def preflight_github(token: str) -> tuple[bool, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    delays = (2, 4, 6)
    for attempt in range(3):
        try:
            status, _ = http_get("https://api.github.com/rate_limit", headers=headers, timeout=4)
            if status == 200:
                return True, "OK"
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                return False, f"AUTH_ERROR (HTTP {err.code})"
        except Exception:
            pass
        if attempt < len(delays):
            time.sleep(delays[attempt])
    return False, "NETWORK_UNAVAILABLE_ABORT"


def fetch_queue_with_failover(repo: str, token: str) -> dict[str, Any] | None:
    owner, repo_name = repo.split("/", 1)
    ts_bust = int(time.time() // 60)
    mirrors = [
        (
            f"https://cdn.jsdelivr.net/gh/{repo}@main/data/queue/today.json?t={ts_bust}",
            {"Accept": "application/json"},
        ),
        (
            f"https://{owner.lower()}.github.io/{repo_name}/api/today.json?t={ts_bust}",
            {"Accept": "application/json"},
        ),
        (
            f"https://api.github.com/repos/{repo}/contents/data/queue/today.json",
            {
                "Accept": "application/vnd.github.raw+json",
                "X-GitHub-Api-Version": "2022-11-28",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        ),
    ]
    for url, headers in mirrors:
        try:
            status, raw = http_get(url, headers=headers, timeout=12)
            if status == 200 and raw.strip():
                obj = json.loads(raw)
                if isinstance(obj, dict) and "tasks" in obj:
                    return obj
        except Exception:
            continue
    return None


def remote_guide_exists(repo: str, slug: str, token: str) -> tuple[bool, str | None]:
    url = f"https://api.github.com/repos/{repo}/contents/data/guides/{slug}.json"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        status, raw = http_get(url, headers=headers, timeout=10)
        if status == 200:
            obj = json.loads(raw)
            return True, obj.get("sha")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return False, None
    except Exception:
        pass
    return False, None


def count_words_recursive(val: Any) -> int:
    if isinstance(val, str):
        return len(re.findall(r"[A-Za-z0-9_./-]+", val))
    if isinstance(val, list):
        return sum(count_words_recursive(v) for v in val)
    if isinstance(val, dict):
        return sum(count_words_recursive(v) for v in val.values())
    return 0


def validate_guide_dict(data: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Root JSON value must be an object."]

    required_top = [
        "slug",
        "title",
        "repo_full_name",
        "repo_url",
        "category",
        "updated_at",
        "verified_version",
        "stars_snapshot",
        "license",
        "summary",
        "verdict_150w",
        "hardware_profile",
        "docker_compose_template",
        "deployment_steps",
        "troubleshooting",
        "architecture_notes",
        "faqs",
    ]
    for k in required_top:
        if k not in data or data[k] in (None, "", []):
            errors.append(f"Missing or empty top-level field: {k}")

    slug = str(data.get("slug", ""))
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,62}$", slug):
        errors.append(f"Invalid slug '{slug}': must be lowercase alphanumeric + hyphens.")

    cat = str(data.get("category", ""))
    if cat not in ALLOWED_CATEGORIES:
        errors.append(f"Invalid category '{cat}': must be one of {sorted(ALLOWED_CATEGORIES)}.")

    repo_url = str(data.get("repo_url", ""))
    if not repo_url.startswith("https://github.com/"):
        errors.append("repo_url must start with https://github.com/.")

    hp = data.get("hardware_profile")
    if isinstance(hp, dict):
        for num_key, min_val in (
            ("base_ram_gb", 0.1),
            ("per_10_users_ram_gb", 0.0),
            ("base_vcpu", 1),
            ("base_disk_gb", 1),
            ("saas_cloud_equivalent_usd_mo", 0),
        ):
            val = hp.get(num_key)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or val < min_val:
                errors.append(f"hardware_profile.{num_key} must be numeric >= {min_val}.")
        for bool_key in ("requires_gpu", "optional_local_llm"):
            if not isinstance(hp.get(bool_key), bool):
                errors.append(f"hardware_profile.{bool_key} must be a boolean.")
        vram = hp.get("gpu_vram_tiers")
        if not isinstance(vram, dict) or not all(k in vram for k in ("7b_q4", "14b_q4", "32b_q4", "70b_q4")):
            errors.append("hardware_profile.gpu_vram_tiers must define 7b_q4, 14b_q4, 32b_q4, 70b_q4.")
        breakdown = hp.get("memory_breakdown_gb")
        if not isinstance(breakdown, dict) or not all(
            k in breakdown and isinstance(breakdown[k], (int, float)) and breakdown[k] >= 0
            for k in ("app_core", "database_cache", "vector_index", "os_headroom")
        ):
            errors.append("hardware_profile.memory_breakdown_gb must contain numeric app_core, database_cache, vector_index, os_headroom.")
    else:
        errors.append("hardware_profile must be an object.")

    dc = data.get("docker_compose_template")
    if isinstance(dc, dict):
        yaml_txt = str(dc.get("compose_yaml", ""))
        if "services:" not in yaml_txt or len(yaml_txt.strip()) < 80:
            errors.append("docker_compose_template.compose_yaml must include 'services:' and >= 80 chars.")
        port = dc.get("default_port")
        if not isinstance(port, int) or not (1 <= port <= 65535):
            errors.append("docker_compose_template.default_port must be integer 1..65535.")
        env_vars = dc.get("env_vars")
        if not isinstance(env_vars, list) or len(env_vars) < 2:
            errors.append("docker_compose_template.env_vars must have >= 2 items.")
        else:
            for idx, ev in enumerate(env_vars):
                if not isinstance(ev, dict) or not ev.get("name") or not ev.get("description"):
                    errors.append(f"env_vars[{idx}] must have name and description.")
        if not str(dc.get("reverse_proxy_caddyfile", "")).strip():
            errors.append("docker_compose_template.reverse_proxy_caddyfile must be non-empty.")
    else:
        errors.append("docker_compose_template must be an object.")

    steps = data.get("deployment_steps")
    if not isinstance(steps, list) or len(steps) < 3:
        errors.append("deployment_steps must contain at least 3 concrete steps.")
    else:
        for idx, st in enumerate(steps):
            if not isinstance(st, dict) or not st.get("step_title") or not st.get("commands"):
                errors.append(f"deployment_steps[{idx}] requires step_title, description, and commands.")

    trouble = data.get("troubleshooting")
    if not isinstance(trouble, list) or len(trouble) < 4:
        errors.append("troubleshooting must contain at least 4 specific error entries.")
    else:
        for idx, tr in enumerate(trouble):
            if not isinstance(tr, dict) or not tr.get("error_signature") or not tr.get("cause") or not tr.get("fix_commands"):
                errors.append(f"troubleshooting[{idx}] requires error_signature, cause, and fix_commands.")

    faqs = data.get("faqs")
    if not isinstance(faqs, list) or len(faqs) < 4:
        errors.append("faqs must contain at least 4 Q&A entries.")
    else:
        for idx, fq in enumerate(faqs):
            if not isinstance(fq, dict) or len(str(fq.get("question", ""))) < 10 or len(str(fq.get("answer", ""))) < 30:
                errors.append(f"faqs[{idx}] must have substantive question and answer.")

    raw_dump = json.dumps(data, ensure_ascii=False).lower()
    for bad in FORBIDDEN_PLACEHOLDERS:
        if bad in raw_dump:
            errors.append(f"Forbidden placeholder string found: '{bad}'")

    total_words = count_words_recursive({
        "summary": data.get("summary", ""),
        "verdict_150w": data.get("verdict_150w", ""),
        "architecture_notes": data.get("architecture_notes", ""),
        "deployment_steps": data.get("deployment_steps", []),
        "troubleshooting": data.get("troubleshooting", []),
        "faqs": data.get("faqs", []),
    })
    if total_words < 700:
        errors.append(f"Insufficient substantive word count: {total_words} words (minimum 700 required).")

    return errors


def schema_template_hint() -> dict[str, Any]:
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return {
        "slug": "lowercase-repo-slug",
        "title": "<Tool Name> Self-Hosting Guide & Hardware Sizing Calculator (2026)",
        "repo_full_name": "owner/repo",
        "repo_url": "https://github.com/owner/repo",
        "category": "One of: Workflow Automation | AI Agents | LLM Inference | AI Gateway | RAG & Vector DB | MCP Servers",
        "updated_at": today,
        "verified_version": "latest tag or branch",
        "stars_snapshot": 1234,
        "license": "MIT",
        "summary": "Concise 2-sentence engineering overview.",
        "verdict_150w": "120-160 word direct opinion on who should self-host vs use managed cloud, exact RAM floor, and primary operational trade-off.",
        "hardware_profile": {
            "base_ram_gb": 2.0,
            "per_10_users_ram_gb": 0.5,
            "base_vcpu": 2,
            "base_disk_gb": 25,
            "requires_gpu": False,
            "optional_local_llm": True,
            "gpu_vram_tiers": {"7b_q4": 6, "14b_q4": 10, "32b_q4": 22, "70b_q4": 44},
            "memory_breakdown_gb": {
                "app_core": 0.8,
                "database_cache": 0.6,
                "vector_index": 0.2,
                "os_headroom": 0.4,
            },
            "saas_cloud_equivalent_usd_mo": 29.0,
        },
        "docker_compose_template": {
            "compose_yaml": "services:\n  app:\n    image: ...",
            "default_port": 8080,
            "container_service_name": "app",
            "env_vars": [
                {"name": "PORT", "default": "8080", "description": "HTTP bind port", "required": True},
                {"name": "DATABASE_URL", "default": "postgres://...", "description": "Database connection string", "required": True},
            ],
            "reverse_proxy_caddyfile": "app.example.com {\n  reverse_proxy 127.0.0.1:8080\n}",
        },
        "deployment_steps": [
            {"step_title": "1. Prepare environment", "description": "...", "commands": "..."},
            {"step_title": "2. Start Docker Compose stack", "description": "...", "commands": "..."},
            {"step_title": "3. Verify health endpoint", "description": "...", "commands": "..."},
        ],
        "troubleshooting": [
            {"error_signature": "Exact error string 1", "cause": "...", "fix_commands": "..."},
            {"error_signature": "Exact error string 2", "cause": "...", "fix_commands": "..."},
            {"error_signature": "Exact error string 3", "cause": "...", "fix_commands": "..."},
            {"error_signature": "Exact error string 4", "cause": "...", "fix_commands": "..."},
        ],
        "architecture_notes": "200+ word deep dive into memory spikes, persistence, queue workers, and OOM pitfalls.",
        "faqs": [
            {"question": "...", "answer": "..."},
            {"question": "...", "answer": "..."},
            {"question": "...", "answer": "..."},
            {"question": "...", "answer": "..."},
        ],
    }


def cmd_fetch_next(args: argparse.Namespace) -> int:
    token = get_token(args.token_file)
    ok, msg = preflight_github(token)
    if not ok:
        print(f"STATUS: {msg}")
        return 0 if msg == "NETWORK_UNAVAILABLE_ABORT" else 1

    queue = fetch_queue_with_failover(args.repo, token)
    if queue is None:
        print("STATUS: NETWORK_UNAVAILABLE_ABORT")
        return 0

    tasks = queue.get("tasks", [])
    if not tasks:
        print("STATUS: ALL_DONE_TODAY")
        return 0

    for task in tasks:
        slug = str(task.get("slug", "")).strip()
        if not slug:
            continue
        exists, _ = remote_guide_exists(args.repo, slug, token)
        if not exists:
            payload = {
                "queue_meta": {
                    "date_utc": queue.get("date_utc"),
                    "mode": queue.get("mode"),
                    "daily_quota": queue.get("daily_quota"),
                },
                "task": task,
                "required_output_schema": schema_template_hint(),
            }
            out_path = Path(args.output)
            out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"STATUS: TASK_READY {out_path}")
            return 0

    print("STATUS: ALL_DONE_TODAY")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    p = Path(args.json_path)
    if not p.exists():
        print(f"VALIDATION_FAILED: File not found: {p}")
        return 1
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"VALIDATION_FAILED: Invalid JSON syntax: {exc}")
        return 1
    errors = validate_guide_dict(data)
    if errors:
        print("VALIDATION_FAILED:")
        for e in errors:
            print(f"  - {e}")
        return 1
    words = count_words_recursive({
        "summary": data.get("summary", ""),
        "verdict_150w": data.get("verdict_150w", ""),
        "architecture_notes": data.get("architecture_notes", ""),
        "deployment_steps": data.get("deployment_steps", []),
        "troubleshooting": data.get("troubleshooting", []),
        "faqs": data.get("faqs", []),
    })
    print(f"VALIDATION_OK (slug={data['slug']}, words={words}, errors=0)")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    token = get_token(args.token_file)
    if not token:
        print("PUBLISH_FAILED: Missing GITHUB_PAT environment variable or token file.")
        return 1

    p = Path(args.json_path)
    if not p.exists():
        print(f"PUBLISH_FAILED: File not found: {p}")
        return 1
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"PUBLISH_FAILED: Invalid JSON: {exc}")
        return 1

    errors = validate_guide_dict(data)
    if errors:
        print("PUBLISH_FAILED: Local validation failed:")
        for e in errors:
            print(f"  - {e}")
        return 1

    slug = data["slug"]
    exists, existing_sha = remote_guide_exists(args.repo, slug, token)
    encoded_content = base64.b64encode((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")).decode("ascii")

    api_url = f"https://api.github.com/repos/{args.repo}/contents/data/guides/{slug}.json"
    body: dict[str, Any] = {
        "message": f"feat(guide): {'update' if exists else 'publish'} {slug} sizing profile",
        "content": encoded_content,
        "branch": "main",
    }
    if existing_sha:
        body["sha"] = existing_sha

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Authorization": f"Bearer {token}",
    }

    delays = (2, 4, 8)
    last_err = ""
    for attempt in range(3):
        try:
            status, resp = http_put_json(api_url, body, headers=headers, timeout=20)
            if status in (200, 201):
                html_url = resp.get("content", {}).get("html_url", api_url)
                print(f"PUBLISHED_OK: {html_url}")
                return 0
        except urllib.error.HTTPError as err:
            err_body = err.read().decode("utf-8", errors="replace")[:300]
            last_err = f"HTTP {err.code}: {err_body}"
            if err.code in (401, 403, 422):
                break
        except Exception as exc:
            last_err = str(exc)
        if attempt < len(delays):
            time.sleep(delays[attempt])

    print(f"PUBLISH_FAILED: {last_err}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="WorkBuddy Cloud Helper for SelfHostCalc")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch-next", help="Check GitHub connectivity & fetch next unclaimed daily task")
    p_fetch.add_argument("--repo", default="Super-cz/selfhost-ai-calc")
    p_fetch.add_argument("--output", default="/tmp/wb_current_task.json")
    p_fetch.add_argument("--token-file", default=None)

    p_val = sub.add_parser("validate", help="Strictly validate generated guide JSON before publishing")
    p_val.add_argument("json_path")

    p_pub = sub.add_parser("publish", help="Validate and push guide JSON via single HTTPS PUT to GitHub")
    p_pub.add_argument("json_path")
    p_pub.add_argument("--repo", default="Super-cz/selfhost-ai-calc")
    p_pub.add_argument("--token-file", default=None)

    args = parser.parse_args()
    if args.command == "fetch-next":
        return cmd_fetch_next(args)
    if args.command == "validate":
        return cmd_validate(args)
    if args.command == "publish":
        return cmd_publish(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
