"""The demo must redact exactly like the Python intake, and must not call the AI without consent.

    python tools/check_demo_privacy.py      (needs playwright + chromium)
"""
import asyncio
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from nexus.intake import redact   # noqa: E402
from playwright.async_api import async_playwright

SAMPLES = ["Call me on +91 98765 43210 or 9876543210, mail priya.s@uni.edu.in",
           "Aadhaar 1234 5678 9012, PAN ABCDE1234F", "Roll no 21BCE1234 and CS2021045, passport K1234567",
           "I failed 2 internals, fees 15000 due on 12/01/2026, room 204", "phone 09876543210 call 8123456789!",
           "write to a.b-c+d@mail.example.co.in today", "nothing personal here", "PAN abcde1234f lowercase stays"]


async def main() -> int:
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page()
        await pg.route("**/fonts.g*/**", lambda r: r.abort())
        hooked = (ROOT / "demo" / "index.html").read_text().replace("render();\n}", "window.__redact=redact;\nrender();\n}")
        f = ROOT / "demo" / ".privacy_check.html"
        f.write_text(hooked)
        try:
            await pg.goto(f.as_uri()); await pg.wait_for_timeout(300)
            bad = 0
            for s in SAMPLES:
                js = await pg.evaluate("t => window.__redact(t)", s)
                py_text, py_found = redact(s)
                if (js["text"], js["found"]) != (py_text, py_found):
                    bad += 1
                    print("MISMATCH", repr(s), "\n  py:", py_text, py_found, "\n  js:", js["text"], js["found"])
            # no consent -> the AI is never asked, even when it is available
            await pg.evaluate("""() => { window.claude = { use: async () => { window.__aiCalled = true; return null } } }""")
            await pg.goto(f.as_uri() + "#intake"); await pg.wait_for_timeout(300)
            await pg.evaluate("""() => { window.__aiCalled = false; window.claude = { use: async () => { window.__aiCalled = true; return null } } }""")
            await pg.fill("#inText", "My fees are unpaid, call 9876543210")
            await pg.click("#inGo"); await pg.wait_for_timeout(300)
            called = await pg.evaluate("window.__aiCalled")
            src = (await pg.inner_text("#inOut")).splitlines()[0]
            print("without consent, AI called:", called, "|", src)
            await pg.check("#cAI"); await pg.click("#inGo"); await pg.wait_for_timeout(300)
            called2 = await pg.evaluate("window.__aiCalled")
            print("with consent, AI asked:", called2)
            await b.close()
            ok = bad == 0 and called is False and called2 is True
            print("OK" if ok else "FAILED")
            return 0 if ok else 1
        finally:
            f.unlink(missing_ok=True)

raise SystemExit(asyncio.run(main()))
