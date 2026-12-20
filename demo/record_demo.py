"""Records the Pramaan walkthrough as a narrated video (click zoom, pointer, captions) plus screenshots.

Runs against a throwaway data directory, so the normal demo state in ./data is not touched.

    pip install -r requirements-dev.txt
    python demo/record_demo.py                # uses the installed Microsoft Edge (or --browser chrome)

Narration uses Microsoft's online neural voices through edge-tts (an unofficial client): the narration text is sent
to Microsoft. Use --no-voice to stay offline. Frames are captured from the browser, then zoom and captions are
added in code.

Output: demo/output/Pramaan_demo.mp4, the .srt script, demo/output/screenshots/*.png,
and the approved version's files (Excel, Word, CSV) in demo/output/sample_outputs/
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "demo" / "output"
SHOTS = OUT / "screenshots"
PORT = 8765
W, H = 1440, 900
DSF = 1.5  # capture scale: a 1.5x zoom is still pixel-sharp
FPS = 25
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

OVERLAY = """
(() => {
  const css = `.__hl{outline:3px solid #f59e0b !important;outline-offset:2px;border-radius:4px}
    #__cur{position:fixed;left:720px;top:450px;width:28px;height:28px;z-index:2147483647;pointer-events:none;
      transition:left .7s cubic-bezier(.45,0,.2,1),top .7s cubic-bezier(.45,0,.2,1)}
    .__rip{position:fixed;width:14px;height:14px;margin:-7px;border-radius:50%;border:3px solid #f59e0b;
      z-index:2147483646;pointer-events:none;animation:__r .6s ease-out forwards}
    @keyframes __r{to{transform:scale(4.5);opacity:0}}
    #__card{position:fixed;inset:0;z-index:2147483645;background:#4a1126;color:#fff;display:none;
      flex-direction:column;justify-content:center;padding:0 130px 90px;font-family:Segoe UI,system-ui,sans-serif}
    #__card h1{font:700 46px/1.2 Cambria,serif;margin:0 0 34px;color:#fff}
    #__card li{font-size:25px;line-height:1.45;margin:0 0 16px}
    #__card li b{color:#f2b63d}`;
  const add = () => {
    if (document.getElementById('__cur')) return;
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    const card = document.createElement('div'); card.id = '__card'; document.documentElement.appendChild(card);
    const c = document.createElement('div'); c.id = '__cur';
    c.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24"><path d="M4 2l15 12h-8l-4 8z" fill="#fff" stroke="#111" stroke-width="1.6"/></svg>';
    document.documentElement.appendChild(c);
  };
  window.__move = (x, y) => { add(); const c = document.getElementById('__cur'); c.style.left = x + 'px'; c.style.top = y + 'px'; };
  window.__ripple = (x, y) => { const r = document.createElement('div'); r.className = '__rip';
    r.style.left = x + 'px'; r.style.top = y + 'px'; document.documentElement.appendChild(r); setTimeout(() => r.remove(), 700); };
  window.__card = (h) => { add(); const d = document.getElementById('__card'); d.innerHTML = h || '';
    d.style.display = h ? 'flex' : 'none'; document.getElementById('__cur').style.display = h ? 'none' : 'block'; };
  document.addEventListener('DOMContentLoaded', add);
})();
"""


# Spoken narration, one line per caption. Written for the ear: acronyms spelled out, Indian number words.
NARRATION = {
    "problem": "Today, a first draft I P O note is built by hand. Analysts copy numbers from long filings into Excel, check them against policy, and write the note. It is slow, and a single wrong digit can reach the investment committee.",
    "travel": "Pramaan changes how a number travels. It is located with its page and exact quote, verified and parsed by code, calculated with a live Excel formula, and approved by a person.",
    "status": "To be clear about what is proven. This case is synthetic, and the productivity figure is an estimate. The live A I model and the A W S deployment have not yet been run.",
    "intro": "This is Pramaan, which automates the I P O note and investment working. Its one rule: the AI never writes a number. This demo uses a fully synthetic case.",
    "v1": "The analyst uploads the data package. Version one, with the Excel working, I C note, exception report and audit trail, is ready in about three seconds.",
    "blocked": "The conclusion is blocked: the policy rule set is still a draft, and Pramaan will not conclude on unapproved rules.",
    "score1": "Pramaan scores itself against all seven U C 2 evaluation criteria.",
    "search": "Every value comes from a page. Let's search for revenue.",
    "evidence": "The R H P page opens with the row highlighted and the value boxed. Code, not the model, converts rupees million to crore.",
    "conflict": "The N S E snapshot and the anchor allocation letter disagree on the anchor shares. Pramaan never picks one silently.",
    "flags": "It also flags a stale snapshot, a scanned ad awaiting O C R, and a policy ambiguity: profit after tax, or before tax.",
    "resolve": "The analyst resolves the conflict in favour of the allocation letter, and must record a rationale.",
    "policy": "Now the policy owner. Every rule is tested at every price in the band, at full and half allotment, with its clause.",
    "headroom": "Pramaan solves the largest compliant application in whole lots, and names the binding clause.",
    "regen": "The analyst regenerates. Decisions are overlays, so the source data is never edited.",
    "complete": "In the new version, the conflict is resolved, the policy is approved, and the conclusion is complete.",
    "maker": "Maker checker: the analyst who generated this version has no approve button.",
    "checker": "The D C M reviewer, who is the checker, approves it with a note.",
    "diff": "Version history shows exactly what changed between the two versions.",
    "note": "In the I C note, every fact and calculation is filled in by code and linked to its source. An AI paragraph with a stray digit is rejected.",
    "viewer": "A read only viewer with public clearance sees confidential values masked.",
    "viewer2": "Headroom and the application amount are hidden, and the policy documents cannot be opened.",
    "audit": "The audit trail is append only and hash chained, and exports for the auditors.",
    "final": "After review, every U C 2 criterion is met. Pramaan: every number traceable, every decision logged.",
}


def synthesize(lines: dict[str, str], voice: str, outdir: Path, rate: str) -> dict[str, tuple[Path, float]]:
    """Microsoft online neural voice. Returns {key: (wav path, seconds)}."""
    import edge_tts

    async def go():
        limit = asyncio.Semaphore(4)

        async def one(k, text):
            async with limit:
                await edge_tts.Communicate(text, voice, rate=rate).save(str(outdir / f"{k}.mp3"))

        await asyncio.gather(*(one(k, t) for k, t in lines.items()))

    outdir.mkdir(parents=True, exist_ok=True)
    asyncio.run(go())
    out = {}
    for k in lines:
        wav = outdir / f"{k}.wav"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(outdir / f"{k}.mp3"), str(wav)], check=True)
        with wave.open(str(wav)) as w:
            out[k] = (wav, w.getnframes() / w.getframerate())
    return out


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


class Demo:
    def __init__(self, page: Page, pace: float, clips: dict | None = None):
        self.p, self.pace, self.n = page, pace, 0
        self.clips, self.timeline = clips or {}, []
        self.captions: list[tuple[float, str, str]] = []  # (time, step, text)
        self.camera: list[tuple[float, float, float, float]] = []  # (time, scale, centre x, centre y)

    def cap(self, step: str, text: str, dwell: float = 4.0, say: str | None = None):
        plain = html.unescape(re.sub(r"<[^>]+>", "", text))
        now = time.time()
        self.captions.append((now, step, plain))
        if say and say in self.clips:
            wav, secs = self.clips[say]
            self.timeline.append((now, say, wav, secs))
            self.p.wait_for_timeout(int(max(dwell * self.pace, secs + 0.4) * 1000))
        else:
            self.wait(dwell)

    def card(self, title: str, bullets: list[str], say: str, dwell: float = 6.0):
        self.clear()
        self.p.evaluate("h => window.__card(h)",
                        f"<h1>{title}</h1><ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
        self.cap("", "", dwell, say=say)
        self.p.evaluate("() => window.__card('')")

    def wait(self, secs: float):
        self.p.wait_for_timeout(int(secs * 1000 * self.pace))

    def move(self, loc) -> tuple[float, float, float]:
        """Glide the pointer to an element; returns its centre and width."""
        loc.scroll_into_view_if_needed()
        b = loc.bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        self.p.evaluate("([x, y]) => window.__move(x, y)", [x, y])
        self.p.wait_for_timeout(750)
        return x, y, b["width"]

    def zoom(self, x: float = W / 2, y: float = H / 2, scale: float = 1.0):
        self.camera.append((time.time(), scale, x, y))
        self.p.wait_for_timeout(650)

    def focus(self, loc, scale: float = 1.4):
        """Zoom on something without clicking it; call zoom() to return."""
        loc.scroll_into_view_if_needed()
        b = loc.bounding_box()
        self.p.evaluate("([x, y]) => window.__move(x, y)", [b["x"] + b["width"] / 2, b["y"] + b["height"] / 2])
        self.zoom(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, scale)

    def point(self, loc, secs: float = 0.5) -> tuple[float, float]:
        x, y, width = self.move(loc)
        self.zoom(x, y, 1.5 if width < 600 else 1.25)
        self.p.wait_for_timeout(int(secs * 1000 * self.pace))
        return x, y

    def click(self, loc, secs: float = 0.5):
        x, y = self.point(loc, secs)
        self.p.evaluate("([x, y]) => window.__ripple(x, y)", [x, y])
        self.p.wait_for_timeout(450)
        loc.click()
        self.p.wait_for_timeout(350)
        self.zoom()

    def top(self, loc):
        loc.first.evaluate("el => el.scrollIntoView({block: 'start', behavior: 'smooth'})")
        self.p.wait_for_timeout(900)

    def clear(self):
        self.captions.append((time.time(), "", ""))

    def tab(self, name: str):
        self.clear()
        self.click(self.p.locator(f'#tabs a[data-tab="{name}"]'), 0.6)
        self.wait(1.0)

    def user(self, uid: str):
        self.clear()
        sel = self.p.locator("#userSel")
        x, y = self.point(sel, 0.3)
        self.p.evaluate("([x, y]) => window.__ripple(x, y)", [x, y])
        sel.select_option(uid)
        self.p.wait_for_timeout(700)
        self.zoom()
        self.p.wait_for_function("u => document.querySelector('#roleChip').textContent.length > 0 && "
                                 "document.querySelector('#userSel').value === u", arg=uid)
        self.wait(1.2)

    def modal_save(self, rationale: str):
        box = self.p.locator('#mf textarea[name="rationale"]')
        box.wait_for()
        self.focus(box, 1.35)
        box.press_sequentially(rationale, delay=int(22 * self.pace))
        self.wait(0.6)
        self.click(self.p.locator("#mf button.primary"), 0.5)
        self.wait(1.2)

    def shot(self, name: str):
        self.n += 1
        self.p.screenshot(path=str(SHOTS / f"{self.n:02d}_{name}.png"))


def run(d: Demo) -> None:
    page = d.p
    page.goto(f"http://127.0.0.1:{PORT}/#tab=overview&user=analyst_1")
    page.wait_for_selector(".tiles")
    page.wait_for_selector("#prod table", state="attached")

    d.card("The problem", ["A first-draft IPO note is assembled <b>by hand</b> from long filings",
                           "Numbers are copied into Excel, tested against policy, then written up",
                           "One wrong digit can reach the investment committee",
                           "Manual effort on this demo case: <b>about 871 minutes</b> (task-model estimate)"], "problem")
    d.card("How a number travels in Pramaan", ["<b>Located</b>: page and verbatim quote", "<b>Verified</b>: code checks the quote is on the page and parses the value",
                                              "<b>Calculated</b>: exact decimal arithmetic, with the matching Excel formula",
                                              "<b>Drafted</b>: the narrative uses slots and may not type a digit",
                                              "<b>Approved</b>: maker-checker, with a hash-chained audit trail"], "travel")
    d.cap("", "<b>Pramaan</b>: IPO Note &amp; Investment Working automation. Rule: <b>the AI never writes a number.</b> "
              "Synthetic case PDI-SYN, entirely fictional.", 5, say="intro")
    d.cap("1", "The analyst uploads the data package. v1 (Excel working, IC note, exception report, audit trail) "
               "is generated in about 3 seconds.", 4.5, say="v1")
    d.shot("overview_v1")
    d.cap("1", "The conclusion is <b>BLOCKED</b>: the policy rule-set is still DRAFT. Pramaan will not conclude on "
               "unapproved rules.", 4, say="blocked")
    d.top(page.locator("#main h2", has_text="Evaluation scorecard"))
    d.cap("1", "Self-scoring against the UC2 criteria: extraction, numerical accuracy, traceability, policy, completeness, "
               "productivity, usability.", 5, say="score1")
    d.shot("scorecard_v1")

    d.tab("fields")
    d.cap("2", "Every value comes from a page. Search for revenue…", 2.5, say="search")
    d.click(page.locator("#fq"), 0.2)
    page.locator("#fq").press_sequentially("Revenue from operations", delay=55)
    d.wait(1.2)
    d.click(page.locator('tr[data-id="revenue_from_operations@FY2026"]'))
    page.wait_for_selector("#drawer img.pageimg")
    page.wait_for_function("() => { const i = document.querySelector('#drawer img.pageimg'); return i && i.complete; }")
    d.cap("2", "…the RHP page opens with the row highlighted and the exact value boxed. "
               "<b>As written</b> ₹ million → canonical ₹ crore, parsed by code, not by the model.", 6, say="evidence")
    d.shot("field_evidence")
    d.focus(page.locator("#drawer img.pageimg"), 1.35)
    d.wait(3)
    d.zoom()
    d.click(page.locator("#drawerClose"), 0.1)

    d.tab("exceptions")
    d.cap("3", "Exceptions queue. The NSE snapshot says 45,71,<b>530</b> anchor shares; the allocation letter says "
               "45,71,<b>350</b>. Pramaan never picks one silently.", 6, say="conflict")
    d.shot("exceptions_conflict")
    d.cap("3", "Also flagged: a stale market snapshot, a scanned ad that needs OCR, and a policy ambiguity (PAT vs PBT).", 4, say="flags")

    page.locator(".panel", has_text="Sources disagree").first.scroll_into_view_if_needed()
    use = page.locator(".cand", has_text="PDI_Anchor_Allocation_SYNTHETIC.pdf").locator("a", has_text="use this").first
    d.cap("4", "The analyst resolves it: use the allocation letter, with a mandatory rationale.", 2.5, say="resolve")
    d.click(use)
    d.modal_save("Allocation letter is the primary anchor filing; shares x price reconciles to the amount. "
                 "The NSE figure fails that cross-check.")
    d.shot("conflict_resolved")

    d.user("policy_admin")
    d.tab("compliance")
    d.cap("5", "Policy owner view. Each rule is tested at every price in the band × allotment scenario, with the clause "
               "reference.", 5, say="policy")
    d.shot("compliance_draft")
    d.click(page.locator("button", has_text="Approve rule-set"))
    d.modal_save("Encoded rules checked clause by clause against the policy extract.")
    d.top(page.locator("#main h2", has_text="Application headroom"))
    d.cap("5", "Largest compliant application is solved in whole lots, with the binding clause named.", 5, say="headroom")
    d.shot("headroom")

    d.user("analyst_1")
    d.tab("overview")
    d.cap("6", "Regenerate: decisions are overlays, so source data is never edited.", 2.5, say="regen")
    d.click(page.locator("#runBtn"))
    page.wait_for_function("() => (document.querySelector('#toast').textContent || '').startsWith('Generated v')",
                           timeout=120_000)
    page.wait_for_selector("#prod table", state="attached")
    d.cap("6", "New version: conflict resolved, policy approved, conclusion <b>COMPLETE</b>.", 5, say="complete")
    d.shot("overview_v2_complete")

    d.tab("outputs")
    d.cap("7", "Maker-checker: the analyst who generated this version has no approve button.", 4, say="maker")
    d.user("reviewer_1")
    d.tab("outputs")
    d.cap("7", "Switch to the DCM Reviewer (checker), who approves with a note.", 2.5, say="checker")
    d.click(page.locator("button", has_text="Approve version"))
    d.modal_save("Reviewed sections, exceptions and policy results. Approved as first draft for IC.")
    page.wait_for_selector("text=diff vs")
    d.click(page.locator("tr", has=page.locator("td", has_text="v1")).locator("a", has_text="diff vs").first)
    page.wait_for_selector("#diff table")
    d.top(page.locator("#main h2", has_text="All versions"))
    d.cap("7", "The reviewer approves. Version history shows exactly what changed between versions.", 5, say="diff")
    d.shot("approved_diff")

    d.tab("note")
    d.cap("7", "IC note draft: <span style='color:#93c5fd'>facts</span> and <span style='color:#86efac'>calculations</span> "
               "are slot-filled by code. Any AI paragraph with a stray digit is rejected.", 5.5, say="note")
    d.shot("ic_note")

    d.user("viewer_1")
    d.tab("overview")
    d.cap("8", "Read-only viewer with PUBLIC clearance: values that depend on confidential exposure data are masked.", 4, say="viewer")
    d.shot("viewer_masked")
    d.tab("compliance")
    d.top(page.locator("#main h2", has_text="Application headroom"))
    d.cap("8", "Headroom and the proposed application amount are hidden; the policy and CME documents cannot be opened.", 4.5, say="viewer2")
    d.shot("viewer_headroom_masked")

    d.user("reviewer_1")
    d.tab("audit")
    page.wait_for_selector("#main .banner")
    d.cap("9", "Audit trail: append-only, SHA-256 hash-chained. Every extraction, override and approval, exportable as CSV.", 5, say="audit")
    d.shot("audit_chain")

    d.user("analyst_1")
    d.tab("overview")
    d.top(page.locator("#main h2", has_text="Evaluation scorecard"))
    d.cap("", "Scorecard after review: every UC2 criterion met. <b>Pramaan: every number traceable, every decision logged.</b>", 6, say="final")
    d.shot("scorecard_final")
    d.card("What is proven, and what is not", ["Proven on a <b>synthetic</b> case: the full flow from documents to approved note",
                                              "Productivity is an <b>estimate</b> until a manual run is timed",
                                              "The live AI model path and the AWS deployment are <b>not yet run</b>",
                                              "Next: run the Tonbo case with configuration, not code"], "status")
    d.clear()


def wait_up(url: str, secs: int = 60):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"server did not start: {url}")


def caption_image(step: str, text: str) -> Image.Image:
    font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 21)
    lines, line = [], ""
    for word in (f"{step}.  {text}" if step else text).split():
        trial = f"{line} {word}".strip()
        if font.getlength(trial) > 1060 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    width = int(max(font.getlength(x) for x in lines)) + 48
    img = Image.new("RGBA", (width, 31 * len(lines) + 26), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, width - 1, img.height - 1), 12, fill=(15, 23, 42, 232))
    for i, x in enumerate(lines):
        draw.text((24, 11 + 31 * i), x, font=font, fill="white")
    return img


def camera_at(moves: list, t: float, ramp: float = 0.6) -> tuple[float, float, float]:
    cur = start = (1.0, W / 2, H / 2)
    t_prev, target = -1e9, cur
    for tm, *new in moves + [(float("inf"), 1.0, 0, 0)]:
        k = min(1.0, max(0.0, (min(t, tm) - t_prev) / ramp))
        k = k * k * (3 - 2 * k)
        cur = tuple(a + (b - a) * k for a, b in zip(start, target))
        if tm > t:
            break
        start, target, t_prev = cur, tuple(new), tm
    return cur


def render_segment(job: tuple) -> str:
    """Encode output frames [first, last) without audio; runs in a worker process."""
    frames, moves, marks, first, last, path = job
    t0 = frames[0][0]
    enc = subprocess.Popen([FFMPEG, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                            "-crf", "20", "-threads", "2", path], stdin=subprocess.PIPE)
    fi = ci = 0
    loaded, src, key, raw, captions = None, None, None, b"", {}
    for n in range(first, last):
        t = t0 + n / FPS
        while fi + 1 < len(frames) and frames[fi + 1][0] <= t:
            fi += 1
        while ci + 1 < len(marks) and marks[ci + 1][0] <= t:
            ci += 1
        step, text = marks[ci][1:] if marks[ci][0] <= t else ("", "")
        scale, cx, cy = camera_at(moves, t)
        new_key = (fi, round(scale, 4), round(cx, 1), round(cy, 1), step, text)
        if new_key != key:
            key = new_key
            if loaded != fi:
                loaded, src = fi, Image.open(frames[fi][1]).convert("RGB")
            k = src.width / W
            w, h = W / scale, H / scale
            x, y = min(max(cx - w / 2, 0), W - w), min(max(cy - h / 2, 0), H - h)
            img = src.resize((W, H), Image.BICUBIC, box=(x * k, y * k, (x + w) * k, (y + h) * k))
            if text:
                if (step, text) not in captions:
                    captions[(step, text)] = caption_image(step, text)
                c = captions[(step, text)]
                img.paste(c, ((W - c.width) // 2, H - c.height - 20), c)
            raw = img.tobytes()
        enc.stdin.write(raw)
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError("ffmpeg failed")
    return path


def render(frames: list[tuple[float, Path]], demo: "Demo", mp4: Path, workdir: Path, workers: int = 6) -> None:
    """Apply zoom and captions to the captured frames in parallel, then join them and mix in the narration."""
    t0, end = frames[0][0], demo.captions[-1][0] + 0.5
    total = int((end - t0) * FPS)
    jobs = [(frames, demo.camera, demo.captions, total * i // workers, total * (i + 1) // workers,
             str(workdir / f"seg{i}.mp4")) for i in range(workers)]
    with ProcessPoolExecutor(workers) as pool:
        segments = list(pool.map(render_segment, jobs))
    listing = workdir / "segments.txt"
    listing.write_text("".join(f"file '{Path(x).as_posix()}'\n" for x in segments), encoding="utf-8")
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing)]
    parts, labels = [], []
    for i, (t, _k, wav, _secs) in enumerate(demo.timeline, start=1):
        cmd += ["-i", str(wav)]
        ms = max(0, int((t - t0) * 1000))
        parts.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
        labels.append(f"[a{i}]")
    if labels:
        graph = ";".join(parts) + ";" + "".join(labels) + f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0[aout]"
        cmd += ["-filter_complex", graph, "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-ar", "44100"]
    subprocess.run(cmd + ["-c:v", "copy", "-movflags", "+faststart", str(mp4)], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="msedge", help="msedge | chrome | chromium")
    ap.add_argument("--pace", type=float, default=1.0, help="multiply all pauses (0.3 for a quick check)")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--voice", default="en-IN-PrabhatNeural", help="edge-tts voice, e.g. en-IN-NeerjaNeural (female)")
    ap.add_argument("--rate", default="+8%", help="speaking rate change, e.g. +8%% or -5%%")
    ap.add_argument("--no-voice", action="store_true", help="captions only, no narration")
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(SHOTS, ignore_errors=True)
    SHOTS.mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="pramaan_demo_"))
    clips = {} if a.no_voice else synthesize(NARRATION, a.voice, tmp / "voice", a.rate)
    env = {**os.environ, "PRAMAAN_DATA_DIR": str(tmp / "data"), "PRAMAAN_LLM_PROVIDER": "none",
           "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    subprocess.run([sys.executable, "-m", "pramaan.cli", "demo"], cwd=ROOT, env=env, check=True,
                   stdout=subprocess.DEVNULL)
    srv = subprocess.Popen([sys.executable, "-m", "pramaan.cli", "serve", "--port", str(PORT)], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_up(f"http://127.0.0.1:{PORT}/api/meta")
        frames: list[tuple[float, Path]] = []
        (tmp / "frames").mkdir()
        with sync_playwright() as pw:
            kw = {} if a.browser == "chromium" else {"channel": a.browser}
            # a browser-level scale factor (not an emulated one) is what makes the screencast high resolution
            browser = pw.chromium.launch(headless=not a.headed, **kw,
                                         args=[f"--force-device-scale-factor={DSF}", f"--window-size={W},{H}"])
            ctx = browser.new_context(no_viewport=True)
            ctx.add_init_script(OVERLAY)
            page = ctx.new_page()
            cdp = ctx.new_cdp_session(page)
            chrome = page.evaluate("[outerWidth - innerWidth, outerHeight - innerHeight]")
            win = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"width": W + chrome[0], "height": H + chrome[1]}})
            size = page.evaluate("[innerWidth, innerHeight]")
            if abs(size[0] - W) > 2 or abs(size[1] - H) > 2:
                page.set_viewport_size({"width": W, "height": H})
                print(f"warning: window is {size}, using an emulated viewport (softer zoom)")

            def on_frame(e):
                path = tmp / "frames" / f"{len(frames):06d}.jpg"
                path.write_bytes(base64.b64decode(e["data"]))
                frames.append((e["metadata"]["timestamp"], path))
                cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

            cdp.on("Page.screencastFrame", on_frame)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92,
                                              "maxWidth": int(W * DSF), "maxHeight": int(H * DSF)})
            demo = Demo(page, a.pace, clips)
            run(demo)
            cdp.send("Page.stopScreencast")
            ctx.close()
            browser.close()
        print(f"captured {len(frames)} frames at {Image.open(frames[-1][1]).size}")
        cases = tmp / "data" / "cases" / "PDI-SYN"
        latest = max((d for d in cases.glob("v*") if d.name[1:].isdigit()), key=lambda d: int(d.name[1:]))
        dest = OUT / "sample_outputs"
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(latest, dest)
        t0 = frames[0][0]
        if demo.timeline:
            srt = OUT / "Pramaan_demo_narration.srt"
            srt.write_text("\n".join(f"{i}\n{srt_time(t - t0)} --> {srt_time(t - t0 + secs)}\n{NARRATION[k]}\n"
                                     for i, (t, k, _w, secs) in enumerate(demo.timeline, start=1)), encoding="utf-8")
        mp4 = OUT / "Pramaan_demo.mp4"
        render(frames, demo, mp4, tmp)
        (OUT / "Pramaan_demo.webm").unlink(missing_ok=True)
        print(f"video: {mp4}")
        print(f"screenshots: {SHOTS} ({len(list(SHOTS.glob('*.png')))})")
    finally:
        srv.terminate()
        srv.wait(10)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
