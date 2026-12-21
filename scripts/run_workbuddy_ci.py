#!/usr/bin/env python3
"""
Automated Headless WorkBuddy (@tencent-ai/codebuddy-code) CI Runner for SelfHostCalc.
Pure Python 3.12 standard library only.

Features:
- Primary model: Kimi K3.1 Pro (kimi-k3.1-pro) with max effort + 1M context window.
- Fallback model: GLM-5.4 (glm-5.4) with identical max effort + 1M context window,
  passed both via CLI --fallback-model and automatic Python-level failover on errors/timeouts.
- Live /v3/config model evaluation: detects newer same-family flagship upgrades & new models.
- Accurate auth-error detection: never false-triggers on successful JSON transcripts containing
  words like "unauthorized".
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

# Strict gateway-level auth failure signatures ONLY (never generic prose words like "unauthorized").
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
        "primary": "kimi-k3.1-pro",
        "fallback": "glm-5.4",
        "effort": "max",
        "context_window": "1m",
        "auto_upgrade_families": True,
        "known_model_ids": [],
    }
    try:
        if PIPELINE_CFG_PATH.exists():
            cfg = json.loads(PIPELINE_CFG_PATH.read_text(encoding="utf-8"))
            wm = cfg.get("workbuddy_models")
            if isinstance(wm, dict):
                for k in ("primary", "fallback", "effort", "context_window", "auto_upgrade_families", "known_model_ids"):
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
    low = model_id.lower()
    if any(skip in low for skip in ("flash", "lite", "free", "preview", "image", "video", "dev", "turbo")):
        return None
    if family == "kimi":
        m = re.match(r"^kimi-k(\d+)(?:\.(\d+))?(?:-(\d+))?(?:-pro|-max)?$", low)
        if not m:
            return None
        major = int(m.group(1))
        minor = int(m.group(2) or 0)
        tier = 2 if ("-pro" in low or "-max" in low) else 1
        return (major, minor, tier)
    if family == "glm":
        m = re.match(r"^glm-(\d+)(?:\.(\d+))?(?:-pro|-max)?$", low)
        if not m:
            return None
        major = int(m.group(1))
        minor = int(m.group(2) or 0)
        tier = 2 if ("-pro" in low or "-max" in low) else 1
        return (major, minor, tier)
    return None


def is_eligible_flagship_model(model_obj: dict[str, Any]) -> bool:
    if not model_obj.get("supportsToolCall"):
        return False
    if not model_obj.get("supportsReasoning"):
        return False
    max_in = int(model_obj.get("maxInputTokens") or 0)
    if max_in < 1_000_000:
        return False
    if parse_credits_multiplier(model_obj.get("credits")) <= 0:
        return False
    reasoning = model_obj.get("reasoning") or {}
    supported = reasoning.get("supportedEfforts")
    if isinstance(supported, list) and "max" not in supported:
        return False
    return True


def evaluate_live_models(
    wb_env: dict[str, str],
    primary: str,
    fallback: str,
    known_ids: list[str],
    auto_upgrade: bool = True,
) -> tuple[str, str]:
    """Query live Tencent /v3/config catalog to verify configured models and detect upgrades."""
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
        return primary, fallback

    try:
        req = urllib.request.Request(COPILOT_CONFIG_URL, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=12, context=ssl.create_default_context()) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        if err.code == 401:
            raise PermissionError(f"401 Authentication required on /v3/config (HTTP 401)")
        print(f"Live model catalog check skipped (HTTP {err.code}).")
        return primary, fallback
    except Exception as exc:
        print(f"Live model catalog check skipped ({exc}).")
        return primary, fallback

    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        return primary, fallback

    by_id = {str(m.get("id")): m for m in models if isinstance(m, dict) and m.get("id")}
    known_set = set(known_ids or [])
    new_models = sorted(mid for mid in by_id if known_set and mid not in known_set)
    if new_models:
        print(f"NEW_MODELS_DETECTED: {json.dumps(new_models, ensure_ascii=False)}")

    if not auto_upgrade:
        return primary, fallback

    def resolve_best(current_id: str, family: str) -> str:
        cur_ver = parse_family_version(current_id, family)
        cur_exists = current_id in by_id
        best_id = current_id
        best_ver = cur_ver or (0, 0, 0)
        for mid, mobj in by_id.items():
            ver = parse_family_version(mid, family)
            if not ver or not is_eligible_flagship_model(mobj):
                continue
            if (not cur_exists and ver >= best_ver) or (ver > best_ver):
                best_id = mid
                best_ver = ver
        if best_id != current_id:
            print(
                f"MODEL_EVAL_AUTO_UPGRADE ({family}): {current_id} -> {best_id} "
                f"(credits={by_id[best_id].get('credits')}, maxInputTokens={by_id[best_id].get('maxInputTokens')})"
            )
        return best_id

    chosen_primary = resolve_best(primary, "kimi") if primary.startswith("kimi-") else primary
    chosen_fallback = resolve_best(fallback, "glm") if fallback.startswith("glm-") else fallback
    if chosen_primary not in by_id:
        print(f"WARNING: Primary model '{chosen_primary}' absent from live catalog; promoting fallback '{chosen_fallback}'.")
        chosen_primary = chosen_fallback if chosen_fallback in by_id else "deep-model"
    if chosen_fallback not in by_id:
        chosen_fallback = "glm-5.3" if "glm-5.3" in by_id else "deep-model"

    return chosen_primary, chosen_fallback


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


def detect_real_auth_error(stdout_text: str, stderr_text: str, meta: dict[str, Any] | None) -> tuple[bool, str]:
    """
    Strictly distinguish real Tencent gateway auth failures from ordinary content.
    NEVER inspect a successful JSON conversation transcript for words like "unauthorized".
    """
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

    # Plain-text CLI exit before JSON output (e.g. "401 Authentication required. Please use /login...")
    sample = ((stdout_text or "")[:1500] + "\n" + (stderr_text or "")[:1500]).strip()
    low = sample.lower()
    if any(marker in low for marker in STRICT_AUTH_ERROR_MARKERS) or re.search(r'"code"\s*:\s*12153\b', low):
        return True, sample[:1200]
    return False, ""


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
    fallback_model: str | None = None,
    effort: str = "max",
    context_window: str = "1m",
    max_turns: int = 28,
    timeout_sec: int = 600,
) -> tuple[int, str, str, bool]:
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
        f"effort={effort}, context_window={context_window}, max_turns={max_turns}, cwd={workdir}"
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

    meta: dict[str, Any] | None = None
    try:
        parsed = json.loads(proc.stdout or "")
        meta = extract_result_envelope(parsed)
    except Exception:
        meta = None

    is_auth_err, auth_detail = detect_real_auth_error(proc.stdout or "", proc.stderr or "", meta)
    if is_auth_err:
        raise PermissionError(auth_detail)

    cli_is_error = False
    if isinstance(meta, dict):
        if meta.get("is_error"):
            cli_is_error = True
            print(f"WorkBuddy CLI reported is_error=True (model={model}): {str(meta.get('errors') or meta.get('result'))[:400]}")
        else:
            usage = meta.get("usage") or {}
            print(
                f"WorkBuddy CLI telemetry (model={model}): "
                f"turns={meta.get('num_turns')}, "
                f"duration_ms={meta.get('duration_ms')}, "
                f"input_tokens={usage.get('input_tokens')}, "
                f"output_tokens={usage.get('output_tokens')}"
            )
    else:
        print(f"WorkBuddy CLI exit={proc.returncode} (model={model}), stdout_len={len(proc.stdout or '')}")
        if proc.returncode != 0:
            cli_is_error = True

    return proc.returncode, proc.stdout or "", proc.stderr or "", cli_is_error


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
) -> tuple[str, str]:
    """Run primary model first; on timeout/CLI error/no-valid-output, fail over to fallback_model."""
    stdout_last = ""
    stderr_last = ""
    models_to_try = [primary_model]
    if fallback_model and fallback_model != primary_model:
        models_to_try.append(fallback_model)

    for idx, model in enumerate(models_to_try):
        is_primary = idx == 0
        cli_fallback = fallback_model if is_primary and fallback_model != model else None
        try:
            rc, out, err, cli_err = invoke_codebuddy(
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
            stdout_last, stderr_last = out, err
            if not out_path.exists():
                recovered = extract_json_fallback(out)
                if recovered is not None:
                    out_path.write_text(json.dumps(recovered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    print(f"[{stage_name}] Recovered JSON draft from CLI stdout (model={model}).")
            if not cli_err and rc == 0 and out_path.exists():
                return out, err
            if idx + 1 < len(models_to_try):
                print(
                    f"[{stage_name}] Primary model '{model}' did not produce clean output "
                    f"(rc={rc}, cli_err={cli_err}, file_exists={out_path.exists()}); "
                    f"failing over to fallback model '{models_to_try[idx + 1]}' (effort={effort}, context_window={context_window})."
                )
        except PermissionError:
            raise
        except subprocess.TimeoutExpired:
            print(f"[{stage_name}] Model '{model}' timed out after {timeout_sec}s.")
            if out_path.exists():
                ok_so_far, msg_so_far = run_validate(out_path)
                if ok_so_far:
                    print(f"[{stage_name}] Output file already valid on disk after timeout: {msg_so_far}")
                    return stdout_last, stderr_last
            if idx + 1 < len(models_to_try):
                print(
                    f"[{stage_name}] Failing over after timeout to '{models_to_try[idx + 1]}' "
                    f"(effort={effort}, context_window={context_window})."
                )
            else:
                raise
    return stdout_last, stderr_last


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
    default_fallback = os.environ.get("CODEBUDDY_FALLBACK_MODEL", "").strip() or str(cfg_defaults["fallback"])
    default_effort = os.environ.get("CODEBUDDY_EFFORT", "").strip() or str(cfg_defaults["effort"])
    default_ctx = os.environ.get("CODEBUDDY_CONTEXT_WINDOW", "").strip() or str(cfg_defaults["context_window"])

    parser = argparse.ArgumentParser(description="Automated headless WorkBuddy runner for SelfHostCalc.")
    parser.add_argument("--repo", default="Super-cz/selfhost-ai-calc")
    parser.add_argument("--model", default=default_primary, help=f"Primary WorkBuddy model ID (default: {default_primary})")
    parser.add_argument("--fallback-model", default=default_fallback, help=f"Fallback WorkBuddy model ID (default: {default_fallback})")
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
        primary_model, fallback_model = evaluate_live_models(
            wb_env,
            args.model,
            args.fallback_model,
            cfg_defaults.get("known_model_ids") or [],
            auto_upgrade=bool(cfg_defaults.get("auto_upgrade_families", True)),
        )
    except PermissionError as auth_err:
        print(f"AUTH_EXPIRED_ERROR: {auth_err}", file=sys.stderr)
        send_auth_alert_email(str(auth_err))
        return 1

    fetch_env = os.environ.copy()
    fetch_env["GITHUB_PAT"] = pat

    task_path = Path(args.task_file)
    out_path = Path(args.output_file)
    if out_path.exists():
        out_path.unlink()

    print(
        f"Using WorkBuddy auth mode={auth_kind}, env={wb_env['CODEBUDDY_INTERNET_ENVIRONMENT']}, "
        f"primary={primary_model}, fallback={fallback_model}, effort={args.effort}, "
        f"context_window={args.context_window}, bin={codebuddy_bin}"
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

    with tempfile.TemporaryDirectory(prefix="wb_work_") as tmpdir:
        workdir = Path(tmpdir)
        pass1_prompt = f"""You are a senior DevOps & AI Infrastructure SRE building an authoritative, zero-fluff English technical guide for SelfHostCalc.

Task inputs available in /tmp:
1. `{task_path}` — Full target repository metadata, live OpenRouter LLM pricing snapshot, and `required_output_schema`.
2. `{extra_ctx_path}` — Extra real repository files (Docker Compose variants, Dockerfile, .env templates, README/release tag) fetched directly from GitHub.
3. `{style_ref_tmp}` — Reference example (`dify.json`) showing the expected depth, precision, structure, and engineering tone.
4. `{helper_tmp}` — Strict validator script (`python3 {helper_tmp} validate {out_path}`).

CRITICAL REQUIREMENTS:
- Work efficiently: read the 3 input files in `/tmp`, write `{out_path}` directly, and validate immediately without unnecessary web crawling or redundant tool calls.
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
            invoke_with_fallback(
                stage_name="Pass-1",
                codebuddy_bin=codebuddy_bin,
                env=wb_env,
                workdir=workdir,
                prompt=pass1_prompt,
                primary_model=primary_model,
                fallback_model=fallback_model,
                effort=args.effort,
                context_window=args.context_window,
                max_turns=28,
                timeout_sec=600,
                out_path=out_path,
            )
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
        print(f"Post-Pass-1 check: {val_msg1}")
        if valid1:
            pass1_backup = out_path.read_text(encoding="utf-8")

        # Pass 2: Independent SRE Technical Audit & Hardening Pass
        pass2_prompt = f"""Perform a focused SRE Technical Audit & Quality Hardening pass on `{out_path}` against upstream evidence in `{task_path}` and `{extra_ctx_path}`.

Verify and refine `{out_path}` in-place:
1. Cross-check `docker_compose_template.compose_yaml`, `default_port`, `env_vars`, and `reverse_proxy_caddyfile` for exact port consistency and factual fidelity to the real repository (no hallucinated Docker images, ports, or env variable names).
2. Confirm `hardware_profile.memory_breakdown_gb` sums accurately to `base_ram_gb`, and `base_vcpu` / `base_disk_gb` align with production reality.
3. Sharpen `verdict_150w`, expand `architecture_notes` with concrete failure modes, and verify all 4+ `troubleshooting` items have realistic error signatures and executable fix commands. Ensure total substantive English words >= 850 and zero placeholder text.
4. Run `python3 {helper_tmp} validate {out_path}` and ensure output is `VALIDATION_OK`."""

        if out_path.exists():
            try:
                invoke_with_fallback(
                    stage_name="Pass-2",
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=pass2_prompt,
                    primary_model=primary_model,
                    fallback_model=fallback_model,
                    effort=args.effort,
                    context_window=args.context_window,
                    max_turns=16,
                    timeout_sec=360,
                    out_path=out_path,
                )
                valid2, val_msg2 = run_validate(out_path)
                print(f"Post-Pass-2 check: {val_msg2}")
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

        # Final validation + up to 1 repair pass
        valid, val_msg = run_validate(out_path)
        if not valid:
            repair_prompt = f"""The generated guide file `{out_path}` failed strict schema/content validation with:
{val_msg}

Read `{task_path}`, `{extra_ctx_path}`, and `{style_ref_tmp}`. Fix `{out_path}` so every single error is resolved, then verify by running:
`python3 {helper_tmp} validate {out_path}`"""
            try:
                invoke_with_fallback(
                    stage_name="Repair",
                    codebuddy_bin=codebuddy_bin,
                    env=wb_env,
                    workdir=workdir,
                    prompt=repair_prompt,
                    primary_model=primary_model,
                    fallback_model=fallback_model,
                    effort=args.effort,
                    context_window=args.context_window,
                    max_turns=12,
                    timeout_sec=300,
                    out_path=out_path,
                )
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
