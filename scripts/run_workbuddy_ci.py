#!/usr/bin/env python3
"""
Automated Headless WorkBuddy (@tencent-ai/codebuddy-code) CI Runner for SelfHostCalc.
Pure Python 3.12 standard library only.

Runs headless WorkBuddy CLI against the next unclaimed queue item, performs a 2-pass
engineering draft + SRE audit (consuming expiring WorkBuddy credits productively),
validates strictly via wb_cloud_helper.py, and publishes to GitHub via SELFHOST_PAT.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import email.message
import email.utils
import json
import os
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPTS_DIR.parent
WB_HELPER = SCRIPTS_DIR / "wb_cloud_helper.py"
STYLE_REF_GUIDE = ROOT_DIR / "data" / "guides" / "dify.json"
DEFAULT_MODEL = os.environ.get("CODEBUDDY_MODEL", "deep-model").strip() or "deep-model"

AUTH_ERROR_MARKERS = (
    "401 authentication required",
    "please use /login",
    "token expired",
    "invalid_token",
    "token is invalid or expired",
    "12153",
    "unauthorized",
)


def find_codebuddy_bin() -> str | None:
    found = shutil.which("codebuddy") or shutil.which("cbc")
    if found:
        return found
    for cand in (
        Path.home() / ".local" / "bin" / "codebuddy",
        Path("/usr/local/bin/codebuddy"),
    ):
        if cand.exists() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def resolve_workbuddy_auth_env() -> tuple[bool, dict[str, str], str]:
    auth_token = os.environ.get("CODEBUDDY_AUTH_TOKEN", "").strip()
    api_key = os.environ.get("CODEBUDDY_API_KEY", "").strip()
    inet_env = os.environ.get("CODEBUDDY_INTERNET_ENVIRONMENT", "internal").strip() or "internal"

    env = os.environ.copy()
    env["CODEBUDDY_INTERNET_ENVIRONMENT"] = inet_env
    env["CODEBUDDY_IS_SANDBOX"] = "1"
    env["CODEBUDDY_CODE_DISABLE_BACKGROUND_TASKS"] = "1"

    local_bin = str(Path.home() / ".local" / "bin")
    if local_bin not in env.get("PATH", ""):
        env["PATH"] = f"{local_bin}:{env.get('PATH', '')}"

    if auth_token:
        # Static API keys use CODEBUDDY_API_KEY; OAuth/JWT tokens use CODEBUDDY_AUTH_TOKEN + API_KEY_DISABLED=1
        if auth_token.startswith(("ck_", "pt_")):
            env["CODEBUDDY_API_KEY"] = auth_token
            env.pop("CODEBUDDY_AUTH_TOKEN", None)
            env.pop("CODEBUDDY_API_KEY_DISABLED", None)
            return True, env, "api_key_from_auth_token"
        if auth_token.lower().startswith("bearer "):
            auth_token = auth_token[7:].strip()
        env["CODEBUDDY_AUTH_TOKEN"] = auth_token
        env["CODEBUDDY_API_KEY_DISABLED"] = "1"
        env.pop("CODEBUDDY_API_KEY", None)
        return True, env, "oauth_bearer"

    if api_key:
        env["CODEBUDDY_API_KEY"] = api_key
        env.pop("CODEBUDDY_AUTH_TOKEN", None)
        env.pop("CODEBUDDY_API_KEY_DISABLED", None)
        return True, env, "api_key"

    return False, env, "none"


def resolve_github_pat() -> str:
    for key in ("GITHUB_PAT", "SELFHOST_PAT", "GH_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    for p in (
        Path.home() / ".config" / "selfhost_patrol" / "github_pat",
        Path.home() / ".config" / "selfhostcalc" / "github_pat",
    ):
        if p.exists():
            val = p.read_text(encoding="utf-8").strip()
            if val:
                return val
    return ""


def send_auth_alert_email(detail: str) -> None:
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "465").strip() or "465")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    to_addr = os.environ.get("SMTP_TO", "").strip()
    if not all((host, user, password, to_addr)):
        print("SMTP secrets not configured; skipping email alert.", file=sys.stderr)
        return

    now_utc = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    subject = "【SelfHostCalc 提醒】WorkBuddy 授权 Token 已过期，需重新一键授权"
    text_body = f"""你好，

GitHub Actions 中的 WorkBuddy 自动生成任务在 {now_utc} 检测到授权失效（WorkBuddy 网页登录授权默认有效期 28 天）。

错误摘要：
{detail[:1000]}

处理方式：
请回到 Antigravity 对话中让助手为你重新发一个 1 键登录链接，点击登录确认后即可恢复自动消费 WorkBuddy 积分与更新站点。
"""
    msg = email.message.EmailMessage()
    msg["From"] = f"SelfHostCalc Runner <{user}>"
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=user.split("@")[-1])
    msg.set_content(text_body, subtype="plain", charset="utf-8")

    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) as server:
            server.login(user, password)
            server.send_message(msg)
        print(f"AUTH_ALERT_EMAIL_SENT -> {to_addr}")
    except Exception as exc:
        print(f"Failed to send auth alert email: {exc}", file=sys.stderr)


def github_get_json(url: str, pat: str, timeout: int = 12) -> Any:
    headers = {
        "User-Agent": "SelfHostCalc-WB-Runner/1.0",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if pat:
        headers["Authorization"] = f"Bearer {pat}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def fetch_github_text_file(repo_full_name: str, file_path: str, branch: str, pat: str) -> str:
    url = f"https://api.github.com/repos/{repo_full_name}/contents/{file_path.lstrip('/')}?ref={branch}"
    try:
        obj = github_get_json(url, pat, timeout=10)
        if isinstance(obj, dict) and obj.get("encoding") == "base64" and obj.get("content"):
            raw = base64.b64decode(obj["content"]).decode("utf-8", errors="replace")
            return raw[:6500]
    except Exception:
        pass
    try:
        raw_url = f"https://raw.githubusercontent.com/{repo_full_name}/{branch}/{file_path.lstrip('/')}"
        req = urllib.request.Request(raw_url, headers={"User-Agent": "SelfHostCalc-WB-Runner/1.0"})
        with urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context()) as resp:
            return resp.read().decode("utf-8", errors="replace")[:6500]
    except Exception:
        return ""


def enrich_repo_context(task_payload: dict[str, Any], pat: str, out_path: Path) -> None:
    task = task_payload.get("task", {})
    facts = task.get("repo_facts", {})
    repo_full_name = str(facts.get("repo_full_name", "")).strip()
    branch = str(facts.get("default_branch", "main")).strip() or "main"
    root_files = [str(f) for f in facts.get("root_files", [])]

    extra: dict[str, Any] = {
        "repo_full_name": repo_full_name,
        "latest_release_or_tag": "",
        "files": {},
    }
    if not repo_full_name:
        out_path.write_text(json.dumps(extra, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return

    for endpoint in (f"repos/{repo_full_name}/releases/latest", f"repos/{repo_full_name}/tags?per_page=3"):
        try:
            data = github_get_json(f"https://api.github.com/{endpoint}", pat, timeout=8)
            if isinstance(data, dict) and data.get("tag_name"):
                extra["latest_release_or_tag"] = str(data["tag_name"])
                break
            if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("name"):
                extra["latest_release_or_tag"] = str(data[0]["name"])
                break
        except Exception:
            continue

    candidate_names = [
        "compose.release.yml",
        "compose.yaml",
        "docker-compose.yml",
        "docker-compose.yaml",
        ".env.example",
        ".env.release.example",
        "Dockerfile",
        "README.en.md",
        "README.md",
    ]
    chosen: list[str] = []
    root_set = set(root_files)
    for name in candidate_names:
        if name in root_set and name not in chosen:
            chosen.append(name)
    for fname in root_files:
        low = fname.lower()
        if any(k in low for k in ("compose", "docker", ".env")) and fname not in chosen:
            chosen.append(fname)

    for fname in chosen[:6]:
        content = fetch_github_text_file(repo_full_name, fname, branch, pat)
        if content.strip():
            extra["files"][fname] = content

    out_path.write_text(json.dumps(extra, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def looks_like_auth_error(text: str) -> bool:
    low = text.lower()
    return any(m in low for m in AUTH_ERROR_MARKERS)


def extract_result_envelope(parsed: Any) -> dict[str, Any] | None:
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        for item in reversed(parsed):
            if isinstance(item, dict) and item.get("type") == "result":
                return item
        for item in reversed(parsed):
            if isinstance(item, dict) and ("result" in item or "structured_output" in item or "content" in item):
                return item
    return None


def extract_json_fallback(stdout_text: str) -> dict[str, Any] | None:
    """If codebuddy -p printed JSON instead of writing /tmp/wb_guide_output.json, extract it."""
    candidates: list[str] = [stdout_text.strip()]
    try:
        parsed = json.loads(stdout_text)
        envelope = extract_result_envelope(parsed)
        if isinstance(envelope, dict):
            if isinstance(envelope.get("structured_output"), dict):
                return envelope["structured_output"]
            res = envelope.get("result")
            if isinstance(res, dict):
                return res
            if isinstance(res, str):
                candidates.insert(0, res)
    except Exception:
        pass

    for cand in candidates:
        fenced = re.findall(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cand)
        for block in fenced:
            try:
                obj = json.loads(block)
                if isinstance(obj, dict) and "slug" in obj and "hardware_profile" in obj:
                    return obj
            except Exception:
                continue
        start = cand.find("{")
        end = cand.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(cand[start : end + 1])
                if isinstance(obj, dict) and "slug" in obj and "hardware_profile" in obj:
                    return obj
            except Exception:
                continue
    return None


def invoke_codebuddy(
    *,
    codebuddy_bin: str,
    env: dict[str, str],
    workdir: Path,
    prompt: str,
    model: str,
    effort: str = "high",
    timeout_sec: int = 420,
) -> tuple[int, str, str]:
    cmd = [
        codebuddy_bin,
        "-p",
        "-y",
        "--model",
        model,
        "--effort",
        effort,
        "--output-format",
        "json",
        "--no-session-persistence",
        "--add-dir",
        "/tmp",
    ]
    print(f"Invoking WorkBuddy CLI: model={model}, effort={effort}, cwd={workdir}")
    proc = subprocess.run(
        cmd,
        cwd=str(workdir),
        env=env,
        input=prompt,
        text=True,
        capture_output=True,
        timeout=timeout_sec,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if looks_like_auth_error(combined):
        raise PermissionError(combined.strip()[:1200])

    # Print brief telemetry summary without leaking tokens
    try:
        parsed = json.loads(proc.stdout)
        meta = extract_result_envelope(parsed)
        if isinstance(meta, dict):
            if meta.get("is_error"):
                print(f"WorkBuddy CLI reported is_error=True: {str(meta)[:500]}")
            else:
                usage = meta.get("usage") or {}
                print(
                    "WorkBuddy CLI telemetry: "
                    f"turns={meta.get('num_turns')}, "
                    f"duration_ms={meta.get('duration_ms')}, "
                    f"input_tokens={usage.get('input_tokens')}, "
                    f"output_tokens={usage.get('output_tokens')}"
                )
    except Exception:
        print(f"WorkBuddy CLI exit={proc.returncode}, stdout_len={len(proc.stdout or '')}")

    return proc.returncode, proc.stdout or "", proc.stderr or ""


def run_validate(out_file: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(WB_HELPER), "validate", str(out_file)],
        text=True,
        capture_output=True,
    )
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0 and "VALIDATION_OK" in output, output


def main() -> int:
    parser = argparse.ArgumentParser(description="Automated headless WorkBuddy runner for SelfHostCalc.")
    parser.add_argument("--repo", default="Super-cz/selfhost-ai-calc")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="CodeBuddy/WorkBuddy model tier or ID (default: deep-model)")
    parser.add_argument("--task-file", default="/tmp/wb_current_task.json")
    parser.add_argument("--output-file", default="/tmp/wb_guide_output.json")
    parser.add_argument("--dry-run", action="store_true", help="Generate and validate without publishing to GitHub.")
    args = parser.parse_args()

    has_wb_auth, wb_env, auth_kind = resolve_workbuddy_auth_env()
    if not has_wb_auth:
        print("STATUS: AWAITING_WORKBUDDY_AUTH_SECRET — skipping cleanly until initial OAuth login completes.")
        return 0

    codebuddy_bin = find_codebuddy_bin()
    if not codebuddy_bin:
        print("ERROR: @tencent-ai/codebuddy-code CLI binary ('codebuddy') not found on PATH.", file=sys.stderr)
        return 1

    pat = resolve_github_pat()
    if not pat:
        print("ERROR: Missing GITHUB_PAT / SELFHOST_PAT environment variable.", file=sys.stderr)
        return 1

    fetch_env = os.environ.copy()
    fetch_env["GITHUB_PAT"] = pat

    task_path = Path(args.task_file)
    out_path = Path(args.output_file)
    if out_path.exists():
        out_path.unlink()

    print(f"Using WorkBuddy auth mode={auth_kind}, env={wb_env['CODEBUDDY_INTERNET_ENVIRONMENT']}, bin={codebuddy_bin}")
    fetch_proc = subprocess.run(
        [sys.executable, str(WB_HELPER), "fetch-next", "--repo", args.repo, "--output", str(task_path)],
        env=fetch_env,
        text=True,
        capture_output=True,
    )
    fetch_out = ((fetch_proc.stdout or "") + "\n" + (fetch_proc.stderr or "")).strip()
    print(fetch_out)

    if "STATUS: ALL_DONE_TODAY" in fetch_out or "STATUS: NETWORK_UNAVAILABLE_ABORT" in fetch_out:
        return 0
    if fetch_proc.returncode != 0 or "STATUS: TASK_READY" not in fetch_out or not task_path.exists():
        print("ERROR: fetch-next did not produce a ready task.", file=sys.stderr)
        return 1

    task_payload = json.loads(task_path.read_text(encoding="utf-8"))
    target_slug = str(task_payload.get("task", {}).get("slug", "")).strip()
    print(f"Claimed daily task slug: {target_slug}")

    extra_ctx_path = Path("/tmp/wb_repo_extra_context.json")
    enrich_repo_context(task_payload, pat, extra_ctx_path)

    style_ref_tmp = Path("/tmp/wb_style_reference.json")
    if STYLE_REF_GUIDE.exists():
        shutil.copyfile(STYLE_REF_GUIDE, style_ref_tmp)

    helper_tmp = Path("/tmp/wb_cloud_helper.py")
    shutil.copyfile(WB_HELPER, helper_tmp)

    with tempfile.TemporaryDirectory(prefix="wb_work_") as tmpdir:
        workdir = Path(tmpdir)
        pass1_prompt = f"""You are a senior DevOps & AI Infrastructure SRE building an authoritative, zero-fluff English technical guide for SelfHostCalc.

Task inputs available in /tmp:
1. `{task_path}` — Full target repository metadata, live OpenRouter LLM pricing snapshot, and `required_output_schema`.
2. `{extra_ctx_path}` — Extra real repository files (Docker Compose variants, Dockerfile, .env templates, README/release tag) fetched directly from GitHub.
3. `{style_ref_tmp}` — Reference example (`dify.json`) showing the expected depth, precision, structure, and engineering tone.
4. `{helper_tmp}` — Strict validator script (`python3 {helper_tmp} validate {out_path}`).

CRITICAL REQUIREMENTS:
- Produce a single complete JSON file written directly to `{out_path}`.
- `slug` MUST be `{target_slug}` verbatim.
- `category` MUST be one of: Workflow Automation, AI Agents, LLM Inference, AI Gateway, RAG & Vector DB, MCP Servers.
- `verified_version`: use the real release tag/version from `{extra_ctx_path}` or repo facts (never invent fake versions).
- `hardware_profile`: calculate realistic RAM, vCPU, disk, GPU requirement (`requires_gpu`), `memory_breakdown_gb` (`app_core`, `database_cache`, `vector_index`, `os_headroom` summing closely to `base_ram_gb`), `gpu_vram_tiers`, and `saas_cloud_equivalent_usd_mo` grounded in actual detected services (e.g. Postgres, Redis, MinIO, Java/Go/Python runtimes, vector stores).
- `docker_compose_template`: base `compose_yaml` strictly on real images, build contexts, ports, and env vars seen in the repository context; bind published ports safely to `127.0.0.1` where appropriate; include at least 2 real `env_vars` and a matching `reverse_proxy_caddyfile`.
- `verdict_150w`: 130–175 words crisp engineering verdict (minimum RAM floor, who should self-host vs skip, primary operational catch).
- `architecture_notes`: 220–350 words dissecting memory footprint, runtime bottlenecks, persistence, queue/index spikes, and OOM pitfalls.
- `deployment_steps` (>= 3 concrete steps with copy-pasteable commands), `troubleshooting` (>= 4 concrete error signatures + root cause + fix commands), and `faqs` (>= 4 substantive technical Q&As).
- Total substantive English words MUST be >= 850 words. Never include TODO, TBD, Lorem Ipsum, or placeholder strings.

After writing `{out_path}`, run:
`python3 {helper_tmp} validate {out_path}`
and fix any reported issues until `VALIDATION_OK` is printed."""

        try:
            _, stdout1, stderr1 = invoke_codebuddy(
                codebuddy_bin=codebuddy_bin,
                env=wb_env,
                workdir=workdir,
                prompt=pass1_prompt,
                model=args.model,
                effort="high",
                timeout_sec=420,
            )
        except PermissionError as auth_err:
            print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
            send_auth_alert_email(str(auth_err))
            return 1

        if not out_path.exists():
            fallback_obj = extract_json_fallback(stdout1)
            if fallback_obj is not None:
                out_path.write_text(json.dumps(fallback_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print("Recovered JSON draft from CLI stdout into output file.")
            else:
                print(f"Pass 1 stderr snippet: {stderr1[:400]}")

        pass1_backup: str | None = None
        valid1, val_msg1 = run_validate(out_path)
        print(f"Post-Pass-1 check: {val_msg1}")
        if valid1:
            pass1_backup = out_path.read_text(encoding="utf-8")

        # Pass 2: Independent SRE Technical Audit & Hardening Pass
        pass2_prompt = f"""Perform an independent SRE Technical Audit & Quality Hardening pass on `{out_path}` against upstream evidence in `{task_path}` and `{extra_ctx_path}`.

Verify and refine `{out_path}` in-place:
1. Cross-check `docker_compose_template.compose_yaml`, `default_port`, `env_vars`, and `reverse_proxy_caddyfile` for exact port consistency and factual fidelity to the real repository (no hallucinated Docker images, ports, or env variable names).
2. Confirm `hardware_profile.memory_breakdown_gb` sums accurately to `base_ram_gb`, and `base_vcpu` / `base_disk_gb` align with production reality.
3. Sharpen `verdict_150w`, expand `architecture_notes` with concrete failure modes, and verify all 4+ `troubleshooting` items have realistic error signatures and executable fix commands. Ensure total substantive English words >= 850 and zero placeholder text.
4. Run `python3 {helper_tmp} validate {out_path}` and ensure output is `VALIDATION_OK`."""

        if out_path.exists():
            try:
                _, stdout2, _ = invoke_codebuddy(
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=pass2_prompt,
                    model=args.model,
                    effort="high",
                    timeout_sec=360,
                )
                valid2, val_msg2 = run_validate(out_path)
                print(f"Post-Pass-2 check: {val_msg2}")
                if not valid2:
                    fallback2 = extract_json_fallback(stdout2)
                    if fallback2 is not None:
                        out_path.write_text(json.dumps(fallback2, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                        valid2, val_msg2 = run_validate(out_path)
                        print(f"Post-Pass-2 fallback check: {val_msg2}")
                if not valid2 and pass1_backup is not None:
                    out_path.write_text(pass1_backup, encoding="utf-8")
                    print("Restored valid Pass 1 backup after Pass 2 validation regression.")
            except PermissionError as auth_err:
                print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
                send_auth_alert_email(str(auth_err))
                return 1
            except Exception as exc:
                print(f"Pass 2 warning ({exc}); continuing with validation check.")

        # Final validation + up to 1 repair pass
        valid, val_msg = run_validate(out_path)
        if not valid:
            repair_prompt = f"""The generated guide file `{out_path}` failed strict schema/content validation with:
{val_msg}

Read `{task_path}`, `{extra_ctx_path}`, and `{style_ref_tmp}`. Fix `{out_path}` so every single error is resolved, then verify by running:
`python3 {helper_tmp} validate {out_path}`"""
            try:
                _, stdout_r, _ = invoke_codebuddy(
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=repair_prompt,
                    model=args.model,
                    effort="high",
                    timeout_sec=300,
                )
                if not out_path.exists():
                    fallback_r = extract_json_fallback(stdout_r)
                    if fallback_r is not None:
                        out_path.write_text(json.dumps(fallback_r, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            except PermissionError as auth_err:
                print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
                send_auth_alert_email(str(auth_err))
                return 1

            valid, val_msg = run_validate(out_path)
            print(f"Post-Repair check: {val_msg}")

        if not valid:
            print(f"ERROR: Final validation failed:\n{val_msg}", file=sys.stderr)
            return 1

    if args.dry_run:
        print(f"DRY_RUN_OK: Validated {out_path} (slug={target_slug}); skipping GitHub publish.")
        return 0

    pub_proc = subprocess.run(
        [sys.executable, str(WB_HELPER), "publish", str(out_path), "--repo", args.repo],
        env=fetch_env,
        text=True,
        capture_output=True,
    )
    pub_out = ((pub_proc.stdout or "") + "\n" + (pub_proc.stderr or "")).strip()
    print(pub_out)
    if pub_proc.returncode != 0 or "PUBLISHED_OK:" not in pub_out:
        print("ERROR: Publish step failed.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
