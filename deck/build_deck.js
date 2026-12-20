// Builds Pramaan_pitch.pptx from the demo screenshots. Run: node build_deck.js
const path = require("path");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.PPTX_SKILL_DIR
  ? path.join(process.env.PPTX_SKILL_DIR, "scripts/apply_theme.js") : "./apply_theme.js");

const SHOTS = path.resolve(__dirname, "../demo/output/screenshots");
const shot = (n) => path.join(SHOTS, n);
const OUT = path.resolve(__dirname, "Pramaan_pitch.pptx");

const THEME = {
  name: "Pramaan",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "1B2330", lt1: "FFFFFF", dk2: "7A1F3D", lt2: "F5F6F8",
    accent1: "7A1F3D", accent2: "D99A1E", accent3: "1E7B4B", accent4: "0F5FA6", accent5: "B42318", accent6: "667085",
    hlink: "0F5FA6", folHlink: "6B3FA0",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "Pramaan: IPO Note and Investment Working automation";
pres.author = "Hemanth";
const C = pres.SchemeColor;
// C.text1 = ink, C.text2 = maroon, C.background1 = white, C.background2 = light grey
const GOLD = C.accent2, GREEN = C.accent3, BLUE = C.accent4, RED = C.accent5, MUTED = C.accent6;

// ---------------------------------------------------------------- layouts
pres.defineSlideMaster({
  title: "Title dark",
  background: { color: C.text2 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 1.55, w: 6.4, h: 1.3, fontSize: 60, bold: true,
      color: C.background1, fontFace: THEME.headFontFace, valign: "bottom", align: "left", margin: 0 }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.7, y: 3.65, w: 6.0, h: 1.5, fontSize: 22,
      color: C.background1, valign: "top", margin: 0 }, text: "" } },
  ],
});
pres.defineSlideMaster({
  title: "Content",
  background: { color: C.background1 },
  margin: [0.5, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 34, bold: true,
      color: C.text1, fontFace: THEME.headFontFace, valign: "middle", align: "left", margin: 0 }, text: "" } },
    { text: { text: "Pramaan · UC2 IPO Note & Investment Working · synthetic demo case",
      options: { x: 0.6, y: 7.05, w: 8, h: 0.3, fontSize: 10, color: MUTED, margin: 0 } } },
  ],
  slideNumber: { x: 12.2, y: 7.05, w: 0.5, h: 0.3, fontSize: 10, color: MUTED, align: "right" },
});
pres.defineSlideMaster({
  title: "Closing dark",
  background: { color: C.text1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 0.6, w: 11.9, h: 1.0, fontSize: 36, bold: true,
      color: C.background1, fontFace: THEME.headFontFace, align: "left", margin: 0 }, text: "" } },
  ],
});

// ---------------------------------------------------------------- helpers
const shadow = () => ({ type: "outer", color: "1B2330", opacity: 0.18, blur: 8, offset: 3, angle: 90 });
const content = (title, section) => {
  const s = pres.addSlide({ masterName: "Content", sectionTitle: section });
  s.addText(title, { placeholder: "title" });
  return s;
};
function card(s, x, y, w, h, name, fill = C.background2) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill },
    line: { color: fill, width: 0 }, objectName: name });
}
function badge(s, x, y, label, fill = C.text2, d = 0.52) {
  s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: fill }, line: { color: fill, width: 0 },
    objectName: `badge ${label}` });
  s.addText(String(label), { x, y, w: d, h: d, fontSize: 16, bold: true, color: C.background1, align: "center",
    valign: "middle", margin: 0, isTextBox: true, objectName: `badge text ${label}` });
}
function screenshot(s, file, x, y, w, alt) {
  const h = w / 1.6;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: x - 0.06, y: y - 0.06, w: w + 0.12, h: h + 0.12, rectRadius: 0.08,
    fill: { color: C.background1 }, line: { color: "E3E6EB", width: 1 }, shadow: shadow(), objectName: `frame ${alt}` });
  s.addImage({ path: shot(file), x, y, w, h, altText: alt, objectName: `screenshot ${alt}` });
  return h;
}
// a numbered callout: badge + bold head + body
function callout(s, x, y, w, n, head, body, fill = C.text2) {
  badge(s, x, y, n, fill, 0.44);
  s.addText([
    { text: head, options: { bold: true, fontSize: 16, color: C.text1, breakLine: true } },
    { text: body, options: { fontSize: 14, color: C.text1 } },
  ], { x: x + 0.6, y: y - 0.04, w: w - 0.6, h: 1.25, valign: "top", margin: 0, isTextBox: true, paraSpaceAfter: 2,
    objectName: `callout ${n}` });
}

// ================================================================ 1. title
pres.addSection({ title: "Opening" });
let s = pres.addSlide({ masterName: "Title dark", sectionTitle: "Opening" });
s.addText("Pramaan", { placeholder: "title" });
s.addText("प्रमाण · proof", { x: 0.7, y: 2.95, w: 6, h: 0.55, fontSize: 24, color: GOLD, italic: true, margin: 0,
  isTextBox: true, objectName: "meaning" });
s.addText("IPO Note & Investment Working automation, where the AI never writes a number", { placeholder: "body" });
s.addText("AU SFB AI Hackathon · Use case 2 · Solo entry: Hemanth", { x: 0.7, y: 6.55, w: 6.5, h: 0.4, fontSize: 14,
  color: C.background1, margin: 0, isTextBox: true, objectName: "event" });
screenshot(s, "01_overview_v1.png", 7.55, 1.75, 5.2, "Pramaan workbench overview");
s.addNotes("Pramaan means proof. It turns an IPO data package into a first-draft IC note and IPO Working, and every number in them can be proved from a source page. The design rule: the AI never writes a number.");

// ================================================================ 2. problem
pres.addSection({ title: "Problem" });
s = content("Slow first drafts, silent errors", "Problem");
const stats = [["554", "pages in the Tonbo Imaging RHP alone"], ["~14.5 h", "manual first draft (task-model estimate)"],
  ["7+", "sources that can disagree on the same fact"]];
stats.forEach(([v, l], i) => {
  const y = 1.55 + i * 1.75;
  s.addText(v, { x: 0.6, y, w: 3.6, h: 0.9, fontSize: 54, bold: true, color: C.text2, fontFace: THEME.headFontFace,
    margin: 0, isTextBox: true, objectName: `stat ${i}` });
  s.addText(l, { x: 0.6, y: y + 0.9, w: 3.6, h: 0.6, fontSize: 14, color: MUTED, margin: 0, isTextBox: true,
    objectName: `stat label ${i}` });
});
const risks = [
  ["Price-dependent checks", "Market cap and holding limits can pass at the cap price and fail at the floor."],
  ["Allotment uncertainty", "The bank's final holding is unknown when it applies."],
  ["Conflicting sources", "RHP, NSE data, anchor letter and Hindi/English ads disagree."],
  ["Unit and period traps", "₹ million vs ₹ crore; non-comparable stub periods."],
  ["Undefined policy terms", "\"Profitable for three years\": PAT or PBT?"],
  ["Contamination", "Previous notes are format references, not evidence."],
];
risks.forEach(([h, b], i) => {
  const x = 4.7 + (i % 2) * 4.05, y = 1.55 + Math.floor(i / 2) * 1.75;
  card(s, x, y, 3.85, 1.55, `risk ${i}`);
  s.addText([{ text: h, options: { bold: true, fontSize: 16, color: C.text2, breakLine: true } },
    { text: b, options: { fontSize: 14, color: C.text1 } }],
  { x: x + 0.2, y: y + 0.15, w: 3.45, h: 1.25, valign: "top", margin: 0, isTextBox: true, paraSpaceAfter: 4,
    objectName: `risk text ${i}` });
});
s.addNotes("The official bars are 100% numerical accuracy and 100% source traceability. A chatbot that writes numbers cannot guarantee either. The riskiest failures are silent ones: a check that passes at one price and fails at another, or a conflict someone resolved without recording it.");

// ================================================================ 3. core idea
pres.addSection({ title: "Solution" });
s = content("The AI never writes a number", "Solution");
const steps = [
  ["Claude locates", "Returns the page, a verbatim quote and the value as written. Nothing more."],
  ["Code verifies", "The quote must be on that page. A deterministic parser reads the value; a rule-based locator cross-checks."],
  ["Code computes", "Decimal arithmetic. The same expression tree writes each result to Excel as a live formula."],
];
steps.forEach(([h, b], i) => {
  const x = 0.6 + i * 4.15;
  card(s, x, 1.55, 3.85, 2.75, `step ${i + 1}`);
  badge(s, x + 0.25, 1.8, i + 1, i === 0 ? GOLD : C.text2);
  s.addText(h, { x: x + 0.9, y: 1.8, w: 2.8, h: 0.52, fontSize: 20, bold: true, color: C.text1, valign: "middle",
    margin: 0, isTextBox: true, objectName: `step head ${i + 1}` });
  s.addText(b, { x: x + 0.25, y: 2.5, w: 3.35, h: 1.6, fontSize: 15, color: C.text1, valign: "top", margin: 0,
    isTextBox: true, objectName: `step body ${i + 1}` });
  if (i < 2) s.addShape(pres.shapes.CHEVRON, { x: x + 3.9, y: 2.75, w: 0.2, h: 0.36,
    fill: { color: GOLD }, line: { color: GOLD, width: 0 }, objectName: `arrow ${i}` });
});
card(s, 0.6, 4.65, 12.15, 2.05, "number lock", "FBF3E4");
s.addText([
  { text: "Narrative is slot-filled, then number-locked", options: { bold: true, fontSize: 18, color: C.text2, breakLine: true } },
  { text: "Claude may draft prose but may only reference values through slots such as ", options: { fontSize: 15 } },
  { text: "{{fact:pat@latest}}", options: { fontSize: 14, fontFace: "Courier New", color: BLUE } },
  { text: " or ", options: { fontSize: 15 } },
  { text: "{{calc:pe_ratio@high}}", options: { fontSize: 14, fontFace: "Courier New", color: GREEN } },
  { text: ". Code fills each slot from the verified ledger. A paragraph with any digit outside a slot, Devanagari digits included, is rejected and replaced by a deterministic template.", options: { fontSize: 15, breakLine: true } },
], { x: 0.9, y: 4.8, w: 11.6, h: 1.8, valign: "top", margin: 0, color: C.text1, isTextBox: true, paraSpaceAfter: 6,
  objectName: "number lock text" });
s.addNotes("Language understanding is where the model helps: finding the right line in a 500-page RHP, reading a scanned Hindi ad. Correctness is where code is used: verifying, parsing, computing. If the model refuses or fails, the deterministic path still produces every number.");

// ================================================================ 4. architecture
s = content("One pipeline, configured rather than coded", "Solution");
const stages = [
  ["Ingest", "SHA-256, page text, OCR flags"], ["Locate", "rules + Claude, quote verified"],
  ["Reconcile", "source hierarchy, conflicts, staleness"], ["Compute", "37 formulas, 102 results"],
  ["Test policy", "band × allotment, headroom"], ["Assemble", "Excel, Word, CSV, audit"],
];
stages.forEach(([h, b], i) => {
  const x = 0.6 + i * 2.05;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 1.6, w: 1.85, h: 1.75, rectRadius: 0.12,
    fill: { color: i % 2 ? C.text2 : C.text1 }, line: { color: C.text1, width: 0 }, objectName: `stage ${h}` });
  s.addText([{ text: h, options: { bold: true, fontSize: 17, breakLine: true } },
    { text: b, options: { fontSize: 13 } }],
  { x: x + 0.12, y: 1.72, w: 1.61, h: 1.5, color: C.background1, valign: "top", margin: 0, isTextBox: true,
    paraSpaceAfter: 4, objectName: `stage text ${h}` });
});
const rows = [
  ["Reviewer overlays", "Corrections, conflict resolutions, N/A marks and acknowledgements sit on top of source data and never edit it."],
  ["Hash-chained audit", "Every extraction change, override, approval and version is an append-only SHA-256 chained event."],
  ["Configuration", "fields.yaml (~70 fields), metrics.yaml, policy_rules.yaml, note_template.yaml. A new field or clause needs no code."],
];
rows.forEach(([h, b], i) => {
  const y = 3.8 + i * 0.95;
  badge(s, 0.6, y + 0.05, ["R", "A", "C"][i], GOLD, 0.44);
  s.addText([{ text: h + "  ", options: { bold: true, color: C.text2 } }, { text: b, options: { color: C.text1 } }],
    { x: 1.25, y, w: 11.5, h: 0.6, fontSize: 15, valign: "middle", margin: 0, isTextBox: true, objectName: `row ${h}` });
});
s.addText("FastAPI + vanilla JS workbench · SQLite · Python Decimal · Claude on Amazon Bedrock (optional) · 26 automated tests",
  { x: 0.6, y: 6.6, w: 12.1, h: 0.35, fontSize: 12, color: MUTED, margin: 0, isTextBox: true, objectName: "stack" });
s.addNotes("Six stages. Reviewer decisions are overlays: the original extraction is kept, and regenerating applies the decision on top. That is why the diff between versions is exact.");

// ================================================================ 5-7. demo evidence
pres.addSection({ title: "Demo" });
function demoSlide(title, file, alt, items, notes, left = true) {
  const sl = content(title, "Demo");
  const sx = left ? 0.6 : 5.0;
  screenshot(sl, file, sx, 1.55, 7.7, alt);
  const cx = left ? 8.75 : 0.6;
  items.forEach(([h, b], i) => callout(sl, cx, 1.6 + i * 1.7, 3.95, i + 1, h, b, i === 0 ? GOLD : C.text2));
  sl.addNotes(notes);
  return sl;
}
demoSlide("Every value is one click from its page", "03_field_evidence.png", "Field evidence drawer",
  [["Highlighted at source", "The RHP page opens with the row highlighted and the value boxed."],
    ["Parsed by code", "As written: 3,488.72 ₹ million. Canonical: ₹ 348.87 crore."],
    ["110 / 110 traced", "Every value carries file, page and a verbatim quote."]],
  "Click any field: the page renders with the row highlighted. The model never converted the units; the parser did.");
demoSlide("Conflicts are flagged, never silently picked", "04_exceptions_conflict.png", "Exceptions queue",
  [["Two sources disagree", "NSE: 45,71,530 anchor shares. Allocation letter: 45,71,350."],
    ["Evidence to decide", "Shares × price ≠ amount for the NSE figure. The analyst resolves it with a rationale."],
    ["Other flags", "Stale snapshot, scanned ad awaiting OCR, PAT vs PBT ambiguity."]],
  "Pramaan does not pick a winner. It shows both quotes and its own cross-check. The resolution is logged with who, when and why.", false);
demoSlide("Every limit tested across band and allotment", "07_headroom.png", "Application headroom",
  [["Price-band sweep", "Market cap fails at the floor price and passes at the cap: CONDITIONAL."],
    ["Headroom in lots", "Largest compliant application: 5,977 lots, ₹ 8.80 crore, bound by clause 5.2(b)."],
    ["No silent conclusion", "BLOCKED until the policy owner approves the encoded rule-set."]],
  "Each rule is evaluated at every price in the band and at 100% and 50% allotment. The headroom solver searches whole lots. This is a compliance status, not an investment recommendation.");

// ================================================================ 8. governance
pres.addSection({ title: "Governance" });
s = content("Maker-checker, history and need-to-know", "Governance");
const gw = 5.9;
const gh = screenshot(s, "09_approved_diff.png", 0.6, 1.55, gw, "Approval and version diff");
screenshot(s, "12_viewer_headroom_masked.png", 6.85, 1.55, gw, "Viewer with masked values");
s.addText([{ text: "Approval and version diff. ", options: { bold: true } },
  { text: "The generator of a version cannot approve it. The diff shows exactly what changed." }],
{ x: 0.6, y: 1.65 + gh, w: gw, h: 0.85, fontSize: 14, color: C.text1, valign: "top", margin: 0, isTextBox: true,
  objectName: "caption approval" });
s.addText([{ text: "Masking by clearance. ", options: { bold: true } },
  { text: "A PUBLIC-clearance viewer sees no exposure data, headroom or policy documents." }],
{ x: 6.85, y: 1.65 + gh, w: gw, h: 0.85, fontSize: 14, color: C.text1, valign: "top", margin: 0, isTextBox: true,
  objectName: "caption masking" });
card(s, 0.6, 5.85, 12.1, 0.9, "audit card", "E6F4EC");
badge(s, 0.85, 6.08, "✓", GREEN, 0.44);
s.addText([{ text: "Audit chain verified. ", options: { bold: true, color: GREEN } },
  { text: "125 append-only events, each SHA-256 linked to the previous one; exportable as CSV for the auditors.", options: { color: C.text1 } }],
{ x: 1.5, y: 5.95, w: 11.0, h: 0.7, fontSize: 15, valign: "middle", margin: 0, isTextBox: true, objectName: "audit text" });
s.addNotes("Four roles: analyst (maker), reviewer (checker), policy owner, read-only viewer. Everything a user does lands in the hash-chained audit log, which verifies end to end and exports as CSV.");

// ================================================================ 9. scorecard
pres.addSection({ title: "Results" });
s = content("Scored against the UC2 criteria", "Results");
const hdr = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text1 } } });
const ok = (t) => ({ text: t, options: { bold: true, color: GREEN } });
const est = (t) => ({ text: t, options: { bold: true, color: GOLD } });
const rowsT = [
  [hdr("Criterion"), hdr("Weight"), hdr("Target"), hdr("Result on the synthetic case"), hdr("")],
  ["Extraction accuracy", "20%", "≥ 95% of mandatory fields", "98 / 98 after review (97 at v1)", ok("100%")],
  ["Numerical accuracy", "20%", "100% of formula calculations", "35 / 35; Excel recalculated independently", ok("100%")],
  ["Source traceability", "15%", "100% of material facts", "110 / 110 values with file, page and quote", ok("100%")],
  ["Policy compliance", "15%", "All limits tested, breaches flagged", "10 / 10 rules, 3 flagged, clause cited", ok("100%")],
  ["Output completeness", "10%", "≥ 90% of note sections", "10 / 10 sections; Working, note, exceptions, audit", ok("100%")],
  ["Productivity", "10%", "≥ 60% less first-draft time", "65 min assisted vs 871 min manual (estimate)", est("92.5% est.")],
  ["Usability and auditability", "10%", "Correct, approve, regenerate, history", "All exercised; audit chain verified", ok("100%")],
];
s.addTable(rowsT, { x: 0.6, y: 1.5, w: 12.1, colW: [2.6, 0.9, 3.0, 4.35, 1.25], fontSize: 14, color: C.text1,
  border: { type: "solid", pt: 0.75, color: "E3E6EB" }, rowH: 0.52, valign: "middle", margin: [0, 0.1, 0, 0.1],
  objectName: "scorecard" });
s.addText("Productivity uses a published task model until the DCM team times a manual first draft; reviewer time counts the larger of measured and estimated effort.",
  { x: 0.6, y: 5.95, w: 12.1, h: 0.6, fontSize: 12, color: MUTED, italic: true, margin: 0, isTextBox: true,
    objectName: "productivity note" });
s.addNotes("The scorecard is computed live in the app from an answer key and the audit log. The productivity figure is marked as an estimate on purpose: the method is in config/productivity.yaml and a timed baseline replaces it.");

// ================================================================ 10. outputs
s = content("Four audit-ready outputs per version", "Results");
screenshot(s, "10_ic_note.png", 5.0, 1.55, 7.7, "IC note draft");
const outs = [["IPO Investment Working", "Excel. 96 live formulas, each beside the engine value with a ✓ check."],
  ["IC note draft", "Word. Facts and calculations slot-filled and cited; recommendation left to the Committee."],
  ["Exception report", "Word and CSV. Conflicts, gaps, stale data, policy flags, resolutions."],
  ["Audit trail", "CSV. Source file, page, before and after, reviewer, rationale, hash."]];
outs.forEach(([h, b], i) => callout(s, 0.6, 1.6 + i * 1.3, 4.1, i + 1, h, b, i === 0 ? GOLD : C.text2));
s.addNotes("Each version writes all four files. The IC note leaves the recommendation fields empty: Pramaan supports the decision and never makes it.");

// ================================================================ 11. AWS & safety
s = content("Built for the hackathon AWS guardrails", "Results");
const cols = [
  ["On the team AWS account", [
    "Claude Sonnet 5.5 on Bedrock: second locator and OCR of scanned pages",
    "Claude Opus 5.5 on Bedrock: narrative drafting inside slots",
    "ap-south-1, IAM Identity Center sign-in only, no access keys",
    "One t3.medium, about $11 for 10 days; LLM budget cap and disk cache"]],
  ["Safe by design", [
    "Refusal, truncation or error falls back to the deterministic path",
    "Runs fully offline: every number is produced without the model",
    "Synthetic data only in the sandbox; masking by clearance",
    "No investment recommendation; a human approves every version"]],
];
cols.forEach(([h, items], i) => {
  const x = 0.6 + i * 6.15;
  card(s, x, 1.55, 5.95, 3.75, `column ${i}`);
  s.addText(h, { x: x + 0.3, y: 1.75, w: 5.35, h: 0.5, fontSize: 20, bold: true, color: C.text2, margin: 0,
    isTextBox: true, objectName: `column head ${i}` });
  s.addText(items.map((t, j) => ({ text: t, options: { bullet: true, breakLine: j < items.length - 1 } })),
    { x: x + 0.3, y: 2.4, w: 5.35, h: 2.75, fontSize: 16, color: C.text1, valign: "top", margin: 0,
      paraSpaceAfter: 10, isTextBox: true, objectName: `column list ${i}` });
});
s.addText("Status: the Bedrock path is implemented and falls back safely; the live run awaits team-account access.",
  { x: 0.6, y: 5.6, w: 12.1, h: 0.4, fontSize: 13, color: MUTED, italic: true, margin: 0, isTextBox: true,
    objectName: "bedrock status" });
s.addNotes("Claude improves confidence and readability; it is never on the critical path for a number. The demo you saw ran in deterministic mode.");

// ================================================================ 12. closing
pres.addSection({ title: "Next steps" });
s = pres.addSlide({ masterName: "Closing dark", sectionTitle: "Next steps" });
s.addText("To the Tonbo case with configuration, not code", { placeholder: "title" });
const next = [["Load the Tonbo package", "Create the case, upload RHP, filings and ads; tune field labels."],
  ["Encode the real policy", "Clause numbers and quotes into policy_rules.yaml; owner approves."],
  ["Time the manual baseline", "One timed first draft with DCM replaces the productivity estimate."],
  ["Switch on Claude", "Bedrock cross-check, OCR and narrative on the team account."]];
next.forEach(([h, b], i) => {
  const x = 0.7 + i * 3.05;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 2.0, w: 2.85, h: 2.6, rectRadius: 0.12, fill: { color: "2A3442" },
    line: { color: "2A3442", width: 0 }, objectName: `next ${i}` });
  badge(s, x + 0.25, 2.25, i + 1, GOLD, 0.48);
  s.addText([{ text: h, options: { bold: true, fontSize: 17, breakLine: true } }, { text: b, options: { fontSize: 14 } }],
    { x: x + 0.25, y: 2.9, w: 2.4, h: 1.6, color: C.background1, valign: "top", margin: 0, paraSpaceAfter: 6,
      isTextBox: true, objectName: `next text ${i}` });
});
s.addText("Every number traceable. Every decision logged.", { x: 0.7, y: 5.25, w: 11.9, h: 0.7, fontSize: 28, italic: true,
  color: GOLD, fontFace: THEME.headFontFace, margin: 0, isTextBox: true, objectName: "tagline" });
s.addText("Demo video: demo/output/Pramaan_demo.mp4 · Run locally: python -m pramaan.cli demo && python -m pramaan.cli serve",
  { x: 0.7, y: 6.5, w: 11.9, h: 0.4, fontSize: 12, color: "C9CED6", margin: 0, isTextBox: true, objectName: "links" });
s.addNotes("Onboarding the real case is configuration: the case, the documents, field labels and the policy file. Thank you.");

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote " + OUT);
})();
