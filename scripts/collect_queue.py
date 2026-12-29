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
import math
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
    ("AI Agents", "topic:ai-agent (docker OR self-hosted) stars:>500 archived:false"),
    ("LLM Inference", "(topic:llm-inference OR topic:local-llm OR topic:llm-serving) stars:>500 archived:false"),
    ("RAG & Vector DB", "(topic:rag OR topic:vector-database) (docker OR self-hosted) stars:>500 archived:false"),
    ("Workflow Automation", "topic:workflow-automation self-hosted stars:>500 archived:false"),
    ("AI Gateway", "(topic:llm-proxy OR topic:ai-gateway OR topic:llm-gateway) stars:>350 archived:false"),
    ("MCP Servers", "topic:mcp-server (docker OR server) stars:>400 archived:false"),
]

BAD_REPO_SUBSTRINGS = (
    "awesome-",
    "awesome ",
    "curated list",
    "roadmap",
    "interview",
    "cheatsheet",
    "cheat-sheet",
    "tutorial",
    "course",
    "bootcamp",
    "boilerplate",
    "starter-kit",
    "icon-set",
    "svg icons",
    "claude-skill",
    "agent-skill",
    "cursor-rules",
    "prompt-engineering",
    "benchmark-dataset",
    "paper-list",
)

BAD_NAME_AFFIXES = (
    "awesome-",
    "-sdk",
    "-python-sdk",
    "-js-sdk",
    "-ts-sdk",
    "-tutorial",
    "-examples",
    "-cookbook",
    "-skill",
    "-skills",
    "-prompts",
    "-icons",
    "-svg",
)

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


def is_low_value_repo_metadata(full_name: str, name: str, desc: str, stars: int) -> bool:
    if stars < 300:
        return True
    low_name = name.lower().strip()
    for affix in BAD_NAME_AFFIXES:
        if affix.startswith("-") and low_name.endswith(affix):
            return True
        if affix.endswith("-") and low_name.startswith(affix):
            return True
    lower_combo = f"{full_name} {desc}".lower()
    if any(bad in lower_combo for bad in BAD_REPO_SUBSTRINGS):
        return True
    return False


def compute_repo_quality_score(
    *,
    stars: int,
    has_compose: bool,
    has_dockerfile: bool,
    detected_services: list[str],
    readme_len: int,
) -> float:
    star_points = math.log10(max(stars, 10)) * 28.0
    compose_points = 35.0 if has_compose else 0.0
    dockerfile_points = 15.0 if has_dockerfile else 0.0
    service_points = min(len(detected_services), 5) * 5.0
    readme_points = 8.0 if readme_len >= 1200 else 0.0
    return round(star_points + compose_points + dockerfile_points + service_points + readme_points, 2)


def inspect_repository_facts(repo_item: dict[str, Any], category: str, headers: dict[str, str]) -> dict[str, Any] | None:
    full_name = str(repo_item.get("full_name") or "").strip()
    name = str(repo_item.get("name") or "").strip()
    if not full_name or not name:
        return None
    desc = str(repo_item.get("description") or "")
    stars = int(repo_item.get("stargazers_count") or 0)
    if is_low_value_repo_metadata(full_name, name, desc, stars):
        return None

    try:
        root_items = http_request_json(f"https://api.github.com/repos/{full_name}/contents", headers=headers, timeout=12)
    except Exception:
        return None
    if not isinstance(root_items, list):
        return None

    filenames = {str(item.get("name", "")): str(item.get("path", "")) for item in root_items if isinstance(item, dict)}
    lower_map = {k.lower(): k for k in filenames}

    dockerfile_paths = [
        filenames[lower_map[k]]
        for k in lower_map
        if k == "dockerfile" or k.startswith("dockerfile.") or k.endswith(".dockerfile")
    ]
    compose_paths = [
        filenames[lower_map[k]]
        for k in (
            "compose.release.yml",
            "compose.yaml",
            "compose.yml",
            "docker-compose.yml",
            "docker-compose.yaml",
            "docker-compose.prod.yml",
        )
        if k in lower_map
    ]

    # Many major self-hosted flagships store Compose/Dockerfiles inside docker/ or deploy/
    if not compose_paths or not dockerfile_paths:
        for subdir in ("docker", "deploy"):
            if subdir in lower_map:
                try:
                    sub_items = http_request_json(
                        f"https://api.github.com/repos/{full_name}/contents/{urllib.parse.quote(filenames[lower_map[subdir]])}",
                        headers=headers,
                        timeout=10,
                    )
                    if isinstance(sub_items, list):
                        for sitem in sub_items:
                            if not isinstance(sitem, dict) or sitem.get("type") != "file":
                                continue
                            sname = str(sitem.get("name", "")).lower()
                            spath = str(sitem.get("path", ""))
                            if not spath:
                                continue
                            if "compose" in sname and (sname.endswith(".yml") or sname.endswith(".yaml")):
                                compose_paths.append(spath)
                            elif sname == "dockerfile" or sname.startswith("dockerfile.") or sname.endswith(".dockerfile"):
                                dockerfile_paths.append(spath)
                except Exception:
                    continue

    has_dockerfile = bool(dockerfile_paths)
    has_compose = bool(compose_paths)

    # Quality-first gate: require actual container self-hostability (Compose or Dockerfile), never bare SDKs/libraries
    if not (has_compose or has_dockerfile):
        return None

    manifest_candidates = [
        lower_map[k]
        for k in ("package.json", "pyproject.toml", "requirements.txt", "go.mod", "cargo.toml")
        if k in lower_map
    ]

    dockerfile_snippet = fetch_github_file_text(full_name, dockerfile_paths[0], headers, max_chars=2500) if dockerfile_paths else ""
    compose_snippet = fetch_github_file_text(full_name, compose_paths[0], headers, max_chars=4500) if compose_paths else ""
    manifest_snippet = fetch_github_file_text(full_name, manifest_candidates[0], headers, max_chars=2500) if manifest_candidates else ""

    readme_name = lower_map.get("readme.en.md") or lower_map.get("readme.md") or lower_map.get("readme")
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
    quality_score = compute_repo_quality_score(
        stars=stars,
        has_compose=has_compose,
        has_dockerfile=has_dockerfile,
        detected_services=detected_services,
        readme_len=len(readme_excerpt),
    )

    return {
        "slug": slugify_repo_name(name),
        "repo_full_name": full_name,
        "repo_url": str(repo_item.get("html_url") or f"https://github.com/{full_name}"),
        "suggested_category": category,
        "quality_score": quality_score,
        "description": desc,
        "stars": stars,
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
    now_utc = dt.datetime.now(dt.timezone.utc)
    day_of_year = now_utc.timetuple().tm_yday
    active_since = (now_utc - dt.timedelta(days=180)).strftime("%Y-%m-%d")
    rotated = SEARCH_QUERIES[day_of_year % len(SEARCH_QUERIES):] + SEARCH_QUERIES[:day_of_year % len(SEARCH_QUERIES)]
    featured_category = rotated[0][0]

    collected: list[dict[str, Any]] = []
    seen_slugs = set(existing_slugs)
    seen_repos = set(existing_repos)

    # Gather a rich candidate pool across categories, then pick the highest-scoring flagship project(s)
    target_pool = max(limit * 6, 8)
    per_category_cap = max(2, limit)

    for category, query in rotated:
        if len(collected) >= target_pool:
            break
        full_query = f"{query} pushed:>{active_since}"
        encoded_q = urllib.parse.quote(full_query)
        search_url = f"https://api.github.com/search/repositories?q={encoded_q}&sort=stars&order=desc&per_page=18"
        try:
            res = http_request_json(search_url, headers=headers, timeout=15)
        except Exception as exc:
            print(f"[WARN] GitHub search failed for '{full_query}': {exc}")
            continue
        items = res.get("items", []) if isinstance(res, dict) else []
        cat_added = 0
        for item in items:
            if len(collected) >= target_pool or cat_added >= per_category_cap:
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
            cat_added += 1
            time.sleep(0.35)

    collected.sort(
        key=lambda f: (
            float(f.get("quality_score", 0.0)) + (12.0 if f.get("suggested_category") == featured_category else 0.0),
            int(f.get("stars", 0)),
        ),
        reverse=True,
    )
    return collected[:limit]


def compute_daily_quota(pipeline_cfg: dict[str, Any]) -> tuple[int, str, int]:
    launch_str = str(pipeline_cfg.get("launch_date", "2026-12-15"))
    launch_date = dt.date.fromisoformat(launch_str)
    today_date = dt.datetime.now(dt.timezone.utc).date()
    days_since = max(0, (today_date - launch_date).days)
    sprint_days = int(pipeline_cfg.get("sprint_days", 12))
    if days_since < sprint_days:
        return int(pipeline_cfg.get("sprint_daily_tasks", 3)), "sprint", days_since
    return int(pipeline_cfg.get("cruise_daily_tasks", 1)), "cruise", days_since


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
        "target_credits_estimate": "~95-120 credits/day (1 curated flagship guide, cross-vendor Qwen4-Max 2.4T + MiniMax-M4 at xhigh effort)",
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
