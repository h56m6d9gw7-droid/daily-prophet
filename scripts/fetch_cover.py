import base64
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
COVER_PATH = ROOT / "cover_today.png"
MODEL = "@cf/black-forest-labs/flux-1-schnell"
MAX_PROMPT_LEN = 2040


def _clean(val: object, max_len: int | None = None) -> str:
    txt = re.sub(r"\s+", " ", str(val or "")).strip()
    if max_len is not None and len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def build_layout_prompt(edition: dict) -> str:
    a1_head = _clean(edition.get("A1_HEADLINE"), 110)
    a1_sub = _clean(edition.get("A1_SUBHEADLINE"), 90)
    a1_ill = _clean(edition.get("A1_ILLUSTRATION"), 140)
    a1_cap = _clean(edition.get("A1_CAPTION"), 100)
    a1_body = _clean(edition.get("A1_BODY"), 260)

    a2_head = _clean(edition.get("A2_HEADLINE"), 90)
    a2_body = _clean(edition.get("A2_BODY"), 180)

    a3_head = _clean(edition.get("A3_HEADLINE"), 90)
    a3_body = _clean(edition.get("A3_BODY"), 160)

    canon_head = _clean(edition.get("CANON_HEADLINE"), 80)
    canon_body = _clean(edition.get("CANON_BODY"), 140)

    fluff_head = _clean(edition.get("FLUFF_HEADLINE"), 80)
    fluff_body = _clean(edition.get("FLUFF_BODY"), 140)

    header = (
        "Vertical newspaper interior layout block (7:8), strictly BELOW existing masthead, "
        "Daily Prophet energy. NO title/masthead, NO date/weather/price bar, NO outer frame, "
        "NO watermarks, NO side-strips, NO bottom footer bar. Inner parchment margins, aged "
        "tan/sepia paper, dark ink, letterpress grain. Keep Muggle titles and exact '[vrt]' tags "
        "on A1-A3. Asymmetric interlocking columns, varied woodblock/blackletter/drop-cap typography. "
    )
    content = (
        f'A1: "{a1_head}" — "{a1_sub}" | Art: {a1_ill} ({a1_cap}) | {a1_body} '
        f'A2: "{a2_head}" — {a2_body} '
        f'A3: "{a3_head}" — {a3_body} '
        f'Canon: "{canon_head}" — {canon_body} '
        f'Fluff: "{fluff_head}" — {fluff_body}'
    )

    prompt = header + content
    if len(prompt) > MAX_PROMPT_LEN:
        # Laatste vangnet: kort content verder in zodat header + regels intact blijven
        allowed_content = max(200, MAX_PROMPT_LEN - len(header))
        prompt = header + content[:allowed_content]
    return prompt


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
    print(f"Cover prompt lengte: {len(prompt)}/{MAX_PROMPT_LEN}")

    for idx, payload in enumerate(
        [{"prompt": prompt, "steps": 4}, {"prompt": prompt}],
        start=1,
    ):
        try:
            COVER_PATH.write_bytes(call_workers_ai(account_id, api_token, payload))
            print(f"cover_today.png gegenereerd (poging {idx}).")
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            print(f"Poging {idx} HTTP {exc.code}: {detail[:500]}")
        except Exception as exc:
            print(f"Poging {idx} mislukt: {type(exc).__name__}: {exc}")

    print("Cover-API mislukt (bestaande cover blijft staan).")


if __name__ == "__main__":
    main()
