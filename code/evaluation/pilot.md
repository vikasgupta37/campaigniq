# Live pilot report

Executed one sample request, case_02, with four development attempts.
Total API cost USD 0.1864346, within the approved USD 0.25 cap.
Calls 32, input tokens 364911, output tokens 8125.
Provider OpenAI. Model gpt-5.4-mini. Price basis code/.env PRICE_SOURCE, standard rates 0.75 input, 0.075 cached and 4.50 output USD per million.

## Outcome

No accepted final pilot result. The latest candidate books USD 77 for ad_05 in scope_54 and USD 77 for ad_04 in scope_40, leaving USD 17. Numerical checks passed. Latest rationale correctly identifies delivery_20 as the 30-outcome Chicago 18–24 cohort. Model review remains unreliable and produced contradictory objections. One earlier model pass incorrectly attributed Chicago outcomes to a Stockholm delivery and was rejected during engineering review. Archived outputs are diagnostic only.

The final run stopped because remaining headroom could not reserve another request. All attempts and usage metadata remain in .campaigniq/sample/case_02*.
13 automated tests passed after the first fix. The tool-loop regression test passed after the subsequent context changes.
The full scored run and final submission remain pending.
