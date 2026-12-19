import base64
import json
import os
from pathlib import Path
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
    return (
        f"Vintage copperplate etching and fine crosshatched engraving for The Daily Prophet, "
        f"sepia and charcoal ink on aged parchment, subtle newsprint grain, {scene}, "
        f"no borders, no frames, no text, no watermarks."
    )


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
    payload = {
        "prompt": build_cover_prompt(edition),
        "width": 768,
        "height": 896,  # 7:8 verhouding
        "num_steps": 4,
    }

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

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise RuntimeError(f"Onverwachte response: {data}")
        COVER_PATH.write_bytes(base64.b64decode(b64))
        print("cover_today.png gegenereerd via Cloudflare Workers AI.")
    except Exception as exc:
        print(f"Cover-API mislukt (bestaande cover blijft staan): {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
