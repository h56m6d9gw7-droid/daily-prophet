import json
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
EDITION_PATH = ROOT / "edition.json"
OUT_PATH = ROOT / "latest.png"


def ensure_vrt_tags(data: dict) -> dict:
    for key in ("A1_BODY", "A2_BODY", "A3_BODY"):
        val = str(data.get(key, "")).strip()
        if val and "[vrt]" not in val.lower():
            data[key] = f"{val} [vrt]"
    return data


def main() -> None:
    if EDITION_PATH.exists():
        data = json.loads(EDITION_PATH.read_text(encoding="utf-8"))
    else:
        data = {"A1_HEADLINE": "Geen editie gevonden"}

    data = ensure_vrt_tags(data)
    EDITION_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Tijdelijke test-output zodat we eerst de GitHub-keten bewijzen.
    # Hier komt straks je echte build_page(...) uit Colab in de plaats.
    header = ROOT / "Header.PNG"
    if header.exists():
        img = Image.open(header).convert("RGB")
    else:
        img = Image.new("RGB", (1600, 2200), (235, 222, 194))
        draw = ImageDraw.Draw(img)
        draw.text((80, 80), str(data.get("A1_HEADLINE", "Daily Prophet")), fill=(20, 20, 20))

    img.save(OUT_PATH)
    print("Klaar:", OUT_PATH)


if __name__ == "__main__":
    main()
