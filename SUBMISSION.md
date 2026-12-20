# Pramaan: submission summary (UC2, IPO Note and Investment Working automation)

**One line:** Pramaan turns an IPO data package into an audit-ready IPO Investment Working (Excel), IC note draft (Word), exception report and audit trail. **The AI never writes a number**, and every figure is one click from its source page.

**Entry:** solo, Hemanth · **Data:** a fully synthetic case, "Pramaan Demo Instruments Limited" (PDI-SYN). The Tonbo Imaging package was not available to us; onboarding it is configuration only (see the README).

## Deliverables

| Deliverable | File |
|---|---|
| Working prototype: engine, reviewer workbench, tests | `pramaan/`, `web/`, `config/`, `tests/` ([README](README.md) for setup) |
| Recorded walkthrough, 6 min 11 s, voice-narrated with captions | `demo/output/Pramaan_demo.mp4` (subtitles: `Pramaan_demo_narration.srt`) |
| Pitch deck, 12 slides with speaker notes | `deck/Pramaan_pitch.pptx` |
| Sample outputs of the approved version | `demo/output/sample_outputs/`: `IPO_Working_v2.xlsx`, `IC_Note_v2.docx`, `Exception_Report_v2.docx`, `Exceptions_v2.csv`, `Audit_Trail_v2.csv` |

Run it in three commands; no AWS account is needed:

```bash
pip install -r requirements.txt
python -m pramaan.cli demo          # builds the synthetic case and generates v1
python -m pramaan.cli serve         # http://127.0.0.1:8000
```

## How each UC2 criterion is met

These scores are computed live in the workbench's **Overview → Evaluation scorecard**, from an answer key and the audit log. They are for the synthetic case after one review cycle (resolve the conflict, approve the policy, regenerate, approve).

| Criterion (weight) | Target | Result | How it is achieved, and where to check |
|---|---|---|---|
| Extraction accuracy (20%) | ≥ 95% of mandatory fields | **100%** (98/98; 97/98 at v1, while the conflict is open) | The rule locator and Claude both return page + verbatim quote + value as written. Code verifies that the quote is on the page and parses the value. `pramaan/extract.py` |
| Numerical accuracy (20%) | 100% of formula calculations | **100%** (35/35) | Decimal arithmetic. One expression tree produces both the value and the live Excel formula, and the test suite recalculates the Excel file with an independent engine. `pramaan/expr.py`, `pramaan/calc.py`, `tests/test_end_to_end.py` |
| Source traceability (15%) | 100% of material facts | **100%** (110/110) | Every value carries file, page and quote, and the page opens with the value highlighted. Narrative uses only `{{fact:…}}` / `{{calc:…}}` slots. A digit outside a slot (Devanagari digits included) rejects the paragraph. `pramaan/narrative.py` |
| Policy compliance (15%) | All limits tested; breaches and uncertainty flagged | **100%** (10/10 rules, 3 flagged) | Each rule is tested at every price in the band × 100% and 50% allotment, with the clause cited. The headroom solver works in whole lots. The conclusion stays BLOCKED until the policy owner approves the rule-set. `pramaan/policy.py`, `config/policy_rules.yaml` |
| Output completeness (10%) | ≥ 90% of note sections | **100%** (10/10) | IC-note template with MAINBOARD/SME variants. The recommendation fields are left to the Committee. `config/note_template.yaml` |
| Productivity (10%) | ≥ 60% less first-draft time | **92.5% (estimate)** | 65 min assisted vs 871 min manual, from a published task model (`config/productivity.yaml`). Reviewer time is the larger of measured and estimated. It is labelled an estimate until a timed manual baseline is entered. |
| Usability and auditability (10%) | Reviewer can correct, approve, regenerate and inspect history | **100%** | Corrections with mandatory reason, conflict resolution, maker-checker approval, regeneration, version diff, masking by clearance. The SHA-256 hash-chained audit log verifies and exports as CSV. The score counts only what was actually exercised on the case. |

## Design choices that matter for a bank

- **No silent decisions.** Source disagreements, stale snapshots, pages that need OCR and policy ambiguities each become an exception. The exception stays open until a named reviewer resolves it with a rationale.
- **Source data is never edited.** Reviewer decisions are overlays. Regenerating applies them, and the diff shows exactly what changed.
- **The AI is never on the critical path for a number.** If Claude (Amazon Bedrock: Sonnet 5.5 locator and OCR, Opus 5.5 narrative) refuses, truncates or is unavailable, the deterministic path still produces every output. The recorded demo ran in this mode.
- **Within the hackathon guardrails.** Region ap-south-1 and IAM Identity Center sign-in only, with no access keys. Synthetic data only. The LLM budget is capped and responses are cached. The planned compute is one t3.medium.

## Known limitations

- The Bedrock path is implemented but has not been run live: the team-account credentials never arrived.
- The real Tonbo package has not been onboarded. The field label lists will need one tuning pass on the real RHP.
- The productivity score needs a timed manual first draft from the DCM team to move from estimate to measurement.
- The Docker image is defined but has not been built on this machine.
