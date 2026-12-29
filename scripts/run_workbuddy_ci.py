#!/usr/bin/env python3
"""
Automated Headless WorkBuddy (@tencent-ai/codebuddy-code) CI Runner for SelfHostCalc.
Pure Python 3.12 standard library only.

Quality-First Fast Cross-Vendor Flagship Architecture (~95-120 credits/day on 1 curated guide/day):
- Pass 1 (Deep Engineering Draft): Qwen4-Max 2.4T (qwen4-max, 0.53x, xhigh effort, 1M ctx / 128K out).
- Pass 2 (Independent Cross-Vendor Adversarial SRE Audit): MiniMax-M4 (minimax-m4, 0.35x, xhigh effort, 1M ctx / 128K out).
- Fallbacks: DeepSeek-V4-Pro (deepseek-v4-pro, 0.51x, 1M/128K) and Step-5 (step-5, 0.33x, 1M/64K).
- Deep GitHub manifest prefetch (root + docker/ + deploy/, up to 10 upstream files) with strict `--tools Read,Write,Edit,Bash` (zero WebFetch/WebSearch/subagent bloat).
- Excludes slow 32K-output timeout-prone models (kimi-k3.1-pro, glm-5.4).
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
PIPELINE_CFG_PATH = ROOT_DIR / "config" / "pipeline.json"
WB_HELPER = SCRIPTS_DIR / "wb_cloud_helper.py"
STYLE_REF_GUIDE = ROOT_DIR / "data" / "guides" / "dify.json"
COPILOT_CONFIG_URL = "https://copilot.tencent.com/v3/config?platform=CLI&version=2.191.3"

STRICT_AUTH_ERROR_MARKERS = (
    "401 authentication required",
    "please use /login",
    "token is invalid or expired",
    "codebuddy_auth_token is set",
    "invalid_token",
    "error code: 12153",
    '"code":12153',
    '"code": 12153',
    "authentication required. please use /login",
)


def load_pipeline_model_defaults() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "primary": "qwen4-max",
        "audit_model": "minimax-m4",
        "fallback": "deepseek-v4-pro",
        "secondary_fallback": "step-5",
        "effort": "xhigh",
        "context_window": "1m",
        "target_daily_credits": 120,
        "auto_upgrade_families": True,
        "known_model_ids": [],
    }
    try:
        if PIPELINE_CFG_PATH.exists():
            cfg = json.loads(PIPELINE_CFG_PATH.read_text(encoding="utf-8"))
            wm = cfg.get("workbuddy_models")
            if isinstance(wm, dict):
                for k in tuple(defaults.keys()):
                    if wm.get(k) not in (None, ""):
                        defaults[k] = wm[k]
    except Exception:
        pass
    return defaults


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


def parse_credits_multiplier(raw: Any) -> float:
    if not raw:
        return 0.0
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(raw))
    return float(m.group(1)) if m else 0.0


def parse_family_version(model_id: str, family: str) -> tuple[int, int, int] | None:
    """Parse flagship (non-flash/non-lite) model version tuples for same-family upgrades."""
    low = model_id.lower()
    if any(skip in low for skip in ("flash", "lite", "free", "preview", "image", "video", "dev", "turbo", "highspeed")):
        return None
    if family == "qwen":
        m = re.match(r"^qwen(\d+)(?:\.(\d+))?(?:-max|-pro)?$", low)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2) or 0), 2 if ("-max" in low or "-pro" in low) else 1)
    if family == "minimax":
        m = re.match(r"^minimax-m(\d+)(?:\.(\d+))?(?:-pro|-max)?$", low)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2) or 0), 2 if ("-pro" in low or "-max" in low) else 1)
    if family == "deepseek":
        m = re.match(r"^deepseek-v(\d+)(?:\.(\d+))?(?:-pro|-max)?$", low)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2) or 0), 2 if ("-pro" in low or "-max" in low) else 1)
    if family == "step":
        m = re.match(r"^step-(\d+)(?:\.(\d+))?(?:-pro|-max)?$", low)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2) or 0), 2 if ("-pro" in low or "-max" in low) else 1)
    return None


def infer_family(model_id: str) -> str:
    low = model_id.lower()
    for prefix, fam in (("qwen", "qwen"), ("minimax-", "minimax"), ("deepseek-", "deepseek"), ("step-", "step")):
        if low.startswith(prefix):
            return fam
    return ""


def is_eligible_flagship_model(model_obj: dict[str, Any]) -> bool:
    if not model_obj.get("supportsToolCall"):
        return False
    if not model_obj.get("supportsReasoning"):
        return False
    if int(model_obj.get("maxInputTokens") or 0) < 960_000:
        return False
    # Exclude 32K-output slow/vision models (e.g. kimi-k3.1-pro, glm-5.4) that chronically hit 540s timeouts
    if int(model_obj.get("maxOutputTokens") or 0) < 64_000:
        return False
    mult = parse_credits_multiplier(model_obj.get("credits"))
    if mult <= 0.0 or mult > 0.70:
        return False
    return True


def evaluate_live_models(
    wb_env: dict[str, str],
    primary: str,
    audit_model: str,
    fallback: str,
    known_ids: list[str],
    auto_upgrade: bool = True,
) -> tuple[str, str, str]:
    """Query live Tencent /v3/config catalog to verify models and auto-upgrade newer fast 1M/64K+ flagships."""
    tok = wb_env.get("CODEBUDDY_AUTH_TOKEN", "").strip()
    api_key = wb_env.get("CODEBUDDY_API_KEY", "").strip()
    headers = {
        "Origin": "https://www.codebuddy.cn",
        "Referer": "https://www.codebuddy.cn/",
        "User-Agent": "CLI/2.191.3 CodeBuddy/2.191.3",
        "X-Client-Version": "2.191.3",
        "X-Client-Platform": "CLI",
        "X-Client-Product": "CodeBuddy",
    }
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    elif api_key:
        headers["X-Api-Key"] = api_key
    else:
        return primary, audit_model, fallback

    try:
        req = urllib.request.Request(COPILOT_CONFIG_URL, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=12, context=ssl.create_default_context()) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        if err.code == 401:
            raise PermissionError("401 Authentication required on /v3/config (HTTP 401)")
        print(f"Live model catalog check skipped (HTTP {err.code}).")
        return primary, audit_model, fallback
    except Exception as exc:
        print(f"Live model catalog check skipped ({exc}).")
        return primary, audit_model, fallback

    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        return primary, audit_model, fallback

    by_id = {str(m.get("id")): m for m in models if isinstance(m, dict) and m.get("id")}
    known_set = set(known_ids or [])
    new_models = sorted(mid for mid in by_id if known_set and mid not in known_set)
    if new_models:
        print(f"NEW_MODELS_DETECTED: {json.dumps(new_models, ensure_ascii=False)}")

    def resolve_best(current_id: str) -> str:
        if not auto_upgrade:
            return current_id
        fam = infer_family(current_id)
        if not fam:
            return current_id
        cur_ver = parse_family_version(current_id, fam)
        cur_exists = current_id in by_id
        best_id = current_id
        best_ver = cur_ver or (0, 0, 0)
        for mid, mobj in by_id.items():
            ver = parse_family_version(mid, fam)
            if not ver or not is_eligible_flagship_model(mobj):
                continue
            if (not cur_exists and ver >= best_ver) or (ver > best_ver):
                best_id = mid
                best_ver = ver
        if best_id != current_id:
            print(
                f"MODEL_EVAL_AUTO_UPGRADE ({fam}): {current_id} -> {best_id} "
                f"(credits={by_id[best_id].get('credits')}, maxInputTokens={by_id[best_id].get('maxInputTokens')})"
            )
        return best_id

    chosen_primary = resolve_best(primary)
    chosen_audit = resolve_best(audit_model)
    chosen_fallback = resolve_best(fallback)

    for slot, chain in (
        ("primary", [chosen_primary, "qwen4-max", "deepseek-v4-pro", "minimax-m4", "step-5"]),
        ("audit", [chosen_audit, "minimax-m4", "deepseek-v4-pro", "step-5"]),
        ("fallback", [chosen_fallback, "deepseek-v4-pro", "minimax-m4", "step-5"]),
    ):
        picked = next((m for m in chain if m in by_id), chain[0])
        if slot == "primary":
            chosen_primary = picked
        elif slot == "audit":
            chosen_audit = picked
        else:
            chosen_fallback = picked

    return chosen_primary, chosen_audit, chosen_fallback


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


def fetch_github_text_file(repo_full_name: str, file_path: str, branch: str, pat: str, max_chars: int = 7500) -> str:
    url = f"https://api.github.com/repos/{repo_full_name}/contents/{file_path.lstrip('/')}?ref={branch}"
    try:
        obj = github_get_json(url, pat, timeout=10)
        if isinstance(obj, dict) and obj.get("encoding") == "base64" and obj.get("content"):
            raw = base64.b64decode(obj["content"]).decode("utf-8", errors="replace")
            return raw[:max_chars]
    except Exception:
        pass
    try:
        raw_url = f"https://raw.githubusercontent.com/{repo_full_name}/{branch}/{file_path.lstrip('/')}"
        req = urllib.request.Request(raw_url, headers={"User-Agent": "SelfHostCalc-WB-Runner/1.0"})
        with urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context()) as resp:
            return resp.read().decode("utf-8", errors="replace")[:max_chars]
    except Exception:
        return ""


def enrich_repo_context(task_payload: dict[str, Any], pat: str, out_path: Path) -> None:
    """Prefetch comprehensive upstream deployment manifests (root + docker/ + deploy/) at 0 credits."""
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
        "compose.yml",
        "docker-compose.yml",
        "docker-compose.yaml",
        "docker-compose.prod.yml",
        ".env.example",
        ".env.release.example",
        "Dockerfile",
        "Makefile",
        "package.json",
        "pyproject.toml",
        "go.mod",
        "Cargo.toml",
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
        if any(k in low for k in ("compose", "dockerfile", ".env")) and fname not in chosen:
            chosen.append(fname)

    # Inspect nested deployment directories (docker/, deploy/) where multi-container apps often place Compose files
    for subdir in ("docker", "deploy"):
        if subdir in root_set:
            try:
                sub_items = github_get_json(
                    f"https://api.github.com/repos/{repo_full_name}/contents/{subdir}?ref={branch}",
                    pat,
                    timeout=8,
                )
                if isinstance(sub_items, list):
                    for item in sub_items:
                        if not isinstance(item, dict) or item.get("type") != "file":
                            continue
                        sname = str(item.get("name", ""))
                        spath = str(item.get("path", ""))
                        slow = sname.lower()
                        if any(k in slow for k in ("compose", "dockerfile", ".env")) and spath not in chosen:
                            chosen.insert(0, spath)
            except Exception:
                continue

    for fname in chosen[:10]:
        content = fetch_github_text_file(repo_full_name, fname, branch, pat)
        if content.strip():
            extra["files"][fname] = content

    out_path.write_text(json.dumps(extra, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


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


def extract_reported_credits(parsed: Any) -> float:
    """Sum exact server-reported WorkBuddy credits across history items without double-counting."""
    if not isinstance(parsed, list):
        return 0.0
    entries: dict[str, float] = {}
    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        pd = item.get("providerData")
        if not isinstance(pd, dict):
            continue
        is_credit_item = item.get("type") == "credit-usage"
        credit_val: Any = None
        if is_credit_item:
            credit_val = pd.get("credit")
            if credit_val is None:
                for sub_key in ("billingUsage", "rawUsage", "usage"):
                    sub = pd.get(sub_key)
                    if isinstance(sub, dict) and sub.get("credit") is not None:
                        credit_val = sub.get("credit")
                        break
        else:
            for sub_key in ("rawUsage", "usage"):
                sub = pd.get(sub_key)
                if isinstance(sub, dict) and sub.get("credit") is not None:
                    credit_val = sub.get("credit")
                    break
            if credit_val is None:
                credit_val = pd.get("credit")
        if not isinstance(credit_val, (int, float)) or isinstance(credit_val, bool) or credit_val <= 0:
            continue
        req_id = str(pd.get("conversationRequestId") or pd.get("requestId") or "")
        if is_credit_item:
            slot = f"stage:{pd.get('stageId') or f'#{idx}'}"
        else:
            slot = f"message:{pd.get('messageId') or f'#{idx}'}"
        key = slot if slot.startswith("stage:team:") else f"{req_id}\n{slot}"
        prev = entries.get(key, 0.0)
        if credit_val > prev:
            entries[key] = float(credit_val)
    return round(sum(entries.values()), 2)


def detect_real_auth_error(stdout_text: str, stderr_text: str, meta: dict[str, Any] | None) -> tuple[bool, str]:
    if isinstance(meta, dict) and meta.get("type") == "result":
        if meta.get("is_error") is False and meta.get("subtype") == "success":
            return False, ""
        if meta.get("is_error") is True:
            parts: list[str] = []
            errs = meta.get("errors")
            if isinstance(errs, list):
                parts.extend(str(e) for e in errs)
            elif errs:
                parts.append(str(errs))
            if meta.get("result"):
                parts.append(str(meta.get("result")))
            if stderr_text:
                parts.append(stderr_text)
            err_blob = "\n".join(parts)
            low = err_blob.lower()
            if any(marker in low for marker in STRICT_AUTH_ERROR_MARKERS) or re.search(r'"code"\s*:\s*12153\b', low):
                return True, err_blob.strip()[:1200]
            return False, ""

    sample = ((stdout_text or "")[:1500] + "\n" + (stderr_text or "")[:1500]).strip()
    low = sample.lower()
    if any(marker in low for marker in STRICT_AUTH_ERROR_MARKERS) or re.search(r'"code"\s*:\s*12153\b', low):
        return True, sample[:1200]
    return False, ""


def extract_json_fallback(stdout_text: str) -> dict[str, Any] | None:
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
    fallback_model: str | None = None,
    effort: str = "xhigh",
    context_window: str = "1m",
    max_turns: int = 20,
    timeout_sec: int = 600,
) -> tuple[int, str, str, bool, float]:
    cmd = [
        codebuddy_bin,
        "-p",
        "-y",
        "--model",
        model,
        "--effort",
        effort,
        "--context-window",
        context_window,
        "--max-turns",
        str(max_turns),
        "--tools",
        "Read,Write,Edit,Bash",
        "--disallowedTools",
        "WebFetch,WebSearch,Agent,Task",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--add-dir",
        "/tmp",
    ]
    if fallback_model and fallback_model != model:
        cmd.extend(["--fallback-model", fallback_model])

    print(
        f"Invoking WorkBuddy CLI: model={model}, fallback={fallback_model or 'none'}, "
        f"effort={effort}, context_window={context_window}, max_turns={max_turns}, "
        f"tools=Read,Write,Edit,Bash, cwd={workdir}"
    )
    proc = subprocess.run(
        cmd,
        cwd=str(workdir),
        env=env,
        input=prompt,
        text=True,
        capture_output=True,
        timeout=timeout_sec,
    )

    parsed: Any = None
    meta: dict[str, Any] | None = None
    try:
        parsed = json.loads(proc.stdout or "")
        meta = extract_result_envelope(parsed)
    except Exception:
        meta = None

    reported_credits = extract_reported_credits(parsed)
    is_auth_err, auth_detail = detect_real_auth_error(proc.stdout or "", proc.stderr or "", meta)
    if is_auth_err:
        raise PermissionError(auth_detail)

    cli_is_error = False
    if isinstance(meta, dict):
        if meta.get("is_error"):
            cli_is_error = True
            print(
                f"WorkBuddy CLI reported is_error=True (model={model}, credits={reported_credits:.2f}): "
                f"{str(meta.get('errors') or meta.get('result'))[:400]}"
            )
        else:
            usage = meta.get("usage") or {}
            print(
                f"WorkBuddy CLI telemetry (model={model}): "
                f"turns={meta.get('num_turns')}, "
                f"duration_ms={meta.get('duration_ms')}, "
                f"input_tokens={usage.get('input_tokens')}, "
                f"output_tokens={usage.get('output_tokens')}, "
                f"reported_credits={reported_credits:.2f}"
            )
    else:
        print(f"WorkBuddy CLI exit={proc.returncode} (model={model}), stdout_len={len(proc.stdout or '')}")
        if proc.returncode != 0:
            cli_is_error = True

    return proc.returncode, proc.stdout or "", proc.stderr or "", cli_is_error, reported_credits


def invoke_with_fallback(
    *,
    stage_name: str,
    codebuddy_bin: str,
    env: dict[str, str],
    workdir: Path,
    prompt: str,
    primary_model: str,
    fallback_model: str,
    effort: str,
    context_window: str,
    max_turns: int,
    timeout_sec: int,
    out_path: Path,
) -> tuple[str, str, float, bool]:
    stdout_last = ""
    stderr_last = ""
    stage_credits = 0.0
    had_timeout = False
    models_to_try = [primary_model]
    if fallback_model and fallback_model != primary_model:
        models_to_try.append(fallback_model)

    for idx, model in enumerate(models_to_try):
        is_primary = idx == 0
        cli_fallback = fallback_model if is_primary and fallback_model != model else None
        try:
            rc, out, err, cli_err, creds = invoke_codebuddy(
                codebuddy_bin=codebuddy_bin,
                env=env,
                workdir=workdir,
                prompt=prompt,
                model=model,
                fallback_model=cli_fallback,
                effort=effort,
                context_window=context_window,
                max_turns=max_turns,
                timeout_sec=timeout_sec,
            )
            stage_credits += creds
            stdout_last, stderr_last = out, err
            if not out_path.exists():
                recovered = extract_json_fallback(out)
                if recovered is not None:
                    out_path.write_text(json.dumps(recovered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    print(f"[{stage_name}] Recovered JSON draft from CLI stdout (model={model}).")
            if not cli_err and rc == 0 and out_path.exists():
                return out, err, stage_credits, had_timeout
            if idx + 1 < len(models_to_try):
                print(
                    f"[{stage_name}] Model '{model}' did not produce clean output "
                    f"(rc={rc}, cli_err={cli_err}, file_exists={out_path.exists()}); "
                    f"failing over to '{models_to_try[idx + 1]}'."
                )
        except PermissionError:
            raise
        except subprocess.TimeoutExpired:
            had_timeout = True
            print(f"[{stage_name}] Model '{model}' timed out after {timeout_sec}s.")
            if out_path.exists():
                ok_so_far, msg_so_far = run_validate(out_path)
                if ok_so_far:
                    print(f"[{stage_name}] Output file already valid on disk after timeout: {msg_so_far}")
                    return stdout_last, stderr_last, stage_credits, had_timeout
            if idx + 1 < len(models_to_try):
                print(f"[{stage_name}] Failing over after timeout to '{models_to_try[idx + 1]}'.")
            else:
                raise
    return stdout_last, stderr_last, stage_credits, had_timeout


def run_validate(out_file: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(WB_HELPER), "validate", str(out_file)],
        text=True,
        capture_output=True,
    )
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0 and "VALIDATION_OK" in output, output


def main() -> int:
    cfg_defaults = load_pipeline_model_defaults()
    default_primary = os.environ.get("CODEBUDDY_MODEL", "").strip() or str(cfg_defaults["primary"])
    default_audit = os.environ.get("CODEBUDDY_AUDIT_MODEL", "").strip() or str(cfg_defaults["audit_model"])
    default_fallback = os.environ.get("CODEBUDDY_FALLBACK_MODEL", "").strip() or str(cfg_defaults["fallback"])
    secondary_fallback = str(cfg_defaults.get("secondary_fallback") or "step-5")
    default_effort = os.environ.get("CODEBUDDY_EFFORT", "").strip() or str(cfg_defaults["effort"])
    default_ctx = os.environ.get("CODEBUDDY_CONTEXT_WINDOW", "").strip() or str(cfg_defaults["context_window"])

    parser = argparse.ArgumentParser(description="Automated headless WorkBuddy runner for SelfHostCalc.")
    parser.add_argument("--repo", default="Super-cz/selfhost-ai-calc")
    parser.add_argument("--model", default=default_primary, help=f"Pass-1 primary flagship model ID (default: {default_primary})")
    parser.add_argument("--audit-model", default=default_audit, help=f"Pass-2 cross-vendor SRE audit model ID (default: {default_audit})")
    parser.add_argument("--fallback-model", default=default_fallback, help=f"Fallback flagship model ID (default: {default_fallback})")
    parser.add_argument("--effort", default=default_effort, help=f"Reasoning effort level (default: {default_effort})")
    parser.add_argument("--context-window", default=default_ctx, help=f"Context window budget (default: {default_ctx})")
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

    try:
        primary_model, audit_model, fallback_model = evaluate_live_models(
            wb_env,
            args.model,
            args.audit_model,
            args.fallback_model,
            cfg_defaults.get("known_model_ids") or [],
            auto_upgrade=bool(cfg_defaults.get("auto_upgrade_families", True)),
        )
    except PermissionError as auth_err:
        print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
        send_auth_alert_email(str(auth_err))
        return 1

    audit_fallback = secondary_fallback if audit_model == fallback_model else fallback_model

    fetch_env = os.environ.copy()
    fetch_env["GITHUB_PAT"] = pat

    task_path = Path(args.task_file)
    out_path = Path(args.output_file)
    if out_path.exists():
        out_path.unlink()

    print(
        f"Using WorkBuddy auth mode={auth_kind}, env={wb_env['CODEBUDDY_INTERNET_ENVIRONMENT']}, "
        f"primary={primary_model}, audit={audit_model}, fallback={fallback_model}, "
        f"effort={args.effort}, context_window={args.context_window}, bin={codebuddy_bin}"
    )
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

    total_credits = 0.0
    p1_had_timeout = False

    with tempfile.TemporaryDirectory(prefix="wb_work_") as tmpdir:
        workdir = Path(tmpdir)
        pass1_prompt = f"""You are a Principal AI Infrastructure & Linux Systems SRE authoring a flagship, production-grade English self-hosting guide and hardware sizing specification for SelfHostCalc.

All upstream repository evidence is pre-staged locally in /tmp (do NOT invoke curl or external network requests; work directly without spawning subagents):
1. `{task_path}` — Target repository metadata, live OpenRouter LLM pricing snapshot, and `required_output_schema`.
2. `{extra_ctx_path}` — Up to 10 real upstream deployment manifests (root & nested `docker/` or `deploy/` Compose files, Dockerfiles, `.env` templates, build manifests, README, and verified release tag).
3. `{style_ref_tmp}` — Benchmark reference (`dify.json`) illustrating the required architectural depth and zero-fluff engineering rigor.
4. `{helper_tmp}` — Strict validator (`python3 {helper_tmp} validate {out_path}`).

QUALITY-FIRST REQUIREMENTS:
- Read the 3 input files in `/tmp`, deeply analyze every real container, runtime dependency, database, cache, vector store, port binding, and volume mount, then write `{out_path}` in one clean pass.
- `slug` MUST be `{target_slug}` verbatim.
- `category` MUST be one of: Workflow Automation, AI Agents, LLM Inference, AI Gateway, RAG & Vector DB, MCP Servers.
- `verified_version`: use the exact release tag/version from `{extra_ctx_path}` or repo facts (never hallucinate version numbers).
- `hardware_profile`: derive an honest, empirical production sizing model (`base_ram_gb`, `per_10_users_ram_gb`, `base_vcpu`, `base_disk_gb`, `requires_gpu`, `memory_breakdown_gb` whose 4 components sum accurately to `base_ram_gb`, `gpu_vram_tiers`, and `saas_cloud_equivalent_usd_mo`) grounded in actual runtime memory footprints (JVM heap, Node V8, Go GOMEMLIMIT, Python Gunicorn/Celery workers, Postgres shared_buffers, Redis/Qdrant indexes).
- `docker_compose_template`: craft a clean, hardened `compose_yaml` faithful to real upstream image names, ports, healthchecks, volumes, and environment variables; bind published host ports to `127.0.0.1` by default; document 4–8 critical `env_vars` and provide an exact matching `reverse_proxy_caddyfile` (including path-splitting or WebSocket headers if the upstream architecture requires them).
- `verdict_150w`: 135–175 words of decisive, opinionated SRE guidance (exact RAM floor where OOM happens, when to self-host vs use managed SaaS, and the #1 operational pitfall).
- `architecture_notes`: 260–400 words dissecting process topology, memory spikes under load, persistence guarantees, and scaling bottlenecks.
- `deployment_steps` (3–5 concrete, copy-pasteable production steps including preflight/health verification), `troubleshooting` (4–6 real error signatures with root cause and exact diagnostic/fix commands), and `faqs` (4–6 high-intent technical Q&As).
- Target 1,100–2,200 substantive English words with zero filler, zero clichés, and zero placeholders (no TODO/TBD/Lorem Ipsum).

After writing `{out_path}`, run:
`python3 {helper_tmp} validate {out_path}`
and resolve any issues until `VALIDATION_OK` is printed."""

        try:
            _, _, p1_credits, p1_had_timeout = invoke_with_fallback(
                stage_name="Pass-1",
                codebuddy_bin=codebuddy_bin,
                env=wb_env,
                workdir=workdir,
                prompt=pass1_prompt,
                primary_model=primary_model,
                fallback_model=fallback_model,
                effort=args.effort,
                context_window=args.context_window,
                max_turns=20,
                timeout_sec=600,
                out_path=out_path,
            )
            total_credits += p1_credits
        except PermissionError as auth_err:
            print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
            send_auth_alert_email(str(auth_err))
            return 1
        except Exception as exc:
            print(f"Pass 1 failed across primary & fallback models: {exc}", file=sys.stderr)
            if not out_path.exists():
                return 1

        pass1_backup: str | None = None
        valid1, val_msg1 = run_validate(out_path)
        print(f"Post-Pass-1 check: {val_msg1} (credits_so_far={total_credits:.2f}, p1_timeout={p1_had_timeout})")
        if valid1:
            pass1_backup = out_path.read_text(encoding="utf-8")

        # Pass 2 runs on an independent cross-vendor flagship model in all normal runs.
        # Only skip Pass 2 if Pass 1 ALREADY burned server credits on a timeout+failover AND produced a valid guide.
        if out_path.exists() and not (p1_had_timeout and valid1):
            pass2_prompt = f"""You are an independent Principal SRE Reviewer performing an adversarial technical audit and quality upgrade on `{out_path}` against the primary upstream source files in `{task_path}` and `{extra_ctx_path}` (do NOT access external URLs or spawn subagents).

Audit and upgrade `{out_path}` in-place in 2–4 concise tool steps:
1. Factual & Manifest Audit: Cross-verify every Docker image name/tag, build context, container port, host loopback port (`127.0.0.1`), volume path, healthcheck command, and environment variable in `docker_compose_template` against `{extra_ctx_path}`. Eliminate any discrepancy between `default_port`, `compose_yaml`, `deployment_steps`, and `reverse_proxy_caddyfile`.
2. Sizing Math Audit: Verify `hardware_profile.memory_breakdown_gb` (`app_core + database_cache + vector_index + os_headroom`) equals `base_ram_gb`, and confirm `requires_gpu` and `base_vcpu` reflect the actual runtime stack.
3. Editorial & SRE Depth Upgrade: Tighten `verdict_150w` so every sentence carries concrete technical signal; enrich `architecture_notes` and `troubleshooting` with real-world failure modes (permissions, migrations, OOM/cgroup limits, reverse-proxy WebSockets/CORS) and verified shell commands. Ensure >= 1,100 substantive English words and zero placeholder strings.
4. Run `python3 {helper_tmp} validate {out_path}` and confirm `VALIDATION_OK`."""
            try:
                _, _, p2_credits, _ = invoke_with_fallback(
                    stage_name="Pass-2",
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=pass2_prompt,
                    primary_model=audit_model,
                    fallback_model=audit_fallback,
                    effort=args.effort,
                    context_window=args.context_window,
                    max_turns=14,
                    timeout_sec=480,
                    out_path=out_path,
                )
                total_credits += p2_credits
                valid2, val_msg2 = run_validate(out_path)
                print(f"Post-Pass-2 check: {val_msg2} (credits_so_far={total_credits:.2f})")
                if not valid2 and pass1_backup is not None:
                    out_path.write_text(pass1_backup, encoding="utf-8")
                    print("Restored valid Pass 1 backup after Pass 2 validation regression.")
            except PermissionError as auth_err:
                print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
                send_auth_alert_email(str(auth_err))
                return 1
            except Exception as exc:
                print(f"Pass 2 warning ({exc}); continuing with validation check.")
                if pass1_backup is not None:
                    ok_after, _ = run_validate(out_path)
                    if not ok_after:
                        out_path.write_text(pass1_backup, encoding="utf-8")
                        print("Restored valid Pass 1 backup after Pass 2 exception.")
        elif p1_had_timeout and valid1:
            print("Pass-2 skipped to prevent timeout double-billing cascade after Pass-1 failover already produced VALIDATION_OK.")

        # Final validation + up to 1 flagship repair pass
        valid, val_msg = run_validate(out_path)
        if not valid:
            repair_prompt = f"""The generated guide file `{out_path}` failed strict schema/content validation with:
{val_msg}

Read `{task_path}`, `{extra_ctx_path}`, and `{style_ref_tmp}`. Fix `{out_path}` so every single error is resolved, then verify by running:
`python3 {helper_tmp} validate {out_path}`"""
            try:
                _, _, rep_credits, _ = invoke_with_fallback(
                    stage_name="Repair",
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=repair_prompt,
                    primary_model=audit_model,
                    fallback_model=audit_fallback,
                    effort=args.effort,
                    context_window=args.context_window,
                    max_turns=12,
                    timeout_sec=300,
                    out_path=out_path,
                )
                total_credits += rep_credits
            except PermissionError as auth_err:
                print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
                send_auth_alert_email(str(auth_err))
                return 1
            except Exception as exc:
                print(f"Repair pass failed: {exc}", file=sys.stderr)

            valid, val_msg = run_validate(out_path)
            print(f"Post-Repair check: {val_msg}")

        if not valid:
            print(f"ERROR: Final validation failed:\n{val_msg}", file=sys.stderr)
            return 1

    print(f"GUIDE_CREDIT_SUMMARY: slug={target_slug}, total_reported_credits={total_credits:.2f}")

    if args.dry_run:
        print(f"DRY_RUN_OK: Validated {out_path} (slug={target_slug}, credits={total_credits:.2f}); skipping GitHub publish.")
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
