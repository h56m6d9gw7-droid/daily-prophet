import base64
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "dupe_boxes_preview.png"
DEFAULT_MODEL = "gemini-3-flash-preview"


def get_box_coords(b: dict) -> list[int] | None:
    for key in ("box_2d", "box"):
        coords = b.get(key)
        if isinstance(coords, list) and len(coords) == 4:
            return coords
    return None


def select_patches(boxes: list[dict], max_patches: int = 3) -> list[dict]:
    coords = []
    for b in boxes:
        raw = get_box_coords(b)
        if raw is not None:
            ymin, xmin, ymax, xmax = [int(v) for v in raw]
            coords.append((ymin, xmin, ymax, xmax, b))

    picked = []
    for ymin, xmin, ymax, xmax, b in coords:
        is_pair_dup = False
        for py0, px0, py1, px1, _ in picked:
            ov_y = max(0, min(ymax, py1) - max(ymin, py0))
            min_h = max(1, min(ymax - ymin, py1 - py0))
            if ov_y / min_h > 0.65 and abs(xmin - px0) > 80:
                is_pair_dup = True
                break
        if is_pair_dup:
            continue
        picked.append((ymin, xmin, ymax, xmax, b))
        if len(picked) >= max_patches:
            break

    return [item[4] for item in picked]

BODY_KEYS = ("A1_BODY", "A2_BODY", "A3_BODY", "CANON_BODY", "FLUFF_BODY")


def build_compact_edition_context(edition_path: Path | None, max_body_chars: int = 240) -> str:
    if not edition_path or not edition_path.exists():
        return ""
    try:
        data = json.loads(edition_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Waarschuwing: kon edition.json niet lezen ({exc}); verder zonder JSON.")
        return ""

    if not isinstance(data, dict):
        return ""

    bodies = {}
    for key in BODY_KEYS:
        txt = re.sub(r"\s+", " ", str(data.get(key) or "")).strip()
        if txt:
            bodies[key] = txt[:max_body_chars] + ("…" if len(txt) > max_body_chars else "")

    if not bodies:
        return ""
    return (
        "Edition bodies (for spotting duplicates/garbled repeats only; NOT for extra boxes):\n"
        + json.dumps(bodies, ensure_ascii=False)
    )


def detect_boxes(image_path: Path, api_key: str, model: str = DEFAULT_MODEL, edition_path: Path | None = None, ) -> tuple[str, list[dict], list[dict]]:
    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((1400, 1800))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=85)
        img_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    prompt = (
        "Inspect this newspaper cover for duplicated, near-identical, or garbled/repeated "
        "text columns or paragraphs side by side or nearby (for example, the same article body "
        "appearing twice in adjacent columns). Also flag the single most suspicious repeated "
        "column if one clearly stands out. Return ONLY valid JSON in this exact format:\n"
        '{"boxes": [{"box_2d": [ymin, xmin, ymax, xmax], "reason": "short note"}]}\n'
        "Use normalized integer coordinates from 0 to 1000. "
        'Only return {"boxes": []} if the page looks completely clean.'
    )

    edition_ctx = build_compact_edition_context(edition_path)
    if edition_ctx:
        prompt = f"{prompt}\n\n{edition_ctx}"

    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
        },
    }
    body = json.dumps(payload).encode("utf-8")

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={urllib.parse.quote(api_key)}"
    )
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.S)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"[{model}] Geen geldige JSON; raw: {raw_text[:400]!r}") from exc

    boxes = parsed.get("boxes") if isinstance(parsed, dict) else []
    valid = [b for b in boxes if isinstance(b, dict) and get_box_coords(b) is not None]
    if not valid:
        print(f"[{model}] 0 boxes; raw: {raw_text[:400]!r}")

    selected = select_patches(valid, max_patches=3)
    return model, valid, selected


def main() -> None:
    if len(sys.argv) < 2:
        print("Gebruik: python scripts/test_detect_dupes.py <pad/naar/cover.jpg>")
        sys.exit(1)

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY ontbreekt.")

    model_name = os.environ.get("GEMINI_DETECT_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

    src = Path(sys.argv[1])
    edition_arg = Path(sys.argv[2]) if len(sys.argv) >= 3 else None
    if not src.exists():
        raise FileNotFoundError(f"Bestand niet gevonden: {src}")

    model, raw_boxes, boxes = detect_boxes(
        src,
        api_key,
        model=model_name,
        edition_path=edition_arg,
    )

    with Image.open(src) as im:
        canvas = im.convert("RGB")
        w, h = canvas.size
        draw = ImageDraw.Draw(canvas)

        for i, b in enumerate(boxes, start=1):
            coords = get_box_coords(b)
            if not coords:
                continue
            ymin, xmin, ymax, xmax = [int(v) for v in coords]
            x0 = max(0, min(w - 1, int(xmin / 1000 * w)))
            y0 = max(0, min(h - 1, int(ymin / 1000 * h)))
            x1 = max(0, min(w, int(xmax / 1000 * w)))
            y1 = max(0, min(h, int(ymax / 1000 * h)))
            draw.rectangle((x0, y0, x1, y1), outline=(220, 30, 30), width=6)
            print(f"  [{i}] ({x0},{y0})-({x1},{y1}) | {b.get('reason', '')}")

    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(DEFAULT_OUT, format="PNG")
    print(f"Preview opgeslagen in {DEFAULT_OUT}")


if __name__ == "__main__":
    main()
