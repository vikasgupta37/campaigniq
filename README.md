# CampaignIQ

Every Dollar. A Smarter Decision.

CampaignIQ analyzes campaign evidence, enforces budgets and quality limits, and uses OpenAI tools to produce marketing plans.

## Architecture

```mermaid
flowchart TB
    A[Marketing request] --> B[CampaignIQ orchestrator]
    B --> C[Brief and performance analysis]
    B --> D[Creative analysis]
    B --> E[Experiment analysis]
    F[(Read-only SQLite reports)] --> C
    F --> E
    G[Campaign briefs] --> C
    H[Ad copy, images and video frames] --> D
    C --> I[Case evidence at decision date]
    D --> I
    E --> I
    I --> J[Budget optimizer]
    J --> K[Campaign plan]
    K --> L[Numeric checks and independent AI review]
    L --> M[Validated CSV, traces and usage reports]
    classDef focus fill:#164e63,color:#fff,stroke:#0891b2
    class B,J,L focus
```

## Workflow

```mermaid
flowchart TD
    A[Load request and client brief] --> B[Filter reports by decision date]
    B --> C[Calculate outcomes and check eligibility]
    C --> D{More evidence needed?}
    D -->|Yes| E[Inspect performance, creatives or test arms]
    E --> D
    D -->|No| F[Allocate within spend and quality limits]
    F --> G[Explain allocations and any unused budget]
    G --> H{Numerical checks pass?}
    H -->|Yes| I{AI reviewer finds errors?}
    H -->|No| J{Corrections remaining?}
    I -->|Yes| J
    J -->|Yes| K[Return errors to orchestrator]
    K --> D
    J -->|No| L[Save failed case for resume]
    I -->|No| M[Save accepted case and warnings]
    M --> N[Check full coverage and publish output]
```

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
