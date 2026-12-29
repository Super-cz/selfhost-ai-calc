# SelfHostCalc Sunday Self-Healing & Model Evaluation Runbook

This runbook is executed every Sunday at `09:15 Asia/Shanghai` by an Antigravity Cloud Automation (right after the `09:00 Asia/Shanghai` `Weekly Patrol & Email Digest` GitHub Actions run).

> **Security Rule**: Never commit or print any API tokens, PATs, SMTP credentials, or private email addresses into this repository. All WorkBuddy API checks and email deliveries run inside GitHub Actions using encrypted repository secrets.

---

## Step 1: Sync Repository & Inspect 7-Day CI Health

1. Ensure the repository is cloned and synced to `origin/main`:
   - If `/home/antigravity/Super-cz/selfhost-ai-calc` or `/home/antigravity/selfhost-ai-calc` exists, run `git pull --rebase`.
   - Otherwise run `gh repo clone Super-cz/selfhost-ai-calc /home/antigravity/selfhost-ai-calc`.
2. Inspect the latest 25 GitHub Actions runs:
   ```bash
   gh run list -R Super-cz/selfhost-ai-calc --limit 25 --json databaseId,workflowName,status,conclusion,createdAt,event
   ```
3. Verify the live GitHub Pages site returns HTTP 200:
   ```bash
   curl -sI https://super-cz.github.io/selfhost-ai-calc/ | head -n 5
   curl -sI https://super-cz.github.io/selfhost-ai-calc/llm-pricing/ | head -n 5
   ```
4. **Code-Level Self-Healing**:
   - If any workflow (`WorkBuddy Automated Guide Generator`, `Daily Collect & Benchmark Probe`, `Validate, Build & Deploy GitHub Pages`, `Weekly Patrol & Email Digest`) has `conclusion == "failure"` within the last 7 days:
     - Read logs with `gh run view <run_id> -R Super-cz/selfhost-ai-calc --log`.
     - Identify whether it was a transient network hiccup or a real bug (script exception, validator mismatch, timeout, upstream API schema change, false-positive error detection).
     - Fix real code issues cleanly in `scripts/`, `config/`, or `.github/workflows/`.
     - Validate before pushing:
       ```bash
       python3 -m py_compile scripts/*.py
       python3 scripts/validate_and_build.py --strict
       ```
     - Run a secret check ensuring zero tokens/passwords exist in tracked files, commit cleanly, push to `main`, and trigger the affected workflow via `gh workflow run` to verify it turns `success`.

---

## Step 2: Live WorkBuddy Model Evaluation & Automatic Upgrade

1. Locate the latest completed `Weekly Patrol & Email Digest` run from today (or dispatch one with `skip_email=true` if none ran within the last 12 hours):
   ```bash
   gh run list -R Super-cz/selfhost-ai-calc --workflow=weekly-patrol.yml --limit 1 --json databaseId,status,conclusion,createdAt
   ```
   *(If older than 12 hours, run `gh workflow run weekly-patrol.yml -R Super-cz/selfhost-ai-calc -f skip_email=true` and wait for completion.)*
2. Read the JSON report printed in the run log (`gh run view <run_id> -R Super-cz/selfhost-ai-calc --log`), specifically `workbuddy_models.token_status`, `workbuddy_models.new_models`, and `workbuddy_models.live_models`.
3. Compare live models against `config/pipeline.json` (`workbuddy_models.primary`, `audit_model`, `fallback`, `effort`, `context_window`, `known_model_ids`):
   - **Target Policy (Quality-First: 1 Curated Flagship Guide/Day, `~95–125` credits/day steady state, ZERO timeouts)**:
     - Daily cadence: keep `cruise_daily_tasks = 1` so every credit goes into deep upstream manifest verification and cross-vendor Principal SRE engineering rigor rather than padding article count.
     - Pass-1 Primary model: fast 1M-context / 128K-output frontier reasoning flagship (currently `qwen4-max` Alibaba Qwen4-Max 2.4T at `x0.53`, `effort = "xhigh"`, `context_window = "1m"`).
     - Pass-2 Cross-Vendor Adversarial SRE Audit model: fast 1M-context / 128K-output coding flagship from an independent vendor (currently `minimax-m4` at `x0.35`, `effort = "xhigh"`, `context_window = "1m"`; fallbacks `deepseek-v4-pro` at `x0.51` and `step-5` at `x0.33`).
     - **Hard Timeout-Prevention Rule**: NEVER switch back to slow `32K`-output models that chronically hit 420s–600s timeouts and waste credits (specifically NEVER select `kimi-k3.1-pro` `0.97x` or multimodal vision model `glm-5.4` `0.69x`).
     - All active models MUST satisfy `supportsToolCall = true`, `supportsReasoning = true`, `maxInputTokens >= 960000`, `maxOutputTokens >= 64000`, `0 < credits <= 0.70`, and run with `--tools Read,Write,Edit,Bash --disallowedTools WebFetch,WebSearch,Agent,Task`.
4. If a clearly stronger fast 1M-context / 64K+-output flagship model is released in the catalog:
   - Update `config/pipeline.json` (`primary`/`audit_model`/`fallback`, `evaluated_at_utc`, `evaluation_note`, `known_model_ids`) and `.github/workflows/workbuddy-generate.yml` defaults while keeping daily steady spend around `~100–130` credits/day on 1 flagship guide/day with zero timeouts.
   - Commit, push to `main`, and trigger a 1-task smoke verification (`gh workflow run workbuddy-generate.yml -R Super-cz/selfhost-ai-calc -f tasks_to_run=1`) to confirm the upgraded model produces a `VALIDATION_OK` + `PUBLISHED_OK` guide cleanly.
5. If new models appeared in `new_models` but were evaluated as NOT better than current flagships, update `known_model_ids` and `evaluated_at_utc` in `config/pipeline.json` and push so they are not repeatedly flagged.

---

## Step 3: OAuth Health Check & Proactive Encrypted Email Report

1. Check `workbuddy_models.token_status` and `wb_oauth_expires_utc` in `config/pipeline.json`.
2. If you applied **any code-level fix**, performed **any model upgrade**, or detected **OAuth `http_401` / `< 10` days before expiry**:
   - Trigger an encrypted email report to the owner via GitHub Actions (using repo secrets `SMTP_*`):
     ```bash
     gh workflow run weekly-patrol.yml -R Super-cz/selfhost-ai-calc \
       -f custom_subject="【SelfHostCalc 周日自愈报告】<简短标题>" \
       -f custom_note="<简洁中文说明：修复了什么/升级了什么模型/当前 Token 剩余天数与验证结果>"
     ```
3. Conclude your turn with a concise Chinese summary of the audit, any changes pushed, and overall system health.
