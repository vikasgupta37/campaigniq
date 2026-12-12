# Requirements traceability

|Official requirement or requested control|Implementation|Verification and status|
|---|---|---|
|Case, campaign, budget, decision date and objective|schemas.Request, evidence.Archive|CSV round trip, all inputs loaded|
|Read-only sources, schema discovery and dated snapshots|evidence.latest and Archive.case|cutoff, row order and signed reconciliation tests|
|Eligible market, audience, platform and campaign ownership|strategy.capacity, scope_cap|peer isolation and disabled scope tests|
|Primary outcome, reviewed rate, missing values and windows|strategy.aggregate, passes|pending, zero, denominator, inclusive guardrail and worked examples|
|Shared capacity, signed revisions, discrete quotes and forecasts|strategy.terms, shared, optimize, fixed_menu|shared and discrete tests, independent funded totals|
|Creative details, placement fit, exact citations and peer compatibility|agent.generate, media.inspect_media|local still and video decoding checked, live interpretation pending|
|Completed arms, pooled deliveries, control and treatment|strategy.comparisons, agent.review|arm IDs and deliveries tested, causal review pending|
|Separate proposed test, both fees and timing|agent.Experiment and strategy.feasibility|sample capacity and lag test, live extraction pending|
|Case rationale and reversal conditions|agent.Advice and review|semantic review pending|
|CSV and five JSON arrays, UTF-8, LF, unique ordered IDs|schemas.Plan, main.serialize and readback|sample and 500-input diagnostic round trips|
|Independent evaluation and bounded repairs|evaluation/main.py, main.run|tampering, mock correction, checkpoint and resume tests|
|Model identity, usage and prices|provider.Provider and main.reports|mock SDK accounting checked, actual costs pending|
|Full scored traces, verdicts and usage reports|main.run, package.py code|requires successful live execution|
|Development history and reviewed exports|root log.txt, package.py transcript|log checked, export after session closure|

The official contract controls JSON fields and the remaining case budget. The supplied release uses three objectives and percentage guardrails. The implementation uses a specialized optimizer for the published constraints in place of a general LP dependency. The proposed internal weighting is omitted because a failed hard constraint must block publication.
