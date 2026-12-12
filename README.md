# CampaignIQ

Every Dollar. A Smarter Decision.

CampaignIQ analyzes campaign evidence, enforces budgets and quality limits, and uses OpenAI tools to produce marketing plans.

## Setup

This repository contains the complete application source, tests, and documentation. Obtain the original challenge inputs before running it.

```powershell
git clone --depth 1 https://github.com/interviewstreet/hackerrank-orchestrate-december26.git challenge-inputs
Copy-Item -Recurse challenge-inputs/dataset dataset
```

Follow [installation and execution instructions](code/README.md). See the [architecture](code/docs/architecture.md) and [requirements checklist](code/docs/requirements_traceability.md).

## Verified results

- 13 automated tests passed.
- All 37 worked sample allocations matched offline.
- 500 input requests passed offline numerical checks.
- The live pilot remains unsuccessful due to unreliable model review. Full scored execution is pending. Read the [pilot report](code/evaluation/pilot.md).

Keep API keys in private code/.env using code/.env.example as a template.
