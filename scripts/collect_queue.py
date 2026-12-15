#!/usr/bin/env python3
"""
Daily Collector & Live US Benchmark Probe for SelfHostCalc.
Pure Python 3.12 standard library only (zero third-party pip dependencies).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "pipeline.json"
GUIDES_DIR = ROOT_DIR / "data" / "guides"
BENCHMARKS_PATH = ROOT_DIR / "data" / "benchmarks" / "live_models.json"
QUEUE_PATH = ROOT_DIR / "data" / "queue" / "today.json"

SEARCH_QUERIES = [
    ("MCP Servers", "topic:mcp-server stars:>150 archived:false"),
    ("AI Agents", "topic:ai-agent docker stars:>300 archived:false"),
    ("LLM Inference", "topic:llm-inference OR topic:local-llm stars:>300 archived:false"),
    ("RAG & Vector DB", "topic:rag vector-database docker stars:>250 archived:false"),
    ("Workflow Automation", "topic:workflow-automation self-hosted stars:>300 archived:false"),
    ("AI Gateway", "topic:llm-proxy OR topic:ai-gateway stars:>150 archived:false"),
]

PROVIDER_PROBES = [
    {"provider": "OpenRouter", "endpoint": "https://openrouter.ai/api/v1/models", "region_hint": "US-Anycast (Cloudflare)"},
    {"provider": "Groq", "endpoint": "https://api.groq.com/openai/v1/models", "region_hint": "US-West / Global Edge"},
    {"provider": "Together AI", "endpoint": "https://api.together.xyz/v1/models", "region_hint": "US-West"},
    {"provider": "Fireworks AI", "endpoint": "https://api.fireworks.ai/inference/v1/models", "region_hint": "US-Multi"},
    {"provider": "Anthropic", "endpoint": "https://api.anthropic.com/v1/models", "region_hint": "US-East / Edge"},
    {"provider": "OpenAI", "endpoint": "https://api.openai.com/v1/models", "region_hint": "US-Multi"},
]

PREFERRED_PREFIXES = (
    "deepseek/",
    "anthropic/",
    "openai/",
    "google/",
    "qwen/",
    "meta-llama/",
    "mistralai/",
    "x-ai/",
)


def http_request_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 15,
) -> Any:
    req_headers = {
        "User-Agent": "SelfHostCalc-Collector/1.0 (+https://github.com/Super-cz/selfhost-ai-calc)",
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def http_request_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 12,
) -> str:
    req_headers = {
        "User-Agent": "SelfHostCalc-Collector/1.0 (+https://github.com/Super-cz/selfhost-ai-calc)",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read().decode("utf-8", errors="replace")


def probe_endpoint_latency(endpoint: str, timeout: int = 8) -> dict[str, Any]:
    req = urllib.request.Request(
        endpoint,
        headers={"User-Agent": "SelfHostCalc-LatencyProbe/1.0"},
        method="GET",
    )
    ctx = ssl.create_default_context()
    start = time.perf_counter()
    status_code = 0
    reachable = False
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status_code = resp.status
            resp.read(256)
            reachable = True
    except urllib.error.HTTPError as err:
        # 401/403/404/405 still confirms TLS + HTTP edge response latency
        status_code = err.code
        reachable = err.code < 500
    except Exception:
        status_code = 0
        reachable = False
    elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
    return {
        "http_status": status_code,
        "reachable": reachable,
        "us_probe_latency_ms": elapsed_ms,
    }


def parse_per_million(raw_val: Any) -> float | None:
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
        if val < 0:
            return None
        return round(val * 1_000_000, 4)
    except (ValueError, TypeError):
        return None


def fetch_live_llm_benchmarks() -> dict[str, Any]:
    now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    probes: list[dict[str, Any]] = []
    for item in PROVIDER_PROBES:
        res = probe_endpoint_latency(item["endpoint"])
        probes.append({
            "provider": item["provider"],
            "endpoint": item["endpoint"],
            "region_hint": item["region_hint"],
            **res,
        })

    models_out: list[dict[str, Any]] = []
    try:
        payload = http_request_json("https://openrouter.ai/api/v1/models", timeout=20)
        raw_models = payload.get("data", []) if isinstance(payload, dict) else []
        seen_ids: set[str] = set()
        for m in raw_models:
            mid = str(m.get("id", ""))
            if not mid or mid in seen_ids:
                continue
            if ":free" in mid or ":extended" in mid or ":nitro" in mid or ":floor" in mid:
                continue
            if not mid.startswith(PREFERRED_PREFIXES):
                continue
            pricing = m.get("pricing") or {}
            in_pm = parse_per_million(pricing.get("prompt"))
            out_pm = parse_per_million(pricing.get("completion"))
            if in_pm is None or out_pm is None or (in_pm == 0 and out_pm == 0):
                continue
            seen_ids.add(mid)
            provider = mid.split("/", 1)[0]
            ctx_len = int(m.get("context_length") or 0)
            blended_pm = round(in_pm * 0.75 + out_pm * 0.25, 4)
            is_open_weight = provider in {"deepseek", "qwen", "meta-llama", "mistralai"} or "gemma" in mid or "gpt-oss" in mid
            models_out.append({
                "id": mid,
                "name": str(m.get("name") or mid),
                "provider": provider,
                "context_length": ctx_len,
                "input_per_1m_usd": in_pm,
                "output_per_1m_usd": out_pm,
                "blended_per_1m_usd": blended_pm,
                "is_open_weight": is_open_weight,
            })
        # Balance frontier + open weight top 30
        models_out.sort(key=lambda x: (x["blended_per_1m_usd"], -x["context_length"]))
        open_models = [m for m in models_out if m["is_open_weight"]][:16]
        closed_models = [m for m in models_out if not m["is_open_weight"]][:14]
        selected = open_models + closed_models
        selected.sort(key=lambda x: x["blended_per_1m_usd"])
        models_out = selected[:30]
    except Exception as exc:
        print(f"[WARN] OpenRouter model fetch failed: {exc}")
        if BENCHMARKS_PATH.exists():
            try:
                cached = json.loads(BENCHMARKS_PATH.read_text(encoding="utf-8"))
                models_out = cached.get("models", [])
            except Exception:
                models_out = []

    result = {
        "updated_at": now_iso,
        "probe_origin": "US Runner (GitHub Actions / Direct HTTPS)",
        "provider_probes": probes,
        "model_count": len(models_out),
        "models": models_out,
    }
    BENCHMARKS_PATH.parent.mkdir(parents=True, exist_ok=True)
    BENCHMARKS_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def get_github_headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


def slugify_repo_name(repo_name: str) -> str:
    s = repo_name.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "tool"


def load_existing_guides_metadata() -> tuple[set[str], set[str]]:
    slugs: set[str] = set()
    repos: set[str] = set()
    if not GUIDES_DIR.exists():
        return slugs, repos
    for p in GUIDES_DIR.glob("*.json"):
        slugs.add(p.stem.lower())
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if data.get("slug"):
                    slugs.add(str(data["slug"]).lower())
                if data.get("repo_full_name"):
                    repos.add(str(data["repo_full_name"]).lower())
        except Exception:
            continue
    return slugs, repos


def fetch_github_file_text(full_name: str, path: str, headers: dict[str, str], max_chars: int = 5000) -> str:
    url = f"https://api.github.com/repos/{full_name}/contents/{urllib.parse.quote(path)}"
    try:
        data = http_request_json(url, headers=headers, timeout=12)
        if isinstance(data, dict) and data.get("encoding") == "base64" and data.get("content"):
            raw = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            return raw[:max_chars]
    except Exception:
        pass
    return ""


def inspect_repository_facts(repo_item: dict[str, Any], category: str, headers: dict[str, str]) -> dict[str, Any] | None:
    full_name = repo_item.get("full_name", "")
    name = repo_item.get("name", "")
    if not full_name or not name:
        return None
    desc = str(repo_item.get("description") or "")
    lower_combo = f"{full_name} {desc}".lower()
    if any(bad in lower_combo for bad in ("awesome-", "awesome ", "curated list", "roadmap", "interview-questions")):
        return None

    try:
        root_items = http_request_json(f"https://api.github.com/repos/{full_name}/contents", headers=headers, timeout=12)
    except Exception:
        return None
    if not isinstance(root_items, list):
        return None

    filenames = {str(item.get("name", "")): str(item.get("path", "")) for item in root_items if isinstance(item, dict)}
    lower_map = {k.lower(): k for k in filenames}

    has_dockerfile = any("dockerfile" in k for k in lower_map)
    compose_candidates = [
        lower_map[k]
        for k in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
        if k in lower_map
    ]
    has_compose = bool(compose_candidates)

    manifest_candidates = [
        lower_map[k]
        for k in ("package.json", "pyproject.toml", "requirements.txt", "go.mod", "cargo.toml")
        if k in lower_map
    ]

    # Must be deployable/buildable software
    if not (has_dockerfile or has_compose or manifest_candidates):
        return None

    dockerfile_snippet = ""
    for k in lower_map:
        if k == "dockerfile" or k.startswith("dockerfile."):
            dockerfile_snippet = fetch_github_file_text(full_name, lower_map[k], headers, max_chars=2500)
            break

    compose_snippet = ""
    if compose_candidates:
        compose_snippet = fetch_github_file_text(full_name, compose_candidates[0], headers, max_chars=4000)

    manifest_snippet = ""
    if manifest_candidates:
        manifest_snippet = fetch_github_file_text(full_name, manifest_candidates[0], headers, max_chars=2500)

    readme_name = lower_map.get("readme.md") or lower_map.get("readme")
    readme_excerpt = fetch_github_file_text(full_name, readme_name, headers, max_chars=4500) if readme_name else ""

    combined_text = "\n".join([dockerfile_snippet, compose_snippet, manifest_snippet, readme_excerpt]).lower()

    service_markers = {
        "postgres": ("postgres", "pgvector", "postgresql"),
        "redis": ("redis", "valkey"),
        "qdrant": ("qdrant",),
        "weaviate": ("weaviate",),
        "milvus": ("milvus",),
        "chroma": ("chromadb", "chroma"),
        "sqlite": ("sqlite",),
        "ollama": ("ollama",),
        "vllm": ("vllm",),
        "playwright": ("playwright", "chromium", "puppeteer"),
        "cuda_gpu": ("nvidia", "cuda", "torch", "cudnn", "vllm", "gpus:"),
    }
    detected_services = [
        svc for svc, needles in service_markers.items() if any(n in combined_text for n in needles)
    ]

    ports = sorted(set(re.findall(r"(?:EXPOSE|ports:.*?-\s*[\"']?)(?:127\.0\.0\.1:)?(\d{2,5})", combined_text, re.I)))[:8]
    env_hints = sorted(set(re.findall(r"\b([A-Z][A-Z0-9_]{3,35}_(?:KEY|TOKEN|URL|HOST|PORT|SECRET|PASSWORD|DB|MODEL))\b", "\n".join([compose_snippet, readme_excerpt]))))[:12]

    license_info = repo_item.get("license") or {}
    license_spdx = str(license_info.get("spdx_id") or "Unknown")

    return {
        "slug": slugify_repo_name(name),
        "repo_full_name": full_name,
        "repo_url": str(repo_item.get("html_url") or f"https://github.com/{full_name}"),
        "suggested_category": category,
        "description": desc,
        "stars": int(repo_item.get("stargazers_count") or 0),
        "forks": int(repo_item.get("forks_count") or 0),
        "open_issues": int(repo_item.get("open_issues_count") or 0),
        "language": str(repo_item.get("language") or "Multi"),
        "license": license_spdx,
        "pushed_at": str(repo_item.get("pushed_at") or ""),
        "default_branch": str(repo_item.get("default_branch") or "main"),
        "root_files": sorted(filenames.keys())[:35],
        "has_dockerfile": has_dockerfile,
        "has_compose": has_compose,
        "detected_services": detected_services,
        "exposed_ports": ports,
        "env_hints": env_hints,
        "dockerfile_snippet": dockerfile_snippet,
        "compose_snippet": compose_snippet,
        "manifest_snippet": manifest_snippet,
        "readme_excerpt": readme_excerpt,
    }


def discover_trending_selfhosted_repos(
    existing_slugs: set[str],
    existing_repos: set[str],
    limit: int,
) -> list[dict[str, Any]]:
    headers = get_github_headers()
    day_of_year = dt.datetime.now(dt.timezone.utc).timetuple().tm_yday
    rotated = SEARCH_QUERIES[day_of_year % len(SEARCH_QUERIES):] + SEARCH_QUERIES[:day_of_year % len(SEARCH_QUERIES)]

    collected: list[dict[str, Any]] = []
    seen_slugs = set(existing_slugs)
    seen_repos = set(existing_repos)

    # Pull slightly more candidates than quota so if a task is skipped, WorkBuddy still has fresh work
    target_pool = max(limit, 3)

    for category, query in rotated:
        if len(collected) >= target_pool:
            break
        encoded_q = urllib.parse.quote(query)
        search_url = f"https://api.github.com/search/repositories?q={encoded_q}&sort=updated&order=desc&per_page=10"
        try:
            res = http_request_json(search_url, headers=headers, timeout=15)
        except Exception as exc:
            print(f"[WARN] GitHub search failed for '{query}': {exc}")
            continue
        items = res.get("items", []) if isinstance(res, dict) else []
        for item in items:
            if len(collected) >= target_pool:
                break
            full_name = str(item.get("full_name", "")).lower()
            slug = slugify_repo_name(str(item.get("name", "")))
            if not full_name or full_name in seen_repos or slug in seen_slugs:
                continue
            if item.get("archived") or item.get("fork"):
                continue
            facts = inspect_repository_facts(item, category, headers)
            if not facts:
                continue
            seen_repos.add(full_name)
            seen_slugs.add(facts["slug"])
            collected.append(facts)
            time.sleep(0.4)

    return collected[:limit]


def compute_daily_quota(pipeline_cfg: dict[str, Any]) -> tuple[int, str, int]:
    launch_str = str(pipeline_cfg.get("launch_date", "2026-12-15"))
    launch_date = dt.date.fromisoformat(launch_str)
    today_date = dt.datetime.now(dt.timezone.utc).date()
    days_since = max(0, (today_date - launch_date).days)
    sprint_days = int(pipeline_cfg.get("sprint_days", 18))
    if days_since < sprint_days:
        return int(pipeline_cfg.get("sprint_daily_tasks", 3)), "sprint", days_since
    return int(pipeline_cfg.get("cruise_daily_tasks", 2)), "cruise", days_since


def build_today_queue(skip_github: bool = False) -> dict[str, Any]:
    pipeline_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    benchmarks = fetch_live_llm_benchmarks()
    quota, mode, days_since = compute_daily_quota(pipeline_cfg)
    existing_slugs, existing_repos = load_existing_guides_metadata()

    candidates: list[dict[str, Any]] = []
    if not skip_github:
        candidates = discover_trending_selfhosted_repos(existing_slugs, existing_repos, limit=quota)

    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    top_cheap_models = benchmarks.get("models", [])[:6]
    tasks: list[dict[str, Any]] = []
    for idx, facts in enumerate(candidates, start=1):
        tasks.append({
            "task_id": f"{today_str}-{idx:02d}-{facts['slug']}",
            "slug": facts["slug"],
            "task_type": "new_tool_guide",
            "suggested_category": facts["suggested_category"],
            "repo_facts": facts,
            "llm_pricing_snapshot": top_cheap_models,
        })

    queue_obj = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "date_utc": today_str,
        "mode": mode,
        "days_since_launch": days_since,
        "daily_quota": quota,
        "target_credits_estimate": "~260-320 credits/day" if mode == "sprint" else "~170-190 credits/day",
        "task_count": len(tasks),
        "tasks": tasks,
    }
    QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    QUEUE_PATH.write_text(json.dumps(queue_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return queue_obj


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect daily live LLM benchmarks & self-hosted GitHub repo tasks.")
    parser.add_argument("--skip-github", action="store_true", help="Only probe LLM pricing/latency without querying GitHub search.")
    args = parser.parse_args()
    queue = build_today_queue(skip_github=args.skip_github)
    print(f"Collected benchmarks + queue ({queue['mode']}, day {queue['days_since_launch']}): {queue['task_count']} tasks.")


if __name__ == "__main__":
    main()
