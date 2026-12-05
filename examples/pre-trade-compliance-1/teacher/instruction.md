From: Chief Compliance Officer, Pennsylvania Public School Employees' Retirement System (PSERS)
To: Compliance Manager
Subject: Technical specification and design for a prioritized pre-trade compliance rule engine

The Board of Trustees adopted the revised Investment Policy Statement on October 23, 2025. Our policy framework now covers asset-allocation targets and ranges, public- and private-market manager concentration limits, statutory fiduciary and Northern Ireland requirements, derivatives and leverage controls, liquidity monitoring, securities lending and Rule 2a-7 cash constraints. Compliance needs these policy-level requirements embedded in a prioritized automated pre-trade rule engine that returns complete violation diagnostics to advisers and operates within explicit latency targets.

Please prepare the technical specification and design package as a single editable document named psers_pretrade_compliance_rule_engine_specification.docx. It will be the controlled design artifact used by Compliance and the Investment Office to configure, test and obtain sign-off on the engine, so it must be implementation-ready.

The document must contain, at a minimum:

1. Purpose, scope and exclusions. Define the policy-level rule universe, the users and the adviser-facing pre-trade workflow, and state the exclusions: household aggregation, security-level sector/industry/country limits sourced from manager guidelines (these remain with the external investment compliance service), order-blotter replay and current watch-list screening cannot be built from the available public record.

2. Rule taxonomy and rule register. For every rule, give a unique ID, governing source and citation, precise parameter set, evaluation trigger, required data inputs, priority tier, block classification and diagnostic code. Cover:
- IPS asset-class targets, ranges and rebalancing triggers, including the quarterly toggle and rounding convention;
- public-market single active manager limits, passive-manager exceptions;
- private-market authorized limits, per-investment limits, commingled-vehicle limits and single-manager aggregate exposure limits;
- statutory prudence, exclusive-control and Northern Ireland annual-determination requirements;
- derivatives categories, the speculative-use prohibition, asset-allocation versus strategy leverage, net leverage, borrowing approval, counterparty rating, QIR and swap-dealer requirements;
- liquidity monitoring, contingency overrides and notification requirements;
- securities-lending eligibility and collateral requirements; and
- SEC Rule 2a-7 maturity, WAM, WAL and government money-market-fund constraints for cash.

3. Rule priority ordering and conflict resolution. Provide a total ordering across statutory, IPS, policy and monitoring rules, with escalation logic where multiple rules apply to one proposed action.

4. Block classifications. Define and distinguish hard block, soft block/advisory and monitoring/exception-only outcomes, with decision criteria and examples, including treatment of existing over-limit exposures and NAV-growth-driven breaches.

5. Caching architecture and latency design. Specify cache layers, keys, refresh and invalidation triggers, data-staleness handling and a latency budget by rule tier, with fail-safe behavior when required data are missing or stale.

6. Diagnostic output specification. Specify the complete adviser-facing response schema: rule ID, severity/block class, source citation, observed value versus limit, measurement period, involved account/manager/security, explanation, remediation guidance, timestamp, engine version and override status.

7. Data model and sourcing. Identify authoritative sources and refresh cadence for Fund NAV, asset allocation, manager roster, holdings, reference data and derived exposures, including treatment of conflicting or stale sources.

8. Calibration and validation appendix. Report the results of running the violation diagnostics against the FY2025 year-end asset listing and the June 2026 Form 13F, using the June 2026 asset allocation as current-policy context. Include reconciliations of overlapping figures across those documents and identify data gaps that prevent a rule from being tested.

9. Implementation roadmap and controls. Cover phased build, testing, change control, sign-off and ongoing monitoring.

Use the workspace documents as the sole authority for rule parameters and citations; do not assume limits that are not stated there. Where a policy requirement cannot be implemented with the available data, state the gap and the required control behavior.

The files for this work are in /workspace, your working directory. Save each deliverable in /workspace/output/ with exactly the filename requested.
