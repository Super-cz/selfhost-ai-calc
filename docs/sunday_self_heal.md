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
   - **Target Policy (Strict Daily Credit Budget `< 150` credits/day, target `~70–115` credits/day across 2 guides/day)**:
     - Pass-1 Primary model: cost-efficient flagship coding/agent reasoning model with credit multiplier **`0 < credits <= 0.40x`** (currently `minimax-m4` at `x0.35`, `1M` input, `128K` output). NEVER switch to `> 0.40x` models (such as `0.69x` or `0.97x`) unless daily task count is correspondingly lowered so daily spend stays strictly `< 150` credits/day!
     - Pass-2 SRE Audit & Fallback model: fast 1M-context reasoning Flash model with credit multiplier **`0 < credits <= 0.15x`** (currently `kimi-k3.2-flash` at `x0.10`, secondary fallback `deepseek-v4.1-flash` at `x0.11`).
     - Both models MUST keep `effort = "high"`, `context_window = "1m"`, `supportsToolCall = true`, `supportsReasoning = true`, `--disallowedTools WebFetch,WebSearch`, and positive credit multiplier (`credits > 0`, never free `x0.00`).
4. If a clearly better flagship model is available:
   - Update `config/pipeline.json` (`primary`/`fallback`, `evaluated_at_utc`, `evaluation_note`, `known_model_ids`) and `.github/workflows/workbuddy-generate.yml` defaults.
   - Commit, push to `main`, and trigger a 1-task smoke verification (`gh workflow run workbuddy-generate.yml -R Super-cz/selfhost-ai-calc -f tasks_to_run=1`) to confirm the upgraded model produces a `VALIDATION_OK` + `PUBLISHED_OK` guide cleanly.
5. If new models appeared in `new_models` but were evaluated as NOT better than current primary/fallback, update `known_model_ids` and `evaluated_at_utc` in `config/pipeline.json` and push so they are not repeatedly flagged.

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
