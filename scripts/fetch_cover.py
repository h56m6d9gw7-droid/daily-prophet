import base64
import json
import os
from pathlib import Path
import re
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
COVER_PATH = ROOT / "cover_today.png"
MODEL = "gemini-3-pro-image-preview"

def _clean(val: object, max_len: int | None = None) -> str:
    txt = re.sub(r"\s+", " ", str(val or "")).strip()
    if max_len is not None and len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def build_layout_prompt(edition: dict) -> str:
    edition_json = json.dumps(edition, indent=2, ensure_ascii=False)
    return (
        "Generate a single vertical newspaper interior layout block (aspect ratio 7:8), "
        "designed to sit strictly BELOW an existing masthead, capturing the chaotic, kinetic "
        "editorial energy of The Daily Prophet.\n\n"
        "Hard constraints (do not break):\n"
        '- NO newspaper title, NO "Daily Prophet" masthead, NO top date/weather/price bar, '
        "NO outer decorative page frame, NO watermarks.\n"
        "- NO vertical side-strips, NO left or right margin banners, NO bottom rubric bar, "
        "NO classified footer strip.\n"
        "- Keep all content cleanly inside the parchment area with a small natural inner margin; "
        "do not run text or borders up to the left, right, or bottom edges.\n"
        "- Base parchment color must match #C7AF8D across the full block with dark ink (#141210), "
        "subtle letterpress grain, and authentic print wear (no heavy edge vignette or bright "
        "white paper patches).\n"
        '- Every item below MUST appear clearly and legibly somewhere on the page, with "Muggle" '
        "titles preserved.\n"
        '- Preserve the exact tag "[vrt]" once at the end of A1, A2, and A3 as the source credit.\n\n'
        "Creative freedom (vary naturally each day):\n"
        "- Choose your own asymmetric, rebellious broadsheet composition; the lead story does NOT "
        "have to sit at the very top, and boxes/columns may interlock, overlap slightly, or wrap "
        "around engravings.\n"
        "- Vary typography across stories (condensed woodblock, gothic/blackletter accents, heavy "
        "drop caps, tilted stamps or badges) while keeping body text sharp enough to read.\n\n"
        "Content to weave into the layout:\n"
        '- Lead story: "{A1_HEADLINE}" — "{A1_SUBHEADLINE}" | Engraving: {A1_ILLUSTRATION} '
        '(caption: "{A1_CAPTION}") | Body: {A1_BODY}\n'
        '- Secondary story: "{A2_HEADLINE}" — {A2_BODY}\n'
        '- Brief: "{A3_HEADLINE}" — {A3_BODY}\n'
        '- Canon note: "{CANON_HEADLINE}" — {CANON_BODY}\n'
        '- Wizarding fluff: "{FLUFF_HEADLINE}" — {FLUFF_BODY}\n\n'
        f"{edition_json}"
    )

def call_gemini_image(api_key: str, prompt: str) -> bytes:
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(
                aspect_ratio="7:8",
            ),
        ),
    )

    candidates = getattr(response, "candidates", None) or []
    if not candidates or not getattr(candidates[0], "content", None):
        raise RuntimeError("Geen candidates/content in Gemini-response (mogelijk geblokkeerd).")

    for part in candidates[0].content.parts or []:
        inline = getattr(part, "inline_data", None)
        if inline and getattr(inline, "data", None):
            data = inline.data
            if isinstance(data, bytes):
                return data
            return base64.b64decode(data)

    raise RuntimeError("Geen inline image data in Gemini-response.")

def main() -> None:
    api_key = os.environ.get("GEMINI_PAID_API_KEY", "").strip()
    if not api_key or not EDITION_PATH.exists():
        print("Ontbrekende GEMINI_PAID_API_KEY of edition.json; cover_today.png overgeslagen.")
        return

    edition = json.loads(EDITION_PATH.read_text(encoding="utf-8"))
    prompt = build_layout_prompt(edition)
    print(f"Cover prompt lengte: {len(prompt)} tekens")

    try:
        img_bytes = call_gemini_image(api_key, prompt)
        COVER_PATH.write_bytes(img_bytes)
        print("cover_today.png gegenereerd via GEMINI_PAID_API_KEY.")
    except Exception as exc:
        print(f"Cover-API mislukt ({type(exc).__name__}: {exc}); bestaande cover blijft staan.")

if __name__ == "__main__":
    main()
