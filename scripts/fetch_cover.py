import base64
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
COVER_PATH = ROOT / "cover_today.png"
MODEL = "@cf/black-forest-labs/flux-1-schnell"


def build_layout_prompt(edition: dict) -> str:
    a1_head = str(edition.get("A1_HEADLINE", "")).strip()
    a1_sub = str(edition.get("A1_SUBHEADLINE", "")).strip()
    a1_ill = str(edition.get("A1_ILLUSTRATION", "")).strip()
    a1_cap = str(edition.get("A1_CAPTION", "")).strip()
    a1_body = str(edition.get("A1_BODY", "")).strip()

    a2_head = str(edition.get("A2_HEADLINE", "")).strip()
    a2_body = str(edition.get("A2_BODY", "")).strip()

    a3_head = str(edition.get("A3_HEADLINE", "")).strip()
    a3_body = str(edition.get("A3_BODY", "")).strip()

    canon_head = str(edition.get("CANON_HEADLINE", "")).strip()
    canon_body = str(edition.get("CANON_BODY", "")).strip()

    fluff_head = str(edition.get("FLUFF_HEADLINE", "")).strip()
    fluff_body = str(edition.get("FLUFF_BODY", "")).strip()

    return (
        "Generate a single vertical newspaper interior layout block (aspect ratio 7:8), "
        "designed to sit strictly BELOW an existing masthead, capturing the chaotic, "
        "kinetic editorial energy of The Daily Prophet.\n\n"
        "Hard constraints (do not break):\n"
        '- NO newspaper title, NO "Daily Prophet" masthead, NO top date/weather/price bar, '
        "NO outer decorative page frame, NO watermarks.\n"
        "- NO vertical side-strips, NO left or right margin banners, NO bottom rubric bar, "
        "NO classified footer strip.\n"
        "- Keep all content cleanly inside the parchment area with a small natural inner margin; "
        "do not run text or borders up to the left, right, or bottom edges.\n"
        "- Warm aged tan/sepia parchment with dark ink, subtle letterpress grain, "
        "and authentic print wear.\n"
        '- Every item below MUST appear clearly and legibly somewhere on the page, '
        'with "Muggle" titles preserved.\n'
        '- Preserve the exact tag "[vrt]" at the end of A1, A2, and A3 as the source credit.\n\n'
        "Creative freedom (vary naturally each day):\n"
        "- Choose your own asymmetric, rebellious broadsheet composition; the lead story does "
        "NOT have to sit at the very top, and boxes/columns may interlock, overlap slightly, "
        "or wrap around engravings.\n"
        "- Vary typography across stories (condensed woodblock, gothic/blackletter accents, "
        "heavy drop caps, tilted stamps or badges) while keeping body text sharp enough to read.\n\n"
        "Content to weave into the layout:\n"
        f'- Lead story: "{a1_head}" — "{a1_sub}" | Engraving: {a1_ill} '
        f'(caption: "{a1_cap}") | Body: {a1_body}\n'
        f'- Secondary story: "{a2_head}" — {a2_body}\n'
        f'- Brief: "{a3_head}" — {a3_body}\n'
        f'- Canon note: "{canon_head}" — {canon_body}\n'
        f'- Wizarding fluff: "{fluff_head}" — {fluff_body}'
    )


def call_workers_ai(account_id: str, api_token: str, payload: dict) -> bytes:
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{MODEL}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "User-Agent": "DailyProphetBot/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        raw = resp.read().decode("utf-8", errors="replace")

    data = json.loads(raw)
    b64 = (data.get("result") or {}).get("image")
    if not b64:
        raise RuntimeError(f"Geen image in response: {raw[:400]}")
    return base64.b64decode(b64)


def main() -> None:
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CF_API_TOKEN", "").strip()
    if not account_id or not api_token or not EDITION_PATH.exists():
        print("Ontbrekende secrets of edition.json; cover_today.png overgeslagen.")
        return

    edition = json.loads(EDITION_PATH.read_text(encoding="utf-8"))
    prompt = build_layout_prompt(edition)

    for idx, payload in enumerate(
        [{"prompt": prompt, "steps": 4}, {"prompt": prompt}],
        start=1,
    ):
        try:
            COVER_PATH.write_bytes(call_workers_ai(account_id, api_token, payload))
            print(f"cover_today.png gegenereerd met volledige layout-prompt (poging {idx}).")
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            print(f"Poging {idx} HTTP {exc.code}: {detail[:500]}")
        except Exception as exc:
            print(f"Poging {idx} mislukt: {type(exc).__name__}: {exc}")

    print("Cover-API mislukt (bestaande cover blijft staan).")


if __name__ == "__main__":
    main()
