#!/usr/bin/env python3
"""
Weekly Sunday CI Health, WorkBuddy Model Radar & Milestone Patrol for SelfHostCalc.
Pure Python 3.12 standard library only. Reads all credentials strictly from env vars.
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.message
import email.utils
import json
import os
import smtplib
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
GUIDES_DIR = ROOT_DIR / "data" / "guides"
PIPELINE_PATH = ROOT_DIR / "config" / "pipeline.json"
REPO_SLUG = "Super-cz/selfhost-ai-calc"
SITE_URL = "https://super-cz.github.io/selfhost-ai-calc/"
LLM_PRICING_URL = "https://super-cz.github.io/selfhost-ai-calc/llm-pricing/"
COPILOT_CONFIG_URL = "https://copilot.tencent.com/v3/config?platform=CLI&version=2.191.3"


def http_check(url: str, timeout: int = 12) -> tuple[bool, int]:
    req = urllib.request.Request(url, headers={"User-Agent": "SelfHostCalc-WeeklyPatrol/1.0"}, method="GET")
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return resp.status == 200, resp.status
    except urllib.error.HTTPError as err:
        return False, err.code
    except Exception:
        return False, 0


def gh_api_json(path: str, token: str) -> Any:
    url = f"https://api.github.com/{path.lstrip('/')}"
    headers = {
        "User-Agent": "SelfHostCalc-WeeklyPatrol/1.0",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def check_workbuddy_catalog(pipeline_cfg: dict[str, Any]) -> dict[str, Any]:
    wm = pipeline_cfg.get("workbuddy_models") or {}
    primary = str(wm.get("primary", "qwen4-max"))
    audit_model = str(wm.get("audit_model", "minimax-m4"))
    fallback = str(wm.get("fallback", "deepseek-v4-pro"))
    effort = str(wm.get("effort", "xhigh"))
    ctx_win = str(wm.get("context_window", "1m"))
    known_ids = set(wm.get("known_model_ids") or [])

    res: dict[str, Any] = {
        "primary": primary,
        "audit_model": audit_model,
        "fallback": fallback,
        "effort": effort,
        "context_window": ctx_win,
        "token_status": "unchecked",
        "live_model_count": 0,
        "new_models": [],
        "live_models": [],
    }
    wb_tok = os.environ.get("CODEBUDDY_AUTH_TOKEN", "").strip()
    if not wb_tok:
        return res

    if wb_tok.lower().startswith("bearer "):
        wb_tok = wb_tok[7:].strip()
    headers = {
        "Authorization": f"Bearer {wb_tok}",
        "Origin": "https://www.codebuddy.cn",
        "Referer": "https://www.codebuddy.cn/",
        "User-Agent": "CLI/2.191.3 CodeBuddy/2.191.3",
        "X-Client-Version": "2.191.3",
        "X-Client-Platform": "CLI",
        "X-Client-Product": "CodeBuddy",
    }
    try:
        req = urllib.request.Request(COPILOT_CONFIG_URL, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=12, context=ssl.create_default_context()) as resp:
            obj = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        models = data.get("models") if isinstance(data, dict) else []
        res["token_status"] = "valid"
        if isinstance(models, list):
            res["live_model_count"] = len(models)
            new_list = []
            catalog_list = []
            for m in models:
                if not isinstance(m, dict) or not m.get("id"):
                    continue
                mid = str(m["id"])
                reasoning = m.get("reasoning") if isinstance(m.get("reasoning"), dict) else {}
                item = {
                    "id": mid,
                    "name": m.get("name"),
                    "credits": m.get("credits"),
                    "maxInputTokens": m.get("maxInputTokens"),
                    "maxOutputTokens": m.get("maxOutputTokens"),
                    "supportsToolCall": bool(m.get("supportsToolCall")),
                    "supportsReasoning": bool(m.get("supportsReasoning")),
                    "supportedEfforts": reasoning.get("supportedEfforts"),
                    "descriptionZh": m.get("descriptionZh"),
                }
                catalog_list.append(item)
                if known_ids and mid not in known_ids:
                    new_list.append(item)
            res["live_models"] = catalog_list
            res["new_models"] = new_list
    except urllib.error.HTTPError as err:
        res["token_status"] = f"http_{err.code}"
    except Exception as exc:
        res["token_status"] = f"error:{type(exc).__name__}"
    return res


def gather_report() -> dict[str, Any]:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    home_ok, home_code = http_check(SITE_URL)
    llm_ok, llm_code = http_check(LLM_PRICING_URL)

    pipeline_cfg: dict[str, Any] = {}
    try:
        pipeline_cfg = json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))
    except Exception:
        pipeline_cfg = {}

    guide_files = sorted(GUIDES_DIR.glob("*.json")) if GUIDES_DIR.exists() else []
    total_guides = len(guide_files)

    recent_7d_commits = 0
    try:
        out = subprocess.check_output(
            ["git", "-C", str(ROOT_DIR), "log", "--since=7 days ago", "--oneline", "--", "data/guides"],
            text=True,
        ).strip()
        recent_7d_commits = len([ln for ln in out.splitlines() if ln.strip()])
    except Exception:
        recent_7d_commits = 0

    stars = 0
    forks = 0
    try:
        repo_data = gh_api_json(f"repos/{REPO_SLUG}", token)
        stars = int(repo_data.get("stargazers_count", 0))
        forks = int(repo_data.get("forks_count", 0))
    except Exception:
        pass

    views_14d: int | str = "N/A (requires PAT)"
    uniques_14d: int | str = "N/A (requires PAT)"
    try:
        vdata = gh_api_json(f"repos/{REPO_SLUG}/traffic/views", token)
        views_14d = int(vdata.get("count", 0))
        uniques_14d = int(vdata.get("uniques", 0))
    except Exception:
        pass

    failed_runs = 0
    recent_runs_summary: list[dict[str, Any]] = []
    try:
        runs_obj = gh_api_json(f"repos/{REPO_SLUG}/actions/runs?per_page=10", token)
        for r in runs_obj.get("workflow_runs", [])[:10]:
            conc = r.get("conclusion")
            if conc == "failure":
                failed_runs += 1
            if len(recent_runs_summary) < 5:
                recent_runs_summary.append({
                    "name": r.get("name"),
                    "status": r.get("status"),
                    "conclusion": conc,
                    "created_at": r.get("created_at"),
                })
    except Exception:
        pass

    wb_catalog = check_workbuddy_catalog(pipeline_cfg)

    alerts: list[str] = []
    if not (home_ok and llm_ok):
        alerts.append(f"⚠️ 站点访问异常：主页 HTTP {home_code}，LLM 定价页 HTTP {llm_code}，请排查 GitHub Pages 部署状态。")
    if failed_runs > 0:
        alerts.append(f"⚠️ Actions 运行失败提醒：近 10 次工作流中有 {failed_runs} 次失败。")
    if recent_7d_commits == 0:
        alerts.append("⚠️ WorkBuddy 断更提醒：过去 7 天无新页面提交，请检查 GitHub Actions 中的 WorkBuddy Automated Guide Generator 工作流及授权 Token 状态。")
    if wb_catalog["token_status"] == "http_401":
        alerts.append("❌ WorkBuddy 授权 Token 实测返回 HTTP 401，请回 Antigravity 重新一键授权续期。")
    if wb_catalog["new_models"]:
        names = ", ".join(f"{m['id']} ({m.get('credits')})" for m in wb_catalog["new_models"][:6])
        alerts.append(f"🆕 WorkBuddy 发现新上线模型：{names} — 可回 Antigravity 评估是否替换为更强主力/兜底模型。")

    try:
        exp_str = str(pipeline_cfg.get("wb_oauth_expires_utc", "")).strip()
        if exp_str:
            exp_date = dt.date.fromisoformat(exp_str)
            days_left = (exp_date - dt.datetime.now(dt.timezone.utc).date()).days
            if days_left < 10:
                alerts.append(f"⏰ WorkBuddy 网页授权将于 {exp_str} 到期（剩余 {days_left} 天），届时回 Antigravity 点一次新链接即可无缝续期。")
    except Exception:
        pass

    if stars >= 25 or total_guides >= 60 or (isinstance(views_14d, int) and views_14d >= 300):
        alerts.append("🎯 里程碑达标提醒：站点内容/热度已达标，可申请海外联盟推广链接填入 config/affiliates.json 开启变现！")

    return {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "site_url": SITE_URL,
        "home_http_code": home_code,
        "llm_pricing_http_code": llm_code,
        "total_guides": total_guides,
        "recent_7d_guide_commits": recent_7d_commits,
        "stars": stars,
        "forks": forks,
        "views_14d": views_14d,
        "uniques_14d": uniques_14d,
        "failed_runs_last_10": failed_runs,
        "recent_runs": recent_runs_summary,
        "workbuddy_models": wb_catalog,
        "alerts": alerts,
    }


def send_weekly_email(report: dict[str, Any], skip_email: bool) -> None:
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "465").strip() or "465")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASS", "").strip()
    to_addr = os.environ.get("SMTP_TO", "").strip()

    missing = [k for k, v in (("SMTP_HOST", host), ("SMTP_USER", user), ("SMTP_PASS", password), ("SMTP_TO", to_addr)) if not v]
    if missing:
        raise RuntimeError(f"Missing required SMTP environment variables: {', '.join(missing)}")

    if skip_email:
        print(f"SKIP_EMAIL_SMOKE_OK: SMTP secrets verified non-empty ({len(missing)} missing).")
        return

    wb = report["workbuddy_models"]
    wb_summary = (
        f"首轮旗舰 {wb['primary']} + 跨厂商二轮精审 {wb.get('audit_model', 'minimax-m4')} / "
        f"兜底 {wb['fallback']}（思考={wb['effort']}, 上下文={wb['context_window']}, Token={wb['token_status']}）"
    )
    custom_subject = os.environ.get("CUSTOM_SUBJECT", "").strip()
    custom_note = os.environ.get("CUSTOM_NOTE", "").strip()
    alert_text = "\n".join(report["alerts"]) if report["alerts"] else "✅ 本周全链路运行正常（站点 200、Actions 健康、内容持续更新）。"
    tag = "⚠️ 提醒" if report["alerts"] else "✅ 正常"
    subject = custom_subject or f"【SelfHostCalc 周日巡检 · {tag}】共 {report['total_guides']} 篇工具页 | Stars {report['stars']} | 近7天提交 {report['recent_7d_guide_commits']}"

    note_plain = f"\nAntigravity 代码级自愈说明：\n{custom_note}\n" if custom_note else ""
    note_html = (
        f'<div style="margin:12px 0;padding:12px 14px;border:1px solid #99f6e4;background:#f0fdfa;border-radius:8px;">'
        f'<strong>Antigravity 代码级自愈说明：</strong><br>{custom_note.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(chr(10), "<br>")}</div>'
        if custom_note
        else ""
    )

    text_body = f"""SelfHostCalc 每周日自动巡检周报（{report['checked_at_utc']}）
{note_plain}
巡检结论：
{alert_text}

核心指标：
- 官网首页：{SITE_URL}（HTTP {report['home_http_code']}）
- Live LLM 定价页：{LLM_PRICING_URL}（HTTP {report['llm_pricing_http_code']}）
- 累计工具计算器页：{report['total_guides']} 篇
- 近 7 天新增/更新提交：{report['recent_7d_guide_commits']} 次
- WorkBuddy 模型策略：{wb_summary}
- GitHub Stars / Forks：{report['stars']} / {report['forks']}
- GitHub 14天浏览量：{report['views_14d']}（独立访客：{report['uniques_14d']}）
- 近 10 次 Actions 失败数：{report['failed_runs_last_10']}
"""

    alerts_html = "".join(f"<li><strong>{a}</strong></li>" for a in report["alerts"]) or "<li>✅ 本周全链路运行正常。</li>"
    html_body = f"""<html><body style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;line-height:1.65;color:#111827;max-width:700px;margin:0 auto;padding:20px;">
<h2 style="margin-top:0;color:#0f766e;">SelfHostCalc 每周日自动巡检周报</h2>
<p style="color:#6b7280;font-size:13px;">巡检时间（UTC）：{report['checked_at_utc']}</p>
{note_html}
<ul>{alerts_html}</ul>
<table style="border-collapse:collapse;width:100%;margin-top:12px;">
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>官网 / 定价页状态</strong></td><td style="padding:8px;border:1px solid #e5e7eb;"><a href="{SITE_URL}">首页</a> (HTTP {report['home_http_code']}) · <a href="{LLM_PRICING_URL}">LLM比价页</a> (HTTP {report['llm_pricing_http_code']})</td></tr>
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>累计工具计算器页</strong></td><td style="padding:8px;border:1px solid #e5e7eb;">{report['total_guides']} 篇（近 7 天提交：{report['recent_7d_guide_commits']} 次）</td></tr>
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>WorkBuddy 模型与授权</strong></td><td style="padding:8px;border:1px solid #e5e7eb;">{wb_summary}</td></tr>
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>GitHub Stars / Forks</strong></td><td style="padding:8px;border:1px solid #e5e7eb;">{report['stars']} / {report['forks']}</td></tr>
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>GitHub 14 天流量</strong></td><td style="padding:8px;border:1px solid #e5e7eb;">{report['views_14d']} views / {report['uniques_14d']} uniques</td></tr>
  <tr><td style="padding:8px;border:1px solid #e5e7eb;"><strong>近 10 次 Actions 失败数</strong></td><td style="padding:8px;border:1px solid #e5e7eb;">{report['failed_runs_last_10']}</td></tr>
</table>
</body></html>"""

    msg = email.message.EmailMessage()
    msg["From"] = f"SelfHostCalc Patrol <{user}>"
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=user.split("@")[-1])
    msg.set_content(text_body, subtype="plain", charset="utf-8")
    msg.add_alternative(html_body, subtype="html", charset="utf-8")

    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) as server:
        server.login(user, password)
        server.send_message(msg)
    print("WEEKLY_EMAIL_SENT_OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="Weekly SelfHostCalc CI health and email reporter.")
    parser.add_argument("--skip-email", action="store_true", help="Print JSON report and verify env vars without sending email.")
    args = parser.parse_args()
    report = gather_report()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    send_weekly_email(report, skip_email=args.skip_email)
    return 0


if __name__ == "__main__":
    sys.exit(main())
