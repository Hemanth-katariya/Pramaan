# Pramaan: IPO Note and Investment Working automation (UC2)

Pramaan turns an IPO data package into a first-draft **Investment Committee note** (Word) and an **IPO Investment Working** (Excel with live formulas). Every number in either file can be traced to a file, a page and a verbatim quote.

**Design rule: the AI never writes a number.**

- Claude locates values: page, verbatim quote and the value as written.
- Code checks that the quote is on the page, then parses the value deterministically.
- A rule-based locator cross-checks Claude's result.
- All calculations are deterministic Decimal arithmetic. Each one is also written to Excel as a live formula.
- AI narrative may only reference facts and calculations through slots such as `{{fact:pat@latest}}` or `{{calc:pe_ratio@high}}`.
- If a paragraph contains a digit outside a slot (Devanagari digits included), it is rejected and replaced by a deterministic template.

> The bundled case **"Pramaan Demo Instruments Limited" (PDI-SYN) is entirely synthetic**: fictional company, fictional policy, every page watermarked. It exists so the system runs end to end before the real (Tonbo Imaging) data package is cleared for use. See [Onboarding the real data package](#onboarding-the-real-data-package).

## Quick start (local, no AWS needed)

```bash
python -m venv .venv && .venv/Scripts/activate        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8            # Windows consoles need this to print ₹
python -m pramaan.cli demo                            # generate, ingest and run the synthetic case → v1
python -m pramaan.cli serve --port 8000               # open http://127.0.0.1:8000
python -m pytest -q tests                             # 26 tests, including an independent Excel recalculation
```

Outputs per version are written to `data/cases/<CASE>/v<N>/`:

- `IPO_Working_vN.xlsx`
- `IC_Note_vN.docx`
- `Exception_Report_vN.docx`
- `Exceptions_vN.csv`
- `Audit_Trail_vN.csv`
- `result.json`

## Submission material

| Item | Where |
|---|---|
| Submission write-up (criteria mapped to evidence) | [SUBMISSION.md](SUBMISSION.md) |
| Pitch deck (12 slides, speaker notes) | `deck/Pramaan_pitch.pptx`; rebuild with `cd deck && npm install && node build_deck.js` |
| Recorded walkthrough (6 min 11 s, voice-narrated with on-screen captions) | `demo/output/Pramaan_demo.mp4`; narration script and subtitles in `demo/output/Pramaan_demo_narration.srt`; screenshots in `demo/output/screenshots/` |

Re-record the walkthrough at any time. It uses a throwaway data directory, so `data/` is untouched:

```bash
pip install -r requirements-dev.txt
python demo/record_demo.py            # installed Microsoft Edge; --browser chrome also works
```

## Five-minute demo script

| Step | Who (user selector) | What to show |
|---|---|---|
| 1 | DCM Analyst | **Overview**: v1 is generated in ~2 s. Extraction is 99%, numerical accuracy, traceability and completeness are 100%, and the conclusion is **BLOCKED**: the policy rule-set is still DRAFT. |
| 2 | Analyst | **Fields & evidence** → *Revenue from operations FY2026*: the RHP page opens with the row highlighted and the exact value boxed. Show "as written 3,488.72 ₹ million (page statement)" next to the canonical ₹ 348.87 crore. |
| 3 | Analyst | **Exceptions**. The NSE snapshot says 45,71,**530** anchor shares; the allocation letter says 45,71,**350**. Pramaan does not pick one. Its own cross-check (anchor shares × price ≠ amount) shows that the NSE figure is the wrong one. Also visible: the stale snapshot (107 h old), the scanned newspaper ad needing OCR, and the policy ambiguity (PAT vs PBT). |
| 4 | Analyst | Resolve the conflict with *use this* on the allocation letter and give a rationale. |
| 5 | Policy Owner | **Policy compliance**: approve rule-set SYNTH-2026.1. Each rule shows every price in the band × allotment. R2 fails at the floor price. R6 fails at 100% allotment. Headroom is 5,977 lots (₹ 8.80 crore), bound by clause 5.2(b). |
| 6 | Analyst | **Regenerate** → v3. Extraction 100%, conclusion **COMPLETE**. The diff shows exactly what changed. |
| 7 | DCM Reviewer | **Outputs & approval**: an analyst cannot approve their own version (maker-checker). The reviewer approves. Download the Excel: every calculation is a live formula with a ✓ check. |
| 8 | Read-only Viewer | Confidential exposure data (CME, application amount, headroom) is masked, and the policy and CME documents are not viewable. |
| 9 | Any | **Audit trail**: the hash chain verifies. Export the CSV. |

## How it works

```
documents ─► ingest (sha256, page text, OCR flag) ─► section router (RHP running headers)
          ─► locators: rules + Claude (Bedrock) ─► verify quote on page ─► deterministic parse
          ─► ledger: source hierarchy, rounding-aware agreement, CONFLICT / STALE / LOW_CONFIDENCE
          ─► reviewer overlays (corrections, resolutions, N/A, acks) - never edits to source data
          ─► calculations (one AST → Decimal result + Excel formula) ─► policy engine (band × allotment, headroom)
          ─► note assembly (slot-filled narrative + number lock) ─► Excel / Word / CSV ─► hash-chained audit
```

| Module | Role |
|---|---|
| `config/fields.yaml` | ~70 fields: labels to find, unit, criticality, allowed sources, RHP sections |
| `config/metrics.yaml` | ~38 formulas in a small expression language (`x[t]`, `x[t-1]`, `x[latest]`, `rounddown`, `min`, `max`) |
| `config/policy_rules.yaml` | Policy rules with clause reference, clause quote, interpretation and ambiguity notes, plus scenarios |
| `config/note_template.yaml` | IC-note sections, MAINBOARD/SME variants, narrative guidance and slot templates |
| `pramaan/extract.py` | Rule locator, Claude locator, quote verification, cross-check |
| `pramaan/reconcile.py` | Ledger: hierarchy, conflicts, staleness, reviewer overlays |
| `pramaan/calc.py`, `expr.py` | Calculation engine and Excel formula translation |
| `pramaan/policy.py` | PASS / FAIL / CONDITIONAL / MANUAL_REVIEW per scenario; headroom solver |
| `pramaan/narrative.py` | Slot resolver, number lock, Claude narrative (optional) |
| `pramaan/render_excel.py`, `render_word.py` | Outputs |
| `pramaan/store.py` | SQLite: cases, documents, decisions, versions, approvals, append-only audit chain |
| `pramaan/api.py`, `web/` | Reviewer workbench (FastAPI + vanilla JS, no build step) |
| `pramaan/evaluate.py` | Scorecard against the UC2 evaluation criteria and an answer key |

Fields, formulas, rules and the note template are all configuration. Adding a field or a policy clause needs no code change.

## Enabling Claude on Amazon Bedrock

Pramaan runs fully offline with `provider: none`. Claude adds three things:

- a second locator for every field, which raises confidence when it agrees with the rule locator;
- vision OCR for scanned pages, such as Hindi-language newspaper ads;
- narrative drafting.

```bash
aws configure sso                 # IAM Identity Center + MFA, as in the hackathon manual (no access keys)
aws sso login --profile <profile>
export AWS_PROFILE=<profile> AWS_REGION=ap-south-1 PRAMAAN_LLM_PROVIDER=bedrock PRAMAAN_LLM_BUDGET_USD=25
python -m pramaan.cli run PDI-SYN
```

- **Model IDs** are set in `config/settings.yaml` (`llm.models`): Sonnet 5.5 for extraction and OCR, Opus 5.5 for narrative. In the Bedrock console *Model catalog*, check that the models are enabled for the team account and region. If the console lists an inference-profile ID, use that ID instead.
- **Spend** is logged to `data/llm_usage.jsonl` and capped by `budget_usd`. Responses are cached on disk by prompt hash, so re-runs cost nothing.
- **Refusals and failures.** If the model refuses, truncates or fails, the deterministic path is used: rule extraction and template narrative. No number ever depends on the model.

## Onboarding the real data package

1. **Create the case** in the UI (*+ New case*) or the CLI. Set the period headers exactly as the RHP prints them; the stub period usually needs an alias:

   ```bash
   python -m pramaan.cli create TONBO "Tonbo Imaging India Limited" --latest-fy 2025 --stub-id H1FY2026 --stub-months 6 --stub-alias "September 30, 2025" --as-of "<ISO time of the anchor day, e.g. 2025-09-26T20:00:00+05:30>"
   ```

2. **Upload each file** with its type. Mark the policy and CME files `CONFIDENTIAL`. Give exchange or market snapshots a `retrieved_at` time.

   Types: `RHP`, `EXCHANGE_FILING`, `ISSUER_AD`, `LM_FILING`, `ANCHOR_FILING`, `RATING_RATIONALE`, `POLICY`, `CME_SUMMARY`, `PUBLIC_SNAPSHOT`, `PREVIOUS_NOTE`, `TEMPLATE`.

3. **Encode the bank's policy** in `config/policy_rules.yaml`. Use the real clause numbers and quotes, and bump `policy.version`. The policy owner then approves it in the UI.
4. **Align field labels with the sample Working.** If the sample Working uses different labels, add them to the `find:` list of the field in `config/fields.yaml`.
5. **Build the answer key** from the bank's sample Working and IC note, then score with `python -m pramaan.cli score TONBO --key answer_key.csv`.
   - Columns: `kind,id,key,expected,unit`.
   - `kind` is `field` or `metric`. `key` is the period or scenario key, such as `FY2025` or `price=high`.
   - `expected` is in canonical units: rupees, shares, or fractions for percentages.
6. **Record the productivity baseline.** Time a manual first draft with the DCM team and enter the minutes in the case settings. The productivity criterion is scored against that number. Until then it uses the task model in `config/productivity.yaml` and shows the result as an estimate. Reviewer time is the larger of the time measured from the audit log (first version to approval) and the estimate (open exceptions plus a read-through), so a quick demo cannot inflate the score.

## Deploying on the hackathon AWS account (within the guardrails)

- **Compute:** one `t3.medium` EC2 instance in `ap-south-1`, tagged `Owner` and `Project`. Run `docker compose up -d`.
  - Use an EC2 instance role with only `bedrock:InvokeModel*` permissions.
  - If role creation is blocked, mount the SSO profile cache instead (see `docker-compose.yml`).
- **Access:** the app binds to `127.0.0.1`. Reach it with an SSH tunnel or SSM port forwarding. Do not use a load balancer, NAT gateway, OpenSearch, SageMaker or EKS.
- **Storage:** SQLite and files live on the instance volume. For backups, use a private S3 bucket with default encryption and no public access.
- **Secrets:** none are needed with SSO or an instance role. Anything else goes in Parameter Store.
- **Data:** synthetic or cleared public data only, as the manual requires.
- **Cost:** t3.medium is about $0.045/h, so roughly $11 for 10 days. Bedrock for the full Tonbo RHP is a few dollars with caching. Total stays well under the $100 team budget. Stop the instance when not in use.

## Honest status

| Area | Status |
|---|---|
| Ingestion, extraction (rules), reconciliation, calculations, policy, headroom, note, Excel/Word, audit, workbench | Built and tested end to end on the synthetic case (`tests/`, 26 passing) |
| Excel formula parity | Verified by recalculating the Working with an independent engine (`formulas`): every ✓ check holds |
| Claude locator, OCR and narrative on Bedrock | Implemented, but not yet exercised against a live Bedrock endpoint. Needs SSO access and model enablement on the team account. |
| Real Tonbo data package | Not yet received. Label lists in `fields.yaml` will need a tuning pass on the real RHP. |
| Productivity score | Scored against a published task model (`config/productivity.yaml`) and marked *est.* until the DCM team times a manual first draft |
