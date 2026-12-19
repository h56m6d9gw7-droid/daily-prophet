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


def build_cover_prompt(edition: dict) -> str:
    scene = (
        str(edition.get("A1_ILLUSTRATION") or "").strip()
        or str(edition.get("A1_CAPTION") or "").strip()
        or str(edition.get("A1_HEADLINE") or "Wizarding newspaper dispatch").strip()
    )
    prompt = (
        f"Vintage copperplate etching and fine crosshatched engraving for The Daily Prophet, "
        f"7:8 vertical composition, sepia and charcoal ink on aged parchment, subtle newsprint grain, "
        f"{scene}, no borders, no frames, no text, no watermarks."
    )
    return prompt[:1800]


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
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8", errors="replace")

    data = json.loads(raw)
    result = data.get("result") or {}
    b64 = result.get("image")
    if not b64:
        raise RuntimeError(f"Geen image in response: {raw[:400]}")
    return base64.b64decode(b64)


def main() -> None:
    account_id = os.environ.get("CF_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CF_API_TOKEN", "").strip()

    if not account_id or not api_token:
        print("Geen CF_ACCOUNT_ID of CF_API_TOKEN; cover_today.png overgeslagen.")
        return

    if not EDITION_PATH.exists():
        print("edition.json ontbreekt; cover_today.png overgeslagen.")
        return

    edition = json.loads(EDITION_PATH.read_text(encoding="utf-8"))
    prompt = build_cover_prompt(edition)

    payloads = [
        {"prompt": prompt, "steps": 4},
        {"prompt": prompt},
    ]

    for idx, payload in enumerate(payloads, start=1):
        try:
            img_bytes = call_workers_ai(account_id, api_token, payload)
            COVER_PATH.write_bytes(img_bytes)
            print(f"cover_today.png gegenereerd via Cloudflare Workers AI (poging {idx}).")
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            print(f"Poging {idx} HTTP {exc.code}: {detail[:500]}")
        except Exception as exc:
            print(f"Poging {idx} mislukt: {type(exc).__name__}: {exc}")

    print("Cover-API mislukt (bestaande cover blijft staan).")


if __name__ == "__main__":
    main()
