#!/usr/bin/env python3
"""
Strict Validator, Static Site Generator, README Syncer & IndexNow Pinger for SelfHostCalc.
Pure Python 3.12 standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import ssl
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from wb_cloud_helper import validate_guide_dict  # noqa: E402

CONFIG_PATH = ROOT_DIR / "config" / "pipeline.json"
AFFILIATES_PATH = ROOT_DIR / "config" / "affiliates.json"
GUIDES_DIR = ROOT_DIR / "data" / "guides"
BENCHMARKS_PATH = ROOT_DIR / "data" / "benchmarks" / "live_models.json"
QUEUE_PATH = ROOT_DIR / "data" / "queue" / "today.json"
ASSETS_SRC_DIR = ROOT_DIR / "assets"
DIST_DIR = ROOT_DIR / "dist"
README_PATH = ROOT_DIR / "README.md"

CURATED_CROSS_COMPARISONS = [
    ("n8n", "dify"),
    ("open-webui", "dify"),
    ("ollama", "litellm"),
    ("qdrant", "dify"),
    ("n8n", "crawl4ai"),
]


def esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def safe_json_for_script(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False)
    return raw.replace("</", "<\\/")


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def find_cheapest_match(hp: dict[str, Any], affiliates: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    requires_gpu = bool(hp.get("requires_gpu"))
    target_cat = "gpu" if requires_gpu else "vps"
    base_ram = float(hp.get("base_ram_gb", 1.0))
    base_vcpu = int(hp.get("base_vcpu", 1))
    min_vram = int((hp.get("gpu_vram_tiers") or {}).get("7b_q4", 6)) if requires_gpu else 0

    candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for prov in affiliates.get("providers", []):
        if prov.get("category") != target_cat:
            continue
        for plan in prov.get("plans", []):
            if requires_gpu:
                ok = int(plan.get("vram_gb", 0)) >= min_vram
            else:
                ok = float(plan.get("ram_gb", 0)) >= base_ram and int(plan.get("vcpu", 0)) >= min(base_vcpu, 8)
            if ok:
                candidates.append((prov, plan))
    if not candidates:
        for prov in affiliates.get("providers", []):
            if prov.get("category") != target_cat:
                continue
            plans = sorted(prov.get("plans", []), key=lambda p: float(p.get("ram_gb", 0)), reverse=True)
            if plans:
                candidates.append((prov, plans[0]))
    candidates.sort(key=lambda pair: float(pair[1].get("monthly_usd", 99999)))
    return candidates[0] if candidates else None


def render_page_shell(
    *,
    title: str,
    description: str,
    canonical_url: str,
    rel_root: str,
    active_nav: str,
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
    body_html: str,
    extra_scripts: list[str] | None = None,
    json_ld_blocks: list[dict[str, Any]] | None = None,
) -> str:
    site_name = pipeline.get("site_name", "SelfHostCalc")
    repo = pipeline.get("repo", "Super-cz/selfhost-ai-calc")
    disclosure = affiliates.get("disclosure", "")
    ld_html = ""
    for block in json_ld_blocks or []:
        ld_html += f'<script type="application/ld+json">{safe_json_for_script(block)}</script>\n'

    scripts_html = f'<script defer src="{rel_root}/assets/calculator.js"></script>\n'
    for s in extra_scripts or []:
        scripts_html += f'<script defer src="{rel_root}/assets/{esc(s)}"></script>\n'

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{esc(canonical_url)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{esc(canonical_url)}">
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%23111827'/%3E%3Ctext x='16' y='21' text-anchor='middle' font-family='monospace' font-size='14' font-weight='700' fill='%23ffffff'%3ESH%3C/text%3E%3C/svg%3E">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{rel_root}/assets/styles.css">
  {ld_html}
</head>
<body>
  <header class="site-header">
    <div class="container header-inner">
      <a class="brand" href="{rel_root}/">
        <span class="brand-mark">SH</span>
        <span>{esc(site_name)}</span>
      </a>
      <nav class="nav-links" aria-label="Main navigation">
        <a href="{rel_root}/" class="{'active' if active_nav == 'home' else ''}">Calculators</a>
        <a href="{rel_root}/llm-pricing/" class="{'active' if active_nav == 'llm' else ''}">Live LLM Pricing</a>
        <a href="{rel_root}/about/" class="{'active' if active_nav == 'about' else ''}">Methodology</a>
        <a href="https://github.com/{esc(repo)}" target="_blank" rel="noopener">GitHub</a>
        <button type="button" class="theme-btn" id="theme-toggle" aria-pressed="false">Dark Mode</button>
      </nav>
    </div>
  </header>
  <div class="disclosure-bar">
    <div class="container disclosure-inner">
      <span>{esc(disclosure)}</span>
      <a href="{rel_root}/about/#methodology">Verify methodology</a>
    </div>
  </div>
  <main class="main-content">
    {body_html}
  </main>
  <footer class="site-footer">
    <div class="container footer-grid">
      <div>
        <strong>{esc(site_name)}</strong> · Open-source self-hosting hardware &amp; TCO benchmarks.<br>
        <span>Maintained by <a href="{esc(pipeline['author']['github_url'])}" target="_blank" rel="noopener">{esc(pipeline['author']['name'])}</a> · Verified specs &amp; automated US-node probes.</span>
      </div>
      <div>
        <a href="{rel_root}/sitemap.xml">Sitemap</a> ·
        <a href="{rel_root}/llms.txt">llms.txt</a> ·
        <a href="{rel_root}/api/catalog.json">Catalog JSON</a>
      </div>
    </div>
  </footer>
  {scripts_html}
</body>
</html>
"""


def build_comparisons_list(guides: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any], str]]:
    by_slug = {g["slug"]: g for g in guides}
    seen_pairs: set[tuple[str, str]] = set()
    comparisons: list[tuple[dict[str, Any], dict[str, Any], str]] = []

    def add_pair(a_slug: str, b_slug: str, preserve_order: bool = False) -> None:
        if a_slug == b_slug or a_slug not in by_slug or b_slug not in by_slug:
            return
        canon = tuple(sorted((a_slug, b_slug)))
        if canon in seen_pairs:
            return
        seen_pairs.add(canon)
        first, second = (a_slug, b_slug) if preserve_order else canon
        comparisons.append((by_slug[first], by_slug[second], f"{first}-vs-{second}"))

    for a, b in CURATED_CROSS_COMPARISONS:
        add_pair(a, b, preserve_order=True)

    by_cat: dict[str, list[str]] = {}
    for g in guides:
        by_cat.setdefault(g["category"], []).append(g["slug"])
    for _, slugs in by_cat.items():
        slugs_sorted = sorted(slugs)
        for i in range(len(slugs_sorted)):
            for j in range(i + 1, len(slugs_sorted)):
                add_pair(slugs_sorted[i], slugs_sorted[j], preserve_order=False)

    return comparisons


def build_home_page(
    guides: list[dict[str, Any]],
    comparisons: list[tuple[dict[str, Any], dict[str, Any], str]],
    benchmarks: dict[str, Any],
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
) -> str:
    site_url = pipeline["site_url"].rstrip("/")
    categories = sorted({g["category"] for g in guides})
    cat_pills = '<button type="button" class="pill-btn active" data-cat="all">All Tools</button>' + "".join(
        f'<button type="button" class="pill-btn" data-cat="{esc(c)}">{esc(c)}</button>' for c in categories
    )

    cards_html = ""
    catalog_for_js = []
    for g in guides:
        hp = g["hardware_profile"]
        match = find_cheapest_match(hp, affiliates)
        est_price = f"${match[1]['monthly_usd']:.2f}/mo" if match else "Custom"
        gpu_badge = (
            '<span class="badge badge-gpu">GPU Recommended</span>'
            if hp.get("requires_gpu")
            else '<span class="badge">CPU / VPS Ready</span>'
        )
        search_blob = f"{g['slug']} {g['title']} {g['category']} {g['summary']} {g['repo_full_name']}"
        cards_html += f"""
        <article class="tool-card" data-slug="{esc(g['slug'])}" data-category="{esc(g['category'])}" data-search="{esc(search_blob)}">
          <div>
            <div class="tool-card-top">
              <span class="badge badge-accent">{esc(g['category'])}</span>
              {gpu_badge}
            </div>
            <h3><a href="./tools/{esc(g['slug'])}/">{esc(g['slug'])}</a></h3>
            <p>{esc(g['summary'])}</p>
          </div>
          <div>
            <div class="spec-row tabular">
              <div class="spec-cell"><span>Min RAM</span><strong>{hp['base_ram_gb']} GB</strong></div>
              <div class="spec-cell"><span>Base CPU</span><strong>{hp['base_vcpu']} vCPU</strong></div>
              <div class="spec-cell"><span>Entry Host</span><strong>{esc(est_price)}</strong></div>
            </div>
            <div class="card-actions" style="margin-top:12px">
              <label class="stack-check-label">
                <input type="checkbox" class="stack-checkbox" data-slug="{esc(g['slug'])}"> Add to Stack
              </label>
              <a class="btn btn-secondary" href="./tools/{esc(g['slug'])}/">Calculator &rarr;</a>
            </div>
          </div>
        </article>
        """
        catalog_for_js.append({
            "slug": g["slug"],
            "title": g["title"],
            "category": g["category"],
            "hardware_profile": hp,
        })

    comp_rows = ""
    for a, b, cslug in comparisons:
        comp_rows += (
            f'<tr>'
            f'<td><a href="./comparisons/{esc(cslug)}/"><strong>{esc(a["slug"])} vs {esc(b["slug"])}</strong></a></td>'
            f'<td>{esc(a["category"]) if a["category"] == b["category"] else esc(a["category"] + " / " + b["category"])}</td>'
            f'<td class="tabular">{a["hardware_profile"]["base_ram_gb"]} GB vs {b["hardware_profile"]["base_ram_gb"]} GB</td>'
            f'<td class="tabular">{"GPU" if a["hardware_profile"]["requires_gpu"] else "CPU"} vs {"GPU" if b["hardware_profile"]["requires_gpu"] else "CPU"}</td>'
            f'<td><a href="./comparisons/{esc(cslug)}/">Compare Matrix &rarr;</a></td>'
            f'</tr>'
        )

    embedded_data = safe_json_for_script({
        "tools": catalog_for_js,
        "providers": affiliates.get("providers", []),
    })

    body_html = f"""
    <section class="hero">
      <div class="container">
        <div class="hero-eyebrow">Open-Source Self-Hosting Engineering Benchmarks</div>
        <h1>Hardware Sizing, VRAM &amp; TCO Calculators for AI Stacks</h1>
        <p class="hero-lead">
          Deterministic Docker Compose templates, container RAM breakdowns, GPU VRAM sizing, and daily US-probe LLM API pricing—verified directly against upstream Dockerfiles and dependency manifests.
        </p>
        <div class="meta-strip tabular">
          <div class="meta-chip"><strong>{len(guides)}</strong> Verified Tool Profiles</div>
          <div class="meta-chip"><strong>{len(comparisons)}</strong> Head-to-Head Matrices</div>
          <div class="meta-chip"><strong>{benchmarks.get('model_count', 0)}</strong> Live LLM Benchmarks</div>
          <div class="meta-chip">Last Probe: <strong>{esc(str(benchmarks.get('updated_at', ''))[:10])}</strong></div>
        </div>
      </div>
    </section>

    <div class="container">
      <section class="stack-panel" aria-labelledby="stack-heading">
        <div class="section-head" style="margin-bottom:10px">
          <h2 id="stack-heading">Multi-Tool Stack Sizer</h2>
          <div>
            <label for="stack-users" style="font-size:0.84rem;color:var(--ink-muted);margin-right:6px">Target Team:</label>
            <select id="stack-users">
              <option value="10" selected>10 concurrent users</option>
              <option value="50">50 concurrent users</option>
              <option value="100">100 concurrent users</option>
            </select>
          </div>
        </div>
        <div id="stack-summary-output"></div>
      </section>

      <section class="section-block" aria-labelledby="catalog-heading">
        <div class="section-head">
          <h2 id="catalog-heading">Self-Hosted AI &amp; Automation Calculators</h2>
          <a href="./llm-pricing/">Open Live LLM Cost Matrix &rarr;</a>
        </div>
        <div class="filter-bar">
          <input type="search" id="catalog-search" class="search-input" placeholder="Search tools (e.g. n8n, dify, vllm, mcp, postgres)...">
          <div class="filter-pills">{cat_pills}</div>
        </div>
        <div class="catalog-grid">
          {cards_html}
        </div>
      </section>

      <section class="section-block" aria-labelledby="compare-heading">
        <div class="section-head">
          <h2 id="compare-heading">Head-to-Head Infrastructure Comparisons</h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Comparison</th>
                <th>Domain</th>
                <th>Idle RAM Floor</th>
                <th>Compute Tier</th>
                <th>Matrix</th>
              </tr>
            </thead>
            <tbody>{comp_rows}</tbody>
          </table>
        </div>
      </section>
    </div>
    <script id="catalog-stack-data" type="application/json">{embedded_data}</script>
    """

    ld_org = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": pipeline["site_name"],
        "url": f"{site_url}/",
        "description": pipeline["site_tagline"],
    }
    return render_page_shell(
        title=f"{pipeline['site_name']} — Self-Hosting Hardware, VRAM & LLM TCO Calculators",
        description="Interactive hardware sizing calculators, VRAM estimators, Docker Compose templates, and daily US-probe LLM API cost comparisons for self-hosted AI tools.",
        canonical_url=f"{site_url}/",
        rel_root=".",
        active_nav="home",
        pipeline=pipeline,
        affiliates=affiliates,
        body_html=body_html,
        extra_scripts=["stack_builder.js"],
        json_ld_blocks=[ld_org],
    )


def build_tool_page(
    guide: dict[str, Any],
    all_guides: list[dict[str, Any]],
    comparisons: list[tuple[dict[str, Any], dict[str, Any], str]],
    benchmarks: dict[str, Any],
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
) -> str:
    site_url = pipeline["site_url"].rstrip("/")
    slug = guide["slug"]
    hp = guide["hardware_profile"]
    dc = guide["docker_compose_template"]
    canon_url = f"{site_url}/tools/{slug}/"

    models = benchmarks.get("models", [])
    bench_model = models[0] if models else {"name": "DeepSeek V4.1 Flash", "blended_per_1m_usd": 0.08}

    calc_payload = safe_json_for_script({
        "hardware_profile": hp,
        "docker_compose_template": dc,
        "providers": affiliates.get("providers", []),
        "benchmark_model": bench_model,
    })

    env_rows = "".join(
        f"<tr><td><code>{esc(ev['name'])}</code></td><td><code>{esc(ev.get('default', ''))}</code></td>"
        f"<td>{'Required' if ev.get('required') else 'Optional'}</td><td>{esc(ev['description'])}</td></tr>"
        for ev in dc.get("env_vars", [])
    )

    steps_html = "".join(
        f"""
        <div class="card" style="margin-bottom:12px">
          <h3 style="margin:0 0 6px;font-size:1rem">{esc(st['step_title'])}</h3>
          <p style="margin:0 0 8px;color:var(--ink-muted)">{esc(st.get('description', ''))}</p>
          <pre class="code-plain">{esc(st['commands'])}</pre>
        </div>
        """
        for st in guide.get("deployment_steps", [])
    )

    trouble_html = "".join(
        f"""
        <div class="trouble-item">
          <div class="trouble-sig">{esc(tr['error_signature'])}</div>
          <p style="margin:0 0 8px;color:var(--ink-muted)"><strong>Root Cause:</strong> {esc(tr['cause'])}</p>
          <pre class="code-plain">{esc(tr['fix_commands'])}</pre>
        </div>
        """
        for tr in guide.get("troubleshooting", [])
    )

    faqs_html = "".join(
        f"""
        <details class="faq-item">
          <summary>{esc(fq['question'])}</summary>
          <p>{esc(fq['answer'])}</p>
        </details>
        """
        for fq in guide.get("faqs", [])
    )

    related_links = []
    for a, b, cslug in comparisons:
        if a["slug"] == slug or b["slug"] == slug:
            other = b if a["slug"] == slug else a
            related_links.append(
                f'<a class="btn btn-secondary" href="../../comparisons/{esc(cslug)}/">{esc(slug)} vs {esc(other["slug"])}</a>'
            )
    for g in all_guides:
        if g["slug"] != slug and g["category"] == guide["category"]:
            related_links.append(
                f'<a class="btn btn-secondary" href="../{esc(g["slug"])}/">{esc(g["slug"])} Calculator</a>'
            )
    related_html = "".join(related_links[:6]) or '<a class="btn btn-secondary" href="../../">All Tools</a>'

    author = pipeline["author"]
    body_html = f"""
    <div class="container" style="padding-top:24px">
      <div class="breadcrumb">
        <a href="../../">Home</a> / <span>{esc(guide['category'])}</span> / <strong>{esc(slug)}</strong>
      </div>

      <section style="margin-bottom:20px">
        <div class="meta-strip" style="margin-bottom:10px">
          <span class="badge badge-accent">{esc(guide['category'])}</span>
          <span class="badge">{esc(guide['verified_version'])}</span>
          <span class="badge tabular">{int(guide.get('stars_snapshot', 0)):,} GitHub Stars</span>
          <span class="badge">{esc(guide.get('license', 'OSS'))}</span>
          <span class="badge">Updated {esc(guide['updated_at'])}</span>
        </div>
        <h1 style="margin:0 0 8px;font-size:clamp(1.6rem,3vw,2.2rem);line-height:1.2">{esc(guide['title'])}</h1>
        <p style="margin:0 0 12px;color:var(--ink-muted);max-width:820px">{esc(guide['summary'])}</p>
        <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:0.86rem">
          <a href="{esc(guide['repo_url'])}" target="_blank" rel="noopener">Source Repository ({esc(guide['repo_full_name'])}) &nearr;</a>
          <a href="#compose-configurator">Jump to Docker Compose Generator &darr;</a>
        </div>
      </section>

      <section class="verdict-box" aria-labelledby="verdict-heading">
        <h2 id="verdict-heading">Engineering Sizing Verdict</h2>
        <p>{esc(guide['verdict_150w'])}</p>
      </section>

      <section class="section-block" aria-labelledby="calc-heading">
        <div class="section-head">
          <h2 id="calc-heading">Interactive Hardware, VRAM &amp; Monthly TCO Calculator</h2>
        </div>
        <div class="two-col">
          <div class="card">
            <div class="control-group">
              <div class="control-label">
                <label for="calc-users">Concurrent Users / Active Workers</label>
                <span class="control-value tabular" id="val-users">10 users</span>
              </div>
              <input type="range" id="calc-users" min="1" max="500" step="1" value="10">
            </div>

            <div class="control-group">
              <div class="control-label"><span>Inference Execution Mode</span></div>
              <div class="segmented" role="group" aria-label="Inference mode">
                <button type="button" class="seg-btn" data-tier="cloud">Cloud API<br><small>0 GB VRAM</small></button>
                <button type="button" class="seg-btn" data-tier="7b_q4">Local 7B Q4<br><small>{hp['gpu_vram_tiers']['7b_q4']} GB VRAM</small></button>
                <button type="button" class="seg-btn" data-tier="14b_q4">Local 14B Q4<br><small>{hp['gpu_vram_tiers']['14b_q4']} GB VRAM</small></button>
                <button type="button" class="seg-btn" data-tier="32b_q4">Local 32B Q4<br><small>{hp['gpu_vram_tiers']['32b_q4']} GB VRAM</small></button>
                <button type="button" class="seg-btn" data-tier="70b_q4">Local 70B Q4<br><small>{hp['gpu_vram_tiers']['70b_q4']} GB VRAM</small></button>
              </div>
            </div>

            <div class="control-group">
              <div class="control-label">
                <label for="calc-tokens">Daily AI Token Throughput</label>
                <span class="control-value tabular" id="val-tokens">2.0M / day</span>
              </div>
              <input type="range" id="calc-tokens" min="0.2" max="50" step="0.2" value="2.0">
            </div>

            <div class="control-group" style="margin-bottom:0">
              <div class="control-label"><label for="calc-retention">Logs, Artifacts &amp; Vector Retention</label></div>
              <select id="calc-retention" style="width:100%">
                <option value="1.0" selected>7-Day Rolling Retention (1.0x disk)</option>
                <option value="1.5">30-Day Standard Retention (1.5x disk)</option>
                <option value="2.5">90-Day Audit Retention (2.5x disk)</option>
              </select>
            </div>
          </div>

          <div class="card">
            <div class="kpi-grid">
              <div class="kpi-box"><div class="kpi-label">Recommended RAM</div><div class="kpi-val tabular" id="kpi-ram">-</div></div>
              <div class="kpi-box"><div class="kpi-label">Recommended CPU</div><div class="kpi-val tabular" id="kpi-vcpu">-</div></div>
              <div class="kpi-box"><div class="kpi-label">NVMe Disk Floor</div><div class="kpi-val tabular" id="kpi-disk">-</div></div>
              <div class="kpi-box"><div class="kpi-label">GPU VRAM Floor</div><div class="kpi-val tabular" id="kpi-vram">-</div></div>
            </div>

            <div>
              <div style="font-size:0.82rem;font-weight:700;margin-bottom:4px">Container RAM Allocation Breakdown</div>
              <div class="ram-bar">
                <div class="seg-app" id="bar-app" style="width:40%"></div>
                <div class="seg-db" id="bar-db" style="width:25%"></div>
                <div class="seg-vec" id="bar-vec" style="width:15%"></div>
                <div class="seg-os" id="bar-os" style="width:20%"></div>
              </div>
              <div class="ram-legend tabular" id="ram-legend-values"></div>
            </div>

            <div class="tco-banner" id="tco-summary"></div>
          </div>
        </div>

        <div class="card" style="margin-top:16px">
          <h3 style="margin:0 0 10px;font-size:1.05rem">Cheapest Matching Cloud Hardware Specifications</h3>
          <div class="plan-list" id="recommended-plans"></div>
        </div>
      </section>

      <section class="section-block" id="compose-configurator" aria-labelledby="compose-heading">
        <div class="section-head">
          <h2 id="compose-heading">Production Docker Compose Generator</h2>
        </div>
        <div class="code-toolbar">
          <div class="code-options">
            <label>Host Port: <input type="number" id="compose-port" min="1" max="65535" value="{int(dc['default_port'])}" style="width:88px"></label>
            <label><input type="checkbox" id="compose-limits" checked> Enforce Computed Memory Cap</label>
            <label><input type="checkbox" id="compose-caddy"> Append Caddy TLS Proxy</label>
          </div>
          <div style="display:flex;gap:8px">
            <button type="button" class="btn btn-secondary" id="btn-copy-compose">Copy YAML</button>
            <button type="button" class="btn btn-primary" id="btn-download-compose">Download docker-compose.yml</button>
          </div>
        </div>
        <pre class="code-block" id="compose-preview"></pre>

        <div class="two-col" style="margin-top:16px">
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>Env Variable</th><th>Default</th><th>Req</th><th>Purpose</th></tr>
              </thead>
              <tbody>{env_rows}</tbody>
            </table>
          </div>
          <div class="card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
              <strong>Companion Caddyfile (Automatic HTTPS)</strong>
              <button type="button" class="btn btn-secondary" id="btn-copy-caddy">Copy Caddyfile</button>
            </div>
            <pre class="code-plain" id="caddyfile-preview">{esc(dc['reverse_proxy_caddyfile'])}</pre>
          </div>
        </div>
      </section>

      <section class="section-block" aria-labelledby="steps-heading">
        <div class="section-head"><h2 id="steps-heading">Step-by-Step Deployment &amp; Verification</h2></div>
        {steps_html}
      </section>

      <section class="section-block" aria-labelledby="arch-heading">
        <div class="section-head"><h2 id="arch-heading">Architecture &amp; Memory Spike Notes</h2></div>
        <div class="card"><p style="margin:0;white-space:pre-line">{esc(guide['architecture_notes'])}</p></div>
      </section>

      <section class="section-block" aria-labelledby="trouble-heading">
        <div class="section-head"><h2 id="trouble-heading">Verified Error Signatures &amp; Fixes</h2></div>
        {trouble_html}
      </section>

      <section class="section-block" aria-labelledby="faq-heading">
        <div class="section-head"><h2 id="faq-heading">Frequently Asked Questions</h2></div>
        {faqs_html}
      </section>

      <section class="section-block">
        <div class="card" style="display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap">
          <div>
            <strong>Maintained by <a href="{esc(author['github_url'])}" target="_blank" rel="noopener">{esc(author['name'])}</a></strong> ({esc(author['role'])})<br>
            <span style="font-size:0.86rem;color:var(--ink-muted)">{esc(author['bio'])}</span>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">{related_html}</div>
        </div>
      </section>
    </div>
    <script id="tool-calculator-data" type="application/json">{calc_payload}</script>
    """

    ld_app = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": slug,
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "Linux, Docker",
        "url": canon_url,
        "description": guide["summary"],
        "softwareVersion": guide["verified_version"],
    }
    ld_faq = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": f["question"], "acceptedAnswer": {"@type": "Answer", "text": f["answer"]}}
            for f in guide.get("faqs", [])
        ],
    }
    ld_crumb = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{site_url}/"},
            {"@type": "ListItem", "position": 2, "name": slug, "item": canon_url},
        ],
    }

    return render_page_shell(
        title=f"{guide['title']} | {pipeline['site_name']}",
        description=guide["summary"],
        canonical_url=canon_url,
        rel_root="../..",
        active_nav="home",
        pipeline=pipeline,
        affiliates=affiliates,
        body_html=body_html,
        json_ld_blocks=[ld_app, ld_faq, ld_crumb],
    )


def build_comparison_page(
    a: dict[str, Any],
    b: dict[str, Any],
    cslug: str,
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
) -> str:
    site_url = pipeline["site_url"].rstrip("/")
    canon_url = f"{site_url}/comparisons/{cslug}/"
    hp_a, hp_b = a["hardware_profile"], b["hardware_profile"]
    match_a = find_cheapest_match(hp_a, affiliates)
    match_b = find_cheapest_match(hp_b, affiliates)

    peak50_a = round(hp_a["base_ram_gb"] + 4 * hp_a["per_10_users_ram_gb"], 1)
    peak50_b = round(hp_b["base_ram_gb"] + 4 * hp_b["per_10_users_ram_gb"], 1)
    cost_a = f"${match_a[1]['monthly_usd']:.2f}/mo ({match_a[1]['name']})" if match_a else "Custom"
    cost_b = f"${match_b[1]['monthly_usd']:.2f}/mo ({match_b[1]['name']})" if match_b else "Custom"

    lighter = a["slug"] if hp_a["base_ram_gb"] <= hp_b["base_ram_gb"] else b["slug"]
    verdict = (
        f"For lean single-VPS deployments, {lighter} demands less baseline memory "
        f"({min(hp_a['base_ram_gb'], hp_b['base_ram_gb'])} GB RAM vs {max(hp_a['base_ram_gb'], hp_b['base_ram_gb'])} GB RAM). "
        f"Choose {a['slug']} when you prioritize {a['category'].lower()} workflows with ~{hp_a['base_disk_gb']} GB storage; "
        f"choose {b['slug']} when your stack leans toward {b['category'].lower()} workloads."
    )

    body_html = f"""
    <div class="container" style="padding-top:24px">
      <div class="breadcrumb">
        <a href="../../">Home</a> / <span>Comparisons</span> / <strong>{esc(a['slug'])} vs {esc(b['slug'])}</strong>
      </div>
      <h1 style="margin:0 0 10px;font-size:clamp(1.6rem,3vw,2.2rem)">{esc(a['slug'])} vs {esc(b['slug'])}: Self-Hosting Hardware &amp; Cost Matrix (2026)</h1>
      <p style="margin:0 0 20px;color:var(--ink-muted)">Side-by-side infrastructure comparison covering idle RAM floor, 50-user peak RAM, GPU VRAM needs, and lowest monthly hosting TCO.</p>

      <div class="verdict-box" style="margin-bottom:24px">
        <h2>Quick Hardware Verdict</h2>
        <p>{esc(verdict)}</p>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Metric</th>
              <th><a href="../../tools/{esc(a['slug'])}/">{esc(a['slug'])}</a></th>
              <th><a href="../../tools/{esc(b['slug'])}/">{esc(b['slug'])}</a></th>
            </tr>
          </thead>
          <tbody class="tabular">
            <tr><td>Primary Domain</td><td>{esc(a['category'])}</td><td>{esc(b['category'])}</td></tr>
            <tr><td>GitHub Repository</td><td>{esc(a['repo_full_name'])} ({int(a['stars_snapshot']):,} stars)</td><td>{esc(b['repo_full_name'])} ({int(b['stars_snapshot']):,} stars)</td></tr>
            <tr><td>Idle RAM Floor (10 users)</td><td><strong>{hp_a['base_ram_gb']} GB</strong></td><td><strong>{hp_b['base_ram_gb']} GB</strong></td></tr>
            <tr><td>Estimated Peak RAM (50 users)</td><td><strong>{peak50_a} GB</strong></td><td><strong>{peak50_b} GB</strong></td></tr>
            <tr><td>Baseline vCPU / NVMe Disk</td><td>{hp_a['base_vcpu']} vCPU / {hp_a['base_disk_gb']} GB</td><td>{hp_b['base_vcpu']} vCPU / {hp_b['base_disk_gb']} GB</td></tr>
            <tr><td>GPU Required</td><td>{'Yes (' + str(hp_a['gpu_vram_tiers']['7b_q4']) + '+ GB VRAM)' if hp_a['requires_gpu'] else 'No (Optional)'}</td><td>{'Yes (' + str(hp_b['gpu_vram_tiers']['7b_q4']) + '+ GB VRAM)' if hp_b['requires_gpu'] else 'No (Optional)'}</td></tr>
            <tr><td>Entry Monthly Server Cost</td><td>{esc(cost_a)}</td><td>{esc(cost_b)}</td></tr>
            <tr><td>Managed SaaS Equivalent</td><td>${hp_a['saas_cloud_equivalent_usd_mo']:.0f}/mo</td><td>${hp_b['saas_cloud_equivalent_usd_mo']:.0f}/mo</td></tr>
            <tr><td>License</td><td>{esc(a['license'])}</td><td>{esc(b['license'])}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="two-col" style="margin-top:24px">
        <div class="card">
          <h2 style="margin-top:0">{esc(a['slug'])} Sizing Summary</h2>
          <p style="color:var(--ink-muted)">{esc(a['verdict_150w'])}</p>
          <a class="btn btn-primary" href="../../tools/{esc(a['slug'])}/">Open {esc(a['slug'])} Calculator &rarr;</a>
        </div>
        <div class="card">
          <h2 style="margin-top:0">{esc(b['slug'])} Sizing Summary</h2>
          <p style="color:var(--ink-muted)">{esc(b['verdict_150w'])}</p>
          <a class="btn btn-primary" href="../../tools/{esc(b['slug'])}/">Open {esc(b['slug'])} Calculator &rarr;</a>
        </div>
      </div>
    </div>
    """

    ld_crumb = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{site_url}/"},
            {"@type": "ListItem", "position": 2, "name": f"{a['slug']} vs {b['slug']}", "item": canon_url},
        ],
    }

    return render_page_shell(
        title=f"{a['slug']} vs {b['slug']} Hardware, RAM & Cost Comparison | {pipeline['site_name']}",
        description=f"Compare self-hosting RAM, GPU VRAM, CPU, and monthly VPS costs between {a['slug']} and {b['slug']}.",
        canonical_url=canon_url,
        rel_root="../..",
        active_nav="home",
        pipeline=pipeline,
        affiliates=affiliates,
        body_html=body_html,
        json_ld_blocks=[ld_crumb],
    )


def build_llm_pricing_page(
    benchmarks: dict[str, Any],
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
) -> str:
    site_url = pipeline["site_url"].rstrip("/")
    canon_url = f"{site_url}/llm-pricing/"
    probe_rows = "".join(
        f"<tr>"
        f"<td><strong>{esc(p['provider'])}</strong></td>"
        f"<td><code>{esc(p['endpoint'])}</code></td>"
        f"<td>{esc(p['region_hint'])}</td>"
        f"<td class='tabular'>HTTP {esc(p['http_status'])} ({'Up' if p.get('reachable') else 'Timeout'})</td>"
        f"<td class='tabular'><strong>{p['us_probe_latency_ms']} ms</strong></td>"
        f"</tr>"
        for p in benchmarks.get("provider_probes", [])
    )

    body_html = f"""
    <div class="container" style="padding-top:24px">
      <div class="breadcrumb"><a href="../">Home</a> / <strong>Live LLM API Pricing &amp; Latency</strong></div>
      <h1 style="margin:0 0 10px;font-size:clamp(1.6rem,3vw,2.2rem)">Live LLM API Cost &amp; Self-Hosted GPU Break-Even Calculator</h1>
      <p style="margin:0 0 20px;color:var(--ink-muted)">
        Pricing pulled daily from OpenRouter public model registry alongside live US-runner TLS/HTTP edge latency probes. Updated <strong>{esc(benchmarks.get('updated_at', ''))}</strong>.
      </p>

      <section class="card" style="margin-bottom:24px">
        <div class="two-col">
          <div>
            <div class="control-group">
              <div class="control-label"><label for="llm-reqs">Daily API Requests</label><span class="control-value tabular" id="val-llm-reqs">2,000 req/day</span></div>
              <input type="range" id="llm-reqs" min="100" max="50000" step="100" value="2000">
            </div>
            <div class="control-group">
              <div class="control-label"><label for="llm-in-tok">Avg Prompt Input Tokens / Req</label><span class="control-value tabular" id="val-llm-in">2,500 tokens</span></div>
              <input type="range" id="llm-in-tok" min="500" max="32000" step="250" value="2500">
            </div>
            <div class="control-group" style="margin-bottom:0">
              <div class="control-label"><label for="llm-out-tok">Avg Completion Output Tokens / Req</label><span class="control-value tabular" id="val-llm-out">600 tokens</span></div>
              <input type="range" id="llm-out-tok" min="150" max="8000" step="50" value="600">
            </div>
          </div>
          <div>
            <div style="font-weight:700;margin-bottom:8px">Filter Model Weights</div>
            <div class="filter-pills" style="margin-bottom:14px">
              <button type="button" class="pill-btn active" data-llm-filter="all">All Models</button>
              <button type="button" class="pill-btn" data-llm-filter="open">Open-Weight Only</button>
              <button type="button" class="pill-btn" data-llm-filter="closed">Proprietary Frontier</button>
            </div>
            <div class="tco-banner" id="gpu-breakeven-box"></div>
          </div>
        </div>
      </section>

      <section class="section-block">
        <div class="section-head"><h2>Monthly Token Spend Comparison ({benchmarks.get('model_count', 0)} Models)</h2></div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Model</th>
                <th>Type</th>
                <th>Context</th>
                <th>Input / 1M</th>
                <th>Output / 1M</th>
                <th>Est. Monthly Bill</th>
              </tr>
            </thead>
            <tbody id="llm-cost-tbody"></tbody>
          </table>
        </div>
      </section>

      <section class="section-block">
        <div class="section-head"><h2>US Runner API Endpoint Edge Probes</h2></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Provider</th><th>Probed Endpoint</th><th>Region Hint</th><th>Status</th><th>Measured RTT</th></tr></thead>
            <tbody>{probe_rows}</tbody>
          </table>
        </div>
      </section>
    </div>
    <script id="llm-pricing-data" type="application/json">{safe_json_for_script(benchmarks)}</script>
    """

    return render_page_shell(
        title=f"Live LLM API Pricing & GPU Break-Even Calculator | {pipeline['site_name']}",
        description="Compare live per-million token API pricing across DeepSeek, Claude, OpenAI, Gemini, Qwen, and Llama against dedicated self-hosted GPU costs.",
        canonical_url=canon_url,
        rel_root="..",
        active_nav="llm",
        pipeline=pipeline,
        affiliates=affiliates,
        body_html=body_html,
    )


def build_about_page(pipeline: dict[str, Any], affiliates: dict[str, Any]) -> str:
    site_url = pipeline["site_url"].rstrip("/")
    canon_url = f"{site_url}/about/"
    author = pipeline["author"]
    body_html = f"""
    <div class="container" style="padding-top:24px;max-width:860px">
      <div class="breadcrumb"><a href="../">Home</a> / <strong>Methodology &amp; Verification</strong></div>
      <h1 style="margin:0 0 12px">Sizing Methodology &amp; Open Benchmark Standards</h1>

      <div class="card" style="margin-bottom:18px" id="methodology">
        <h2 style="margin-top:0">1. How Hardware Requirements Are Calculated</h2>
        <p>Every tool profile is derived directly from upstream <code>Dockerfile</code>, <code>docker-compose.yml</code>, and runtime dependency manifests rather than marketing minimums:</p>
        <ul>
          <li><strong>Baseline RAM Floor:</strong> Sum of primary runtime process + bundled stateful dependencies (Postgres, Redis, Qdrant/Weaviate) + 0.3–0.6 GB Linux OS/Docker headroom.</li>
          <li><strong>Concurrency Scaling:</strong> Multi-user workloads add linear worker/connection-pool memory per 10 concurrent users (<code>per_10_users_ram_gb</code>).</li>
          <li><strong>Quantized GPU VRAM Tiers:</strong> Q4_K_M / AWQ weights (~0.6 GB per billion parameters) plus 20–35% KV-cache headroom for 8K–32K context windows.</li>
        </ul>
      </div>

      <div class="card" style="margin-bottom:18px">
        <h2 style="margin-top:0">2. Maintainer &amp; Automated Verification</h2>
        <p>Maintained by <a href="{esc(author['github_url'])}" target="_blank" rel="noopener"><strong>{esc(author['name'])}</strong></a> ({esc(author['role'])}). {esc(author['bio'])}</p>
        <p>Every JSON specification passes strict automated validation (YAML structure check, numeric range guards, concrete error signatures, and dead-link validation) in GitHub Actions prior to static deployment.</p>
      </div>

      <div class="card">
        <h2 style="margin-top:0">3. Affiliate &amp; Editorial Independence Disclosure</h2>
        <p>{esc(affiliates.get('disclosure', ''))}</p>
        <p>Hardware recommendations are sorted strictly by lowest monthly cost meeting the calculated RAM/vCPU/VRAM floor.</p>
      </div>
    </div>
    """
    return render_page_shell(
        title=f"Methodology, Maintainer & Disclosure | {pipeline['site_name']}",
        description="How SelfHostCalc calculates Docker RAM, GPU VRAM tiers, and monthly LLM TCO break-even points.",
        canonical_url=canon_url,
        rel_root="..",
        active_nav="about",
        pipeline=pipeline,
        affiliates=affiliates,
        body_html=body_html,
    )


def update_readme(
    guides: list[dict[str, Any]],
    comparisons: list[tuple[dict[str, Any], dict[str, Any], str]],
    benchmarks: dict[str, Any],
    pipeline: dict[str, Any],
    affiliates: dict[str, Any],
) -> bool:
    site_url = pipeline["site_url"].rstrip("/")
    rows = []
    for g in guides:
        hp = g["hardware_profile"]
        match = find_cheapest_match(hp, affiliates)
        est = f"${match[1]['monthly_usd']:.2f}/mo ({match[1]['name']})" if match else "Custom"
        gpu = f"Yes ({hp['gpu_vram_tiers']['7b_q4']}GB+)" if hp["requires_gpu"] else "Optional"
        rows.append(
            f"| [`{g['slug']}`]({site_url}/tools/{g['slug']}/) | {g['category']} | "
            f"{hp['base_ram_gb']} GB | {hp['base_vcpu']} vCPU | {gpu} | {est} | "
            f"[Open Calculator]({site_url}/tools/{g['slug']}/) |"
        )
    comp_links = "\n".join(
        f"- [{a['slug']} vs {b['slug']}]({site_url}/comparisons/{cslug}/) — RAM, GPU & TCO Matrix"
        for a, b, cslug in comparisons[:12]
    )

    top_models = benchmarks.get("models", [])[:6]
    model_rows = "\n".join(
        f"| `{m['id']}` | ${m['input_per_1m_usd']:.3f} | ${m['output_per_1m_usd']:.3f} | {m['context_length']:,} |"
        for m in top_models
    )

    readme_txt = f"""# {pipeline['site_name']} — Open-Source AI Self-Hosting Hardware & VRAM Benchmarks

> **Live Interactive Calculators & Docker Compose Generator:** [{site_url}/]({site_url}/)  
> **Live LLM API Cost & Latency Matrix:** [{site_url}/llm-pricing/]({site_url}/llm-pricing/)

Automated daily benchmarks sizing real-world **RAM, vCPU, NVMe storage, and GPU VRAM** for self-hosted AI Agents, MCP Servers, Workflow Engines, RAG Databases, and Local LLM Runners — paired with hardened `docker-compose.yml` generators and daily US-node API pricing probes.

---

## Verified Self-Hosting Sizing Matrix ({len(guides)} Tools)

| Tool Calculator | Category | Min RAM | Base CPU | GPU Needed | Cheapest Matched Host | Interactive Tool |
| :--- | :--- | ---: | ---: | :--- | :--- | :--- |
{chr(10).join(rows)}

## Head-to-Head Comparisons

{comp_links}

## Latest Daily LLM API Benchmark Snapshot (`{str(benchmarks.get('updated_at', ''))[:10]}`)

| Model ID | Input / 1M Tokens | Output / 1M Tokens | Context Window |
| :--- | ---: | ---: | ---: |
{model_rows}

---

## Automated Architecture

1. **Daily Upstream Collector (`scripts/collect_queue.py`)**: Queries OpenRouter pricing + US API edge latencies and inspects trending self-hosted AI repositories (`Dockerfile`, `docker-compose.yml`, dependency manifests).
2. **Strict Schema & Content Gate (`scripts/validate_and_build.py`)**: Enforces numeric sizing coherence, valid YAML compose templates, verified troubleshooting signatures, and zero-placeholder editorial quality before publishing.
3. **Static Output & AI Search Indexing**: Generates zero-backend interactive HTML calculators, `sitemap.xml`, `llms.txt`, and submits IndexNow updates automatically.
"""
    old = README_PATH.read_text(encoding="utf-8") if README_PATH.exists() else ""
    if old == readme_txt:
        return False
    README_PATH.write_text(readme_txt, encoding="utf-8")
    return True


def ping_indexnow(urls: list[str], pipeline: dict[str, Any]) -> None:
    site_url = pipeline["site_url"].rstrip("/")
    key = pipeline["indexnow_key"]
    host = urllib.request.urlparse(site_url).netloc
    payload = {
        "host": host,
        "key": key,
        "keyLocation": f"{site_url}/{key}.txt",
        "urlList": urls[:500],
    }
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "SelfHostCalc-IndexNow/1.0"},
        method="POST",
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
            print(f"IndexNow submitted ({len(urls)} URLs) -> HTTP {resp.status}")
    except Exception as exc:
        print(f"[WARN] IndexNow ping skipped/failed safely: {exc}")


def build_site(strict: bool = True, sync_readme: bool = False, do_ping: bool = False) -> list[str]:
    pipeline = load_json(CONFIG_PATH)
    affiliates = load_json(AFFILIATES_PATH)
    benchmarks = load_json(BENCHMARKS_PATH, {"updated_at": "", "provider_probes": [], "model_count": 0, "models": []})

    guide_files = sorted(GUIDES_DIR.glob("*.json"))
    if not guide_files:
        raise RuntimeError("No guide JSON files found in data/guides/.")

    guides: list[dict[str, Any]] = []
    all_errors: list[str] = []
    for gf in guide_files:
        data = load_json(gf)
        errs = validate_guide_dict(data)
        if errs:
            all_errors.extend([f"{gf.name}: {e}" for e in errs])
        else:
            guides.append(data)

    if strict and all_errors:
        raise RuntimeError("Strict validation failed:\n" + "\n".join(all_errors))

    guides.sort(key=lambda g: int(g.get("stars_snapshot", 0)), reverse=True)
    comparisons = build_comparisons_list(guides)

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "assets").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "api").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "scripts").mkdir(parents=True, exist_ok=True)

    for asset_name in ("styles.css", "calculator.js", "stack_builder.js"):
        shutil.copy2(ASSETS_SRC_DIR / asset_name, DIST_DIR / "assets" / asset_name)

    shutil.copy2(SCRIPTS_DIR / "wb_cloud_helper.py", DIST_DIR / "scripts" / "wb_cloud_helper.py")
    if QUEUE_PATH.exists():
        shutil.copy2(QUEUE_PATH, DIST_DIR / "api" / "today.json")
    if BENCHMARKS_PATH.exists():
        shutil.copy2(BENCHMARKS_PATH, DIST_DIR / "api" / "live_models.json")

    catalog_summary = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "tool_count": len(guides),
        "comparison_count": len(comparisons),
        "tools": [
            {
                "slug": g["slug"],
                "title": g["title"],
                "category": g["category"],
                "updated_at": g["updated_at"],
                "base_ram_gb": g["hardware_profile"]["base_ram_gb"],
                "requires_gpu": g["hardware_profile"]["requires_gpu"],
                "url": f"{pipeline['site_url'].rstrip('/')}/tools/{g['slug']}/",
            }
            for g in guides
        ],
    }
    (DIST_DIR / "api" / "catalog.json").write_text(json.dumps(catalog_summary, indent=2) + "\n", encoding="utf-8")

    # Render HTML pages
    (DIST_DIR / "index.html").write_text(
        build_home_page(guides, comparisons, benchmarks, pipeline, affiliates),
        encoding="utf-8",
    )
    (DIST_DIR / "llm-pricing").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "llm-pricing" / "index.html").write_text(
        build_llm_pricing_page(benchmarks, pipeline, affiliates),
        encoding="utf-8",
    )
    (DIST_DIR / "about").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "about" / "index.html").write_text(
        build_about_page(pipeline, affiliates),
        encoding="utf-8",
    )

    site_url = pipeline["site_url"].rstrip("/")
    today_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    urls_with_dates: list[tuple[str, str]] = [
        (f"{site_url}/", today_iso),
        (f"{site_url}/llm-pricing/", str(benchmarks.get("updated_at", today_iso))[:10] or today_iso),
        (f"{site_url}/about/", today_iso),
    ]

    for g in guides:
        tdir = DIST_DIR / "tools" / g["slug"]
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "index.html").write_text(
            build_tool_page(g, guides, comparisons, benchmarks, pipeline, affiliates),
            encoding="utf-8",
        )
        urls_with_dates.append((f"{site_url}/tools/{g['slug']}/", g["updated_at"]))

    for a, b, cslug in comparisons:
        cdir = DIST_DIR / "comparisons" / cslug
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "index.html").write_text(
            build_comparison_page(a, b, cslug, pipeline, affiliates),
            encoding="utf-8",
        )
        urls_with_dates.append((f"{site_url}/comparisons/{cslug}/", today_iso))

    # Sitemap, robots.txt, llms.txt, IndexNow key
    sitemap_entries = "\n".join(
        f"  <url><loc>{esc(u)}</loc><lastmod>{esc(d)}</lastmod></url>" for u, d in urls_with_dates
    )
    (DIST_DIR / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{sitemap_entries}\n</urlset>\n',
        encoding="utf-8",
    )
    (DIST_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n",
        encoding="utf-8",
    )
    key = pipeline["indexnow_key"]
    (DIST_DIR / f"{key}.txt").write_text(f"{key}\n", encoding="utf-8")

    llms_lines = [
        f"# {pipeline['site_name']}",
        "",
        "> Deterministic hardware sizing calculators, VRAM estimators, Docker Compose templates, and live US-node LLM API cost comparisons for self-hosted AI tools.",
        "",
        "## Core Calculators",
        f"- [Homepage & Multi-Tool Stack Sizer]({site_url}/)",
        f"- [Live LLM API Pricing & GPU Break-Even Matrix]({site_url}/llm-pricing/)",
        f"- [Methodology & Author Attribution]({site_url}/about/)",
        "",
        "## Tool Sizing Profiles",
    ]
    for g in guides:
        hp = g["hardware_profile"]
        llms_lines.append(
            f"- [{g['slug']} ({g['category']})]({site_url}/tools/{g['slug']}/): Min {hp['base_ram_gb']}GB RAM, {hp['base_vcpu']} vCPU, {'GPU required' if hp['requires_gpu'] else 'CPU ready'}. {g['summary']}"
        )
    llms_lines.append("")
    llms_lines.append("## Head-to-Head Comparisons")
    for a, b, cslug in comparisons:
        llms_lines.append(f"- [{a['slug']} vs {b['slug']}]({site_url}/comparisons/{cslug}/)")
    (DIST_DIR / "llms.txt").write_text("\n".join(llms_lines) + "\n", encoding="utf-8")

    if sync_readme:
        changed = update_readme(guides, comparisons, benchmarks, pipeline, affiliates)
        print(f"README.md updated: {changed}")

    all_urls = [u for u, _ in urls_with_dates]
    if do_ping:
        ping_indexnow(all_urls, pipeline)

    return all_urls


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate SelfHostCalc guides and build static site.")
    parser.add_argument("--strict", action="store_true", help="Fail build on any guide validation error.")
    parser.add_argument("--update-readme", action="store_true", help="Sync root README.md benchmark table.")
    parser.add_argument("--ping-indexnow", action="store_true", help="Submit URLs to IndexNow API.")
    args = parser.parse_args()

    urls = build_site(strict=args.strict, sync_readme=args.update_readme, do_ping=args.ping_indexnow)
    print(f"Built {len(urls)} pages into {DIST_DIR}")


if __name__ == "__main__":
    main()
