# CampaignIQ architecture

## System
```mermaid
flowchart LR
 R[Requests] --> A[CampaignIQ]
 D[SQLite and briefs] --> A
 M[Local media] --> A
 A --> V[Validation]
 V --> C[Plans and reports]
```

## Execution
```mermaid
flowchart TD
 S[Validate schema] --> C[Select case and cutoff]
 C --> E[Calculate metrics]
 E --> T[Tool selection]
 T --> B[Optimize cents or enumerate menu]
 B --> P[Compose typed plan]
 P --> Q[Review and checkpoint]
 Q --> F[Verify coverage and publish]
```

## Specialist interaction
```mermaid
sequenceDiagram
 participant A as Orchestrator
 participant B as Brief and performance
 participant M as Media
 participant E as Experimentation
 participant S as Solver
 A->>B: Request and eligible evidence
 B-->>A: Rules, reports and counts
 opt Asset affects approval
 A->>M: Ad ID and windows
 M-->>A: Observed frames
 end
 opt Comparison available
 A->>E: Arm memberships
 E-->>A: Pooled metrics
 end
 A->>S: Reviewed exclusions
 S-->>A: Funds, residual and constraints
```

## Evidence flow
```mermaid
flowchart LR
 Case --> Scope --> Delivery
 Delivery --> Ad
 Delivery --> Reports --> Cutoff --> Counts
 Delivery --> Arms
 Ad --> Frames
 Counts --> Registry
 Arms --> Registry
 Frames --> Registry
 Registry --> Citations
```

## Correction
```mermaid
flowchart TD
 P[Candidate] --> D{Numerical checks}
 D -->|pass| R{Independent review}
 D -->|fail| F[Return errors and previous plan]
 R -->|issue| F
 R -->|accepted| O[Checkpoint]
 F -->|attempt left| P
 F -->|exhausted| X[Failed checkpoint for resume]
```
