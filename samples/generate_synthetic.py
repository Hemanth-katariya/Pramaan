"""Generate a SYNTHETIC IPO case for testing and demonstrating Pramaan end to end.

"Pramaan Demo Instruments Limited" is fictional. Every page carries a SYNTHETIC watermark. The figures are
invented to exercise the hard paths of the UC2 brief:
  * post-issue market cap straddles Rs 2,000 crore across the price band  -> CONDITIONAL
  * NSE post-anchor snapshot transposes two digits of the anchor share count -> CONFLICT (+ failed cross-check)
  * NSE issue snapshot retrieved four days before the case as-of time    -> STALE_DATA
  * the price-band advertisement is an image-only page                     -> needs OCR
  * a three-month stub period next to full years                           -> non-comparable growth
  * Indian digit grouping, Rs million in the RHP vs Rs crore elsewhere     -> unit normalisation
  * industry/group allotments close to the Rs 50 crore cap                 -> allotment-dependent CONDITIONAL
The answer key is computed here independently of the Pramaan engine.

Usage:  python samples/generate_synthetic.py [output_dir]
"""
from __future__ import annotations

import csv
import json
import math
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pymupdf

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "synthetic"
FONT = Path("C:/Windows/Fonts/arial.ttf")
FONT_B = Path("C:/Windows/Fonts/arialbd.ttf")
for cand in [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]:
    if not FONT.exists() and cand.exists():
        FONT = FONT_B = cand
HAS_FONT = FONT.exists()
R = "₹" if HAS_FONT else "Rs."
WATERMARK = "SYNTHETIC TEST DOCUMENT - fictional company, not a real offer or a real bank policy"

D = Decimal
Q2 = D("0.01")


def r2(x: Decimal) -> Decimal:
    return x.quantize(Q2, rounding=ROUND_HALF_UP)


def ig(n: int) -> str:
    """Indian digit grouping."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def m2(x: Decimal) -> str:
    """Rs million with 2 decimals and western grouping (RHP convention)."""
    return f"{x:,.2f}"


# ------------------------------------------------------------------ data
COMPANY = "Pramaan Demo Instruments Limited"
PRICE_LOW, PRICE_HIGH, FACE = D(412), D(433), D(2)
FRESH_MN = D("4000.00")
OFS = 6_000_000
PRE_SHARES = 38_000_000
PROMOTER_PRE = 27_512_000
LOT = 34
PERIOD_COLS = ["Q1FY2027", "FY2026", "FY2025", "FY2024"]  # RHP order: latest first
HDR = ["June 30, 2026*", "March 31, 2026", "March 31, 2025", "March 31, 2024"]
FIN = {  # Rs million
    "rev": [D("912.40"), D("3488.72"), D("2516.35"), D("1842.60")],
    "oth": [D("14.02"), D("60.11"), D("41.85"), D("35.20")],
    "ebitda": [D("210.85"), D("837.29"), D("553.60"), D("368.52")],
    "pbt": [D("160.30"), D("655.40"), D("410.75"), D("251.30")],
    "pat": [D("119.70"), D("489.66"), D("305.20"), D("186.95")],
    "nw": [D("2334.66"), D("2214.96"), D("1725.30"), D("1420.10")],
    "borr": [D("470.10"), D("455.75"), D("520.40"), D("410.00")],
    "cash": [D("185.20"), D("210.42"), D("98.55"), D("120.30")],
    "tl": [D("1402.30"), D("1385.10"), D("1210.75"), D("980.40")],
}
FIN["ti"] = [a + b for a, b in zip(FIN["rev"], FIN["oth"])]
FIN["ta"] = [a + b for a, b in zip(FIN["nw"], FIN["tl"])]
EPS = [r2(p * 10 ** 6 / PRE_SHARES) for p in FIN["pat"]]
RONW = [r2(p / n * 100) for p, n in zip(FIN["pat"], FIN["nw"])]
NAV = [r2(n * 10 ** 6 / PRE_SHARES) for n in FIN["nw"]]
IND_PE = {"high": D("64.20"), "low": D("31.50"), "avg": D("47.85")}
ANCHOR_PRICE = D(433)
ANCHOR = [("Synthetic Mutual Fund A - Flexi Cap Fund", 692_800, True),
          ("Synthetic Mutual Fund B - Small Cap Fund", 577_300, True),
          ("Synthetic Mutual Fund C - Multi Cap Fund", 461_800, True),
          ("Synthetic Mutual Fund D - Manufacturing Fund", 415_200, True),
          ("Demo Life Insurance Company Limited", 692_800, False),
          ("Sample Global Opportunities Fund (FPI)", 646_350, False),
          ("Other anchor investors (8 investors)", 1_085_100, False)]
ANCHOR_SHARES = sum(a[1] for a in ANCHOR)
ANCHOR_MF = sum(a[1] for a in ANCHOR if a[2])
ANCHOR_AMT_MN = r2(D(ANCHOR_SHARES) * ANCHOR_PRICE / 10 ** 6)
CME_CR = {"cme_limit": D("1500.00"), "cme_outstanding": D("1212.40"), "annual_ipo_limit": D("250.00"),
          "ipo_investment_ytd": D("188.50"), "issuer_limit": D("25.00"), "issuer_existing_exposure": D("0.00"),
          "industry_group_exposure": D("41.20")}
PROPOSED_APPLICATION = D(100_000_000)  # Rs 10 crore at cap price


# ------------------------------------------------------------------ PDF helpers
class Pdf:
    def __init__(self):
        self.doc = pymupdf.open()
        self.page = None
        self.y = 0
        self.n = 0

    def new_page(self, section: str | None = None):
        self.page = self.doc.new_page(width=595, height=842)
        self.n += 1
        self.y = 32
        self.text(WATERMARK, size=6.5, color=(0.6, 0.1, 0.1))
        self.y = 58
        if section:
            self.text(section, size=12, bold=True)
            self.y += 8
        self.page.insert_text((290, 822), str(self.n), fontsize=8, **self._font(False))

    def _font(self, bold):
        if HAS_FONT:
            return {"fontname": "F1" if bold else "F0", "fontfile": str(FONT_B if bold else FONT)}
        return {"fontname": "helv"}

    def text(self, s: str, size: float = 9, bold: bool = False, x: float = 50, color=(0, 0, 0), gap: float = 5):
        self.page.insert_text((x, self.y), s, fontsize=size, color=color, **self._font(bold))
        self.y += size + gap

    def row(self, cells: list[tuple[float, str]], size: float = 8.5, bold: bool = False):
        for x, s in cells:
            self.page.insert_text((x, self.y), s, fontsize=size, **self._font(bold))
        self.y += size + 6

    def save(self, path: Path):
        if HAS_FONT:
            self.doc.subset_fonts()
        self.doc.save(path, garbage=3, deflate=True)


COLS = [300, 375, 450, 520]


def table(pdf: Pdf, unit_line: str, rows: list[tuple[str, list[str]]], title: str):
    pdf.text(title, size=10, bold=True)
    pdf.text(unit_line, size=8, color=(0.2, 0.2, 0.2))
    pdf.row([(50, "Particulars")] + list(zip(COLS, HDR)), bold=True)
    for label, vals in rows:
        pdf.row([(50, label)] + list(zip(COLS, vals)))
    pdf.text("* Three months ended June 30, 2026; not annualised.", size=7, color=(0.3, 0.3, 0.3))
    pdf.y += 6


def build_rhp(path: Path):
    p = Pdf()
    p.new_page()
    p.text("RED HERRING PROSPECTUS", size=14, bold=True)
    p.text("Dated October 7, 2026 - Book Built Offer", size=9)
    p.y += 6
    for s in [
        f"Name of the Company: {COMPANY}",
        "Corporate Identity Number: U99999MH2011PLC000001",
        "Date of Incorporation: March 14, 2011",
        "Registered Office: Plot 7, Synthetic Industrial Estate, Pune 411001, Maharashtra, India",
        "Promoters: Demo Holdings Private Limited and Sample Family Trust",
        f"Price Band: {R}412 to {R}433 per Equity Share of face value of {R}2 each",
        "Bid/Offer Opens On: Thursday, October 15, 2026",
        "Bid/Offer Closes On: Monday, October 19, 2026",
        "Anchor Investor Bidding Date: Wednesday, October 14, 2026",
        "Book Running Lead Managers: Demo Capital Advisors Limited and Sample Securities Limited",
        "Registrar to the Offer: Synthetic Registry Services Limited",
        "The Equity Shares are proposed to be listed on the Main Board of NSE and BSE.",
    ]:
        p.text(s)
    p.y += 10
    p.text("Initial public offering of up to [●] equity shares comprising a fresh issue and an offer for sale.", size=8)

    p.new_page("SUMMARY OF THE OFFER DOCUMENT")
    p.text("Business Overview", bold=True)
    for s in ["We design and manufacture precision electro-optical sensing modules and ruggedised imaging",
              "sub-systems for defence, aerospace and industrial inspection customers, with an integrated",
              "facility at Pune covering design, assembly, calibration and environmental testing."]:
        p.text(s)
    p.text("Industry: Defence and aerospace electronics")
    p.y += 8
    table(p, f"({R} in million)", [
        ("Revenue from operations", [m2(x) for x in FIN["rev"]]),
        ("Restated profit for the period/year", [m2(x) for x in FIN["pat"]]),
    ], "Summary of restated financial information")

    p.new_page("RISK FACTORS")
    p.text("INTERNAL RISK FACTORS", bold=True)
    for i, s in enumerate([
        "We depend on a limited number of defence-sector customers for a significant share of our revenue.",
        "Our order book may not convert into revenue as expected owing to customer acceptance testing.",
        "We rely on imported sensor components from a small number of overseas suppliers.",
        "Delays in the proposed Pune facility expansion could affect our growth plans.",
        "Our working capital requirements are significant and may increase with longer receivable cycles.",
        "Our Promoters will continue to hold a majority of our share capital after the Offer.",
    ], start=1):
        p.text(f"{i}. {s}")

    p.new_page("THE OFFER")
    for s in [
        f"Offer of Equity Shares: Up to [●] Equity Shares aggregating up to {R}[●] million",
        f"Fresh Issue: Up to [●] Equity Shares aggregating up to {R}{m2(FRESH_MN)} million",
        f"Offer for Sale: Up to {ig(OFS)} Equity Shares aggregating up to {R}[●] million",
        f"Face value: {R}2 per Equity Share",
        f"Equity Shares outstanding prior to the Offer: {ig(PRE_SHARES)} Equity Shares",
        "QIB Portion: Not more than 50% of the Net Offer",
        "Non-Institutional Portion: Not less than 15% of the Net Offer",
        "Retail Portion: Not less than 35% of the Net Offer",
    ]:
        p.text(s)

    p.new_page("GENERAL INFORMATION")
    for s in ["Book Running Lead Managers: Demo Capital Advisors Limited and Sample Securities Limited",
              "Registrar to the Offer: Synthetic Registry Services Limited",
              "The Equity Shares are proposed to be listed on the Main Board of NSE and BSE."]:
        p.text(s)

    p.new_page("CAPITAL STRUCTURE")
    pct = r2(D(PROMOTER_PRE) / PRE_SHARES * 100)
    p.text(f"Equity Shares held by the Promoters prior to the Offer: {ig(PROMOTER_PRE)} ({pct}% of the pre-Offer share capital)")
    p.text(f"Equity Shares offered by the Promoter Selling Shareholders: {ig(OFS)}")

    p.new_page("OBJECTS OF THE OFFER")
    p.text(f"({R} in million)", size=8)
    p.text("Objects of the Fresh Issue", bold=True)
    objects = [("Repayment/prepayment of certain outstanding borrowings", D("1200.00")),
               ("Capital expenditure for the new manufacturing facility at Pune", D("1850.00")),
               ("General corporate purposes", D("950.00"))]
    for i, (s, amt) in enumerate(objects, start=1):
        p.row([(50, f"{i}. {s}"), (480, m2(amt))], size=9)
    p.row([(50, "Total gross proceeds from the Fresh Issue"), (480, m2(sum(a for _, a in objects)))], size=9, bold=True)

    p.new_page("BASIS FOR OFFER PRICE")
    p.text(f"Industry P/E – Highest: {IND_PE['high']}")
    p.text(f"Industry P/E – Lowest: {IND_PE['low']}")
    p.text(f"Industry P/E – Average: {IND_PE['avg']}")
    p.text("Source: synthetic peer set; for testing only.", size=7)

    p.new_page("OUR BUSINESS")
    p.text("Our Strengths", bold=True)
    for s in ["Long-standing qualification with defence platform integrators.",
              "In-house optical design, calibration and environmental test capability.",
              "Diversified product portfolio across thermal, low-light and multispectral imaging.",
              "Track record of profitable growth with a healthy balance sheet.",
              "Experienced promoters and professional management team."]:
        p.text(f"• {s}")

    p.new_page("MANAGEMENT'S DISCUSSION AND ANALYSIS")
    p.text(f"Our revenue from operations grew to {R}{m2(FIN['rev'][1])} million in Fiscal 2026, driven by defence orders.")
    p.text("Margins benefited from a higher share of calibrated sub-systems in the product mix.")

    p.new_page("RESTATED FINANCIAL INFORMATION")
    table(p, f"({R} in million, except per share data)", [
        ("Revenue from operations", [m2(x) for x in FIN["rev"]]),
        ("Other income", [m2(x) for x in FIN["oth"]]),
        ("Total income", [m2(x) for x in FIN["ti"]]),
        ("Profit before tax", [m2(x) for x in FIN["pbt"]]),
        ("Restated profit for the period/year", [m2(x) for x in FIN["pat"]]),
        (f"Basic EPS ({R})", [f"{x}" for x in EPS]),
        (f"Diluted EPS ({R})", [f"{x}" for x in EPS]),
    ], "Restated Summary Statement of Profit and Loss")

    p.new_page("RESTATED FINANCIAL INFORMATION")
    table(p, f"({R} in million)", [
        ("Total equity (Net worth)", [m2(x) for x in FIN["nw"]]),
        ("Total borrowings", [m2(x) for x in FIN["borr"]]),
        ("Cash and cash equivalents", [m2(x) for x in FIN["cash"]]),
        ("Total liabilities", [m2(x) for x in FIN["tl"]]),
        ("Total assets", [m2(x) for x in FIN["ta"]]),
    ], "Restated Summary Statement of Assets and Liabilities")

    p.new_page("OTHER FINANCIAL INFORMATION")
    table(p, f"({R} in million, except ratios and per share data)", [
        ("EBITDA", [m2(x) for x in FIN["ebitda"]]),
        ("Return on Net Worth (%)", [f"{x}" for x in RONW]),
        (f"Net Asset Value per Equity Share ({R})", [f"{x}" for x in NAV]),
    ], "Accounting ratios")

    p.new_page("OFFER STRUCTURE")
    p.text(f"Minimum Bid: {LOT} Equity Shares and in multiples of {LOT} Equity Shares thereafter")
    p.text("Allocation: proportionate for QIBs and Non-Institutional Bidders; lottery for Retail Individual Bidders.")

    p.new_page("OFFER PROCEDURE")
    p.text("Bidders should read the General Information Document and this section before bidding.")
    p.save(path)


def build_anchor(path: Path):
    p = Pdf()
    p.new_page()
    p.text(COMPANY.upper(), size=12, bold=True)
    p.text("Intimation of allocation to Anchor Investors (synthetic letter to the stock exchanges)", size=9)
    p.text("Date: October 14, 2026")
    p.y += 6
    p.text(f"Anchor Investor Allocation Price: {R}{ANCHOR_PRICE} per Equity Share")
    p.text(f"Total Equity Shares allocated to Anchor Investors: {ig(ANCHOR_SHARES)}")
    p.text(f"Total amount allocated to Anchor Investors: {R}{m2(ANCHOR_AMT_MN)} million")
    p.text(f"Number of Anchor Investors: {4 + 1 + 1 + 8}")
    p.text(f"Equity Shares allocated to domestic Mutual Funds: {ig(ANCHOR_MF)}")
    p.y += 6
    p.text("Allocation to Anchor Investors (name - Equity Shares allocated)", bold=True)
    for name, sh, _ in ANCHOR:
        p.row([(50, name), (420, ig(sh))], size=9)
    p.row([(50, "Total"), (420, ig(ANCHOR_SHARES))], size=9, bold=True)
    p.save(path)


def build_rating(path: Path):
    p = Pdf()
    p.new_page()
    p.text("DemoRatings (fictional rating agency) - Rating Rationale", size=12, bold=True)
    p.text(f"Issuer: {COMPANY}")
    p.text("Date: September 18, 2026")
    p.text("Long Term Rating: DR A- (Stable)")
    p.text("Short Term Rating: DR A2+")
    p.text("Rationale: steady revenue growth, comfortable leverage and a moderate customer concentration.")
    p.save(path)


def build_ad(path: Path):
    """Image-only page, as a scanned newspaper advertisement would be."""
    src = Pdf()
    src.new_page()
    src.text(COMPANY.upper(), size=13, bold=True)
    src.text("(SYNTHETIC TEST ADVERTISEMENT - Financial Express, October 12, 2026)", size=8)
    src.y += 6
    for s in [f"PRICE BAND: {R}412 TO {R}433 PER EQUITY SHARE OF FACE VALUE {R}2 EACH",
              "BID/OFFER OPENS ON: THURSDAY, OCTOBER 15, 2026",
              "BID/OFFER CLOSES ON: MONDAY, OCTOBER 19, 2026",
              f"MINIMUM BID: {LOT} EQUITY SHARES AND IN MULTIPLES OF {LOT} EQUITY SHARES THEREAFTER"]:
        src.text(s, size=10, bold=True)
    pix = src.doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2))
    out = pymupdf.open()
    page = out.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=pix.tobytes("png"))
    out.save(path, deflate=True)


def build_policy(path: Path):
    p = Pdf()
    p.new_page()
    p.text("Investment Policy Extract - Equity / IPO Investments (SYNTHETIC test copy)", size=12, bold=True)
    p.text("This is NOT the Bank's policy. Clause wording is invented to test rule mapping.", size=8)
    p.y += 6
    for s in [
        "5. Eligibility criteria for IPO investments",
        "5.1 The Bank may apply in an IPO only where all of the following are met:",
        "(a) the issuer is rated BBB- with a Stable outlook or above by an accredited rating agency;",
        "(b) the issuer has a post-issue market capitalisation of not less than Rs 2,000 crore;",
        "(c) the issuer demonstrates profitability for the preceding three years;",
        "(d) the issue results in a post-issue free float of at least 10%.",
        "5.2 Concentration",
        "(a) the Bank's holding shall be less than 1% of the post-issue paid-up equity capital of the issuer;",
        "(b) aggregate IPO allotments in any one industry or group shall not exceed Rs 50 crore.",
        "5.3 Limits",
        "(a) investment in a single issuer shall not exceed the single issuer equity investment limit;",
        "(b) aggregate IPO investments in a financial year shall not exceed the annual limit;",
        "(c) all investments remain subject to the overall capital market exposure limit.",
        "6. Monitoring",
        "6.1 A position shall be reviewed for exit if the market price falls 5% below the acquisition price.",
    ]:
        p.text(s)
    p.save(path)


def build_cme(path: Path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CME Summary"
    ws.append(["Capital Market Exposure summary (SYNTHETIC test data - not AU Bank figures)"])
    ws.append(["CME summary as on: 30-Sep-2026"])
    ws.append([f"(Amount in {R} crore)"])
    rows = [("Overall CME limit", "cme_limit"), ("CME outstanding", "cme_outstanding"),
            ("Annual limit for IPO investments", "annual_ipo_limit"),
            ("IPO investments made during the year (YTD)", "ipo_investment_ytd"),
            ("Single issuer equity investment limit", "issuer_limit"),
            ("Existing exposure to the issuer", "issuer_existing_exposure")]
    for label, key in rows:
        ws.append([label, float(CME_CR[key])])
        ws.cell(row=ws.max_row, column=2).number_format = "#,##0.00"
    ws.append(["Industry/group classification", "Defence and aerospace electronics"])
    ws.append(["Industry/group existing IPO allotments", float(CME_CR["industry_group_exposure"])])
    ws.cell(row=ws.max_row, column=2).number_format = "#,##0.00"
    wb.save(path)


def snapshots(out: Path):
    (out / "NSE_Issue_Information_SYNTHETIC.json").write_text(json.dumps({
        "source": "NSE public issue information page (synthetic snapshot)",
        "source_url": "https://www.nseindia.com/ (synthetic)",
        "retrieved_at": "2026-10-10T09:00:00+05:30",
        "fields": {"Company": COMPANY, "Price Band": "Rs 412 - Rs 433", "Face value": "Rs 2",
                   "Minimum Bid Quantity": str(LOT), "Bid/Offer Opens On": "15-Oct-2026",
                   "Bid/Offer Closes On": "19-Oct-2026", "Anchor Investor Bidding Date": "14-Oct-2026",
                   "Fresh Issue": "Rs 400.00 crore"}}, indent=2), encoding="utf-8")
    wrong = 4_571_530  # digits transposed vs the anchor letter (4,571,350)
    (out / "NSE_Post_Anchor_Parameters_SYNTHETIC.json").write_text(json.dumps({
        "source": "NSE post-anchor issue parameters (synthetic snapshot)",
        "source_url": "https://www.nseindia.com/ (synthetic)",
        "retrieved_at": "2026-10-14T19:30:00+05:30",
        "fields": {"Anchor Investor Allocation Price": "Rs 433",
                   "Total Equity Shares allocated to Anchor Investors": ig(wrong)}}, indent=2), encoding="utf-8")


def answer_key(out: Path):
    rows = []

    def f(fid, val, unit=""):
        rows.append(["field", fid, "", str(val), unit])

    def m(mid, key, val, unit=""):
        rows.append(["metric", mid, key, str(val), unit])

    mn = D(10) ** 6
    cr = D(10) ** 7
    f("company_name", COMPANY)
    f("cin", "U99999MH2011PLC000001")
    f("incorporation_date", "2011-03-14")
    f("issue_type", "MAINBOARD")
    f("industry_sector", "Defence and aerospace electronics")
    f("face_value", FACE, "inr_per_share")
    f("price_band_low", PRICE_LOW, "inr_per_share")
    f("price_band_high", PRICE_HIGH, "inr_per_share")
    f("fresh_issue_amount", FRESH_MN * mn, "inr")
    f("ofs_shares", OFS, "shares")
    f("pre_issue_shares", PRE_SHARES, "shares")
    f("promoter_pre_issue_shares", PROMOTER_PRE, "shares")
    f("promoter_ofs_shares", OFS, "shares")
    f("min_bid_lot", LOT, "shares")
    f("qib_portion_pct", D("0.50"), "pct")
    f("nii_portion_pct", D("0.15"), "pct")
    f("retail_portion_pct", D("0.35"), "pct")
    f("bid_open_date", "2026-10-15")
    f("bid_close_date", "2026-10-19")
    f("anchor_bid_date", "2026-10-14")
    f("objects_total", D("4000.00") * mn, "inr")
    f("industry_pe_high", IND_PE["high"])
    f("industry_pe_low", IND_PE["low"])
    f("industry_pe_average", IND_PE["avg"])
    f("issuer_rating", "A- (Stable)")
    f("anchor_price", ANCHOR_PRICE, "inr_per_share")
    f("anchor_shares_allotted", ANCHOR_SHARES, "shares")
    f("anchor_amount", ANCHOR_AMT_MN * mn, "inr")
    f("anchor_investor_count", 14, "count")
    f("anchor_mf_shares", ANCHOR_MF, "shares")
    f("cme_as_of_date", "2026-09-30")
    for k, v in CME_CR.items():
        f(k, v * cr, "inr")
    keys = {"rev": "revenue_from_operations", "oth": "other_income", "ti": "total_income", "ebitda": "ebitda",
            "pbt": "pbt", "pat": "pat", "nw": "net_worth", "borr": "total_borrowings", "cash": "cash_and_equivalents",
            "tl": "total_liabilities", "ta": "total_assets"}
    for k, fid in keys.items():
        for pid, v in zip(PERIOD_COLS, FIN[k]):
            f(f"{fid}@{pid}", v * mn, "inr")
    for pid, e, ro, nv in zip(PERIOD_COLS, EPS, RONW, NAV):
        f(f"eps_basic@{pid}", e, "inr_per_share")
        f(f"eps_diluted@{pid}", e, "inr_per_share")
        f(f"ronw_reported@{pid}", ro / 100, "pct")
        f(f"nav_per_share@{pid}", nv, "inr_per_share")

    # metrics, computed independently
    idx = {p: i for i, p in enumerate(PERIOD_COLS)}
    for price_lbl, price in (("low", PRICE_LOW), ("high", PRICE_HIGH)):
        fresh = math.floor(FRESH_MN * mn / price)
        post = PRE_SHARES + fresh
        mcap = D(post) * price
        m("fresh_issue_shares", f"price={price_lbl}", fresh, "shares")
        m("post_issue_shares", f"price={price_lbl}", post, "shares")
        m("post_issue_mcap", f"price={price_lbl}", mcap, "inr")
        m("total_issue_size", f"price={price_lbl}", FRESH_MN * mn + OFS * price, "inr")
        m("pe_ratio", f"price={price_lbl}", price / EPS[idx["FY2026"]], "ratio")
        m("post_issue_free_float", f"price={price_lbl}", 1 - D(PROMOTER_PRE - OFS) / D(post), "pct")
        applied = math.floor(PROPOSED_APPLICATION / (PRICE_HIGH * LOT)) * LOT
        m("bank_holding_pct", f"price={price_lbl}|allotment=1.0", D(applied) / D(post), "pct")
        m("industry_group_exposure_post", f"price={price_lbl}|allotment=1.0",
          CME_CR["industry_group_exposure"] * cr + D(applied) * price, "inr")
    for pid in PERIOD_COLS:
        i = idx[pid]
        m("ebitda_margin", pid, FIN["ebitda"][i] / FIN["rev"][i], "pct")
        m("pat_margin", pid, FIN["pat"][i] / FIN["ti"][i], "pct")
        m("debt_equity", pid, FIN["borr"][i] / FIN["nw"][i], "ratio")
        m("ronw_computed", pid, FIN["pat"][i] / FIN["nw"][i], "pct")
    for pid, prev in (("FY2025", "FY2024"), ("FY2026", "FY2025")):
        m("revenue_growth", pid, (FIN["rev"][idx[pid]] - FIN["rev"][idx[prev]]) / FIN["rev"][idx[prev]], "pct")
    m("revenue_cagr", "value", (FIN["rev"][idx["FY2026"]] / FIN["rev"][idx["FY2024"]]) ** D("0.5") - 1, "pct")
    with open(out / "answer_key.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "id", "key", "expected", "unit"])
        w.writerows(rows)
    return len(rows)


def case_files(out: Path):
    periods = [{"id": f"FY{y}", "months": 12,
                "aliases": [f"March 31, {y}", f"Fiscal {y}", f"FY{y}", f"FY {y}", f"31-Mar-{y}"]}
               for y in (2024, 2025, 2026)]
    periods.append({"id": "Q1FY2027", "months": 3, "aliases": ["June 30, 2026"]})
    case = {"case_id": "PDI-SYN", "name": f"{COMPANY} (SYNTHETIC)", "issue_type": "MAINBOARD",
            "config": {"as_of": "2026-10-14T20:00:00+05:30", "periods": periods,
                       "proposed_application_amount": str(PROPOSED_APPLICATION),
                       "proposed_application_amount_note": "Rs 10.00 crore at the cap price, entered by the analyst",
                       "baseline_manual_minutes": None}}
    (out / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    manifest = [
        {"file": "PDI_RHP_SYNTHETIC.pdf", "doc_type": "RHP", "version_date": "2026-10-07",
         "source_owner": "Issuer / BRLMs (public)", "confidentiality": "PUBLIC"},
        {"file": "PDI_Anchor_Allocation_SYNTHETIC.pdf", "doc_type": "ANCHOR_FILING", "version_date": "2026-10-14",
         "source_owner": "Issuer (exchange filing)", "confidentiality": "PUBLIC"},
        {"file": "NSE_Issue_Information_SYNTHETIC.json", "doc_type": "EXCHANGE_FILING", "version_date": "2026-10-10",
         "source_owner": "NSE (public snapshot)", "confidentiality": "PUBLIC"},
        {"file": "NSE_Post_Anchor_Parameters_SYNTHETIC.json", "doc_type": "EXCHANGE_FILING",
         "version_date": "2026-10-14", "source_owner": "NSE (public snapshot)", "confidentiality": "PUBLIC"},
        {"file": "PDI_Rating_Rationale_SYNTHETIC.pdf", "doc_type": "RATING_RATIONALE", "version_date": "2026-09-18",
         "source_owner": "DemoRatings (fictional)", "confidentiality": "PUBLIC"},
        {"file": "PDI_Price_Band_Ad_FE_SYNTHETIC.pdf", "doc_type": "ISSUER_AD", "version_date": "2026-10-12",
         "source_owner": "Issuer (newspaper advertisement)", "confidentiality": "PUBLIC"},
        {"file": "Investment_Policy_Extract_SYNTHETIC.pdf", "doc_type": "POLICY", "version_date": "2026-04-01",
         "source_owner": "Bank Treasury (redacted)", "confidentiality": "CONFIDENTIAL"},
        {"file": "CME_Summary_30Sep2026_SYNTHETIC.xlsx", "doc_type": "CME_SUMMARY", "version_date": "2026-09-30",
         "source_owner": "Bank Treasury (redacted)", "confidentiality": "CONFIDENTIAL"},
    ]
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    build_rhp(OUT / "PDI_RHP_SYNTHETIC.pdf")
    build_anchor(OUT / "PDI_Anchor_Allocation_SYNTHETIC.pdf")
    build_rating(OUT / "PDI_Rating_Rationale_SYNTHETIC.pdf")
    build_ad(OUT / "PDI_Price_Band_Ad_FE_SYNTHETIC.pdf")
    build_policy(OUT / "Investment_Policy_Extract_SYNTHETIC.pdf")
    build_cme(OUT / "CME_Summary_30Sep2026_SYNTHETIC.xlsx")
    snapshots(OUT)
    n = answer_key(OUT)
    case_files(OUT)
    print(f"Synthetic case written to {OUT} ({n} answer-key rows; rupee glyph: {HAS_FONT})")


if __name__ == "__main__":
    main()
