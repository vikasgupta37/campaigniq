# CampaignIQ
**Every Dollar. A Smarter Decision.**

CampaignIQ turns a client's remaining budget into bookings for eligible ads and scopes. A campaign manager can trace a recommendation from its delivery IDs to the qualifying outcomes, quality limits and signed approvals available on the decision date.

## Setup and commands

Use Python 3.12. Keep this directory named `code` beside the original `dataset` directory. Run these commands from the checkout root in an activated environment.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r code/requirements.txt
python -m pytest code/tests -q
python code/main.py --sample --offline --case-id case_01
python code/main.py --sample --offline
python code/main.py --full --offline
```

The offline path exercises evidence selection, planning, comparison arithmetic, CSV round trips and validation. It writes sample diagnostics under `.campaigniq` and a worked comparison in `code/evaluation/sample.md`. The 500-input check runs in memory. Neither provides semantic verdicts.

For live access, copy `code/.env.example` to `code/.env` privately. Supply OPENAI_API_KEY and accessible OPENAI_REASONING_MODEL, OPENAI_VISION_MODEL and OPENAI_EVALUATOR_MODEL identifiers. Use Responses models supporting function calling, image input and JSON schema respectively. Set MODEL_PRICES_JSON to a JSON object keyed by each model ID with three numbers per array in order of input, cached input and output USD per million tokens. Record the pricing reference in PRICE_SOURCE. Set MAX_RUN_COST_USD to the approved amount for this invocation. It includes prior checkpoint costs on resume. Each fresh run has its own ledger. Conservative reservations include serialized images, so a small cap can block a call before actual spend reaches the cap. MAX_CONCURRENCY, REQUEST_TIMEOUT_SECONDS, MAX_TOOL_CALLS and MAX_CORRECTION_ATTEMPTS control throughput and retries.

Run a paid pilot only within its authorized limit, then inspect .campaigniq/sample/case_01/usage_report.md. Repeat with other sample cases for varied workloads. Estimate the batch from average pilot cost times 500, allowing for different media mixes. Obtain full-run spending approval before starting the scored batch.

```powershell
python code/main.py --sample --case-id case_01
python code/main.py --sample
python code/main.py
python code/main.py --full --resume --concurrency 3
python code/main.py --evaluate-only
python code/package.py code
```

The default command runs all scored requests. Use the resume command after an interruption. Restrict any run with --case-id. Single-case and sample outputs stay in .campaigniq. The full run publishes output.csv at checkout root, per-case JSON in code/traces and both Markdown reports in code/evaluation. --validate aliases --evaluate-only and replays a saved CSV against source data and recorded decisions without additional model calls. Move previous archives aside before packaging.

## How the agent works

The CSV supplies the case objective, cutoff, event, guardrail and remaining budget. The brief supplies campaign context. The request takes precedence for this buy. The read-only SQLite archive indexes case scopes, ad catalog, delivery report, outcome and secondary snapshots, effective limits, test arms and video segments. Specific named reference extracts can access unowned peer scopes. Only eligible campaign inventory enters the rollout.

The Responses orchestrator calls case-bound Python tools to inspect performance, comparisons and media. It can exclude disallowed placements before solving. The optimizer uses cents, pooled raw counts and exact threshold comparisons. For divisible buys, maximize the sum of dollars times historical qualifying outcomes per dollar or net contribution per dollar. Ranking by inverse cost per outcome gives the same efficiency ordering. With nested ceilings the marginal dollar goes to the highest-yield open slot. Indivisible quotes use whole outcomes rounded down. Exclusive bundles are enumerated and evaluated with pooled counts. New overlapping constraint families would require extending the solver.

For example, the offline first sample books USD 110 on ad_13 in scope_29 and USD 55 on ad_12 in scope_110. The USD 15 balance follows from the two limits. The cheaper Boston video has three uninstalls among 25 reviewed customers, exceeding 10%.

OpenCV decodes cards, samples opening and closing frames, selects large changes between thumbnails and adds original timestamps from observed segment ranges or requested windows. Vision results are cached by asset hash, labels, model and prompt. There is no audio transcription. Model output, frame selection across codecs, rate limits and cached assets can change wording, costs and decisions.

Completed comparisons pool delivery counts by recorded arm. The model reviews assignment, language, placement and changed elements to qualify causal claims. The test calculator charges both arms plus setup and adds delivery and lag days. Proposed tests leave today's balance intact.

Validation replays the solver and verifies funded counts, ratios, citations, caps, comparison records and budget. A separate model checks interpretation and feasibility against source material and recorded visual descriptions. Two correction attempts are allowed by default. Failed cases retain diagnostic checkpoints. The independent reviewer shares the vision observations, so missed details can affect both decisions. Free-text restrictions and unusual pricing language need live review. The current offline results cover arithmetic and schema only.

## Development transcript

After closing every contributing conversation, use the original agent_trace_instructions.md. From the checkout root in PowerShell locate the relevant rollouts by date, session ID and checkout. For this chat the desktop workspace identifier is shown below. Confirm the match before staging. Repeat for any other contributing sessions.

```powershell
Get-ChildItem "$env:USERPROFILE\.codex\sessions" -Recurse -Filter "rollout-*01a26b98-567c-7360-81d1-3bbad3f9c57f*.jsonl" | Select-Object FullName
New-Item -ItemType Directory -Force agent-trace/codex
```

If the identifier differs, locate the correct file by checkout and timestamp. Copy only the relevant completed JSONL exports into agent-trace/codex. Redact all copies of the credential in staged user messages and embedded tool results, preserve valid JSON lines, review for private data, and append any omissions and redactions to log.txt. Run `python code/package.py transcript` to build and verify both ZIPs. The scanner can catch common key formats but manual inspection is required. The archive commands never upload files.
