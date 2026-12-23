import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = ROOT / "data" / "science_test.json"

HTTP_HEADERS = {
    "User-Agent": "DailyProphetBot/1.0 (+https://github.com/h56m6d9gw7-droid/daily-prophet)",
    "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.8",
}

FEEDS = [
    ("NASA", "https://www.nasa.gov/news-release/feed/"),
    ("Phys.org", "https://phys.org/rss-feed/"),
    ("Quanta Magazine", "https://www.quantamagazine.org/feed/"),
    ("EOS Wetenschap", "https://www.eoswetenschap.eu/rss.xml"),
    ("Scientias", "https://scientias.nl/feed/"),
]

HARD_SKIP_HINTS = (
    "/video/", "/podcast",
    ".jpg", ".jpeg", ".png", ".webp",
)


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if tag else ""


def _is_article_url(url: str) -> bool:
    u = (url or "").strip().lower()
    if not u.startswith("http"):
        return False
    return not any(bad in u for bad in HARD_SKIP_HINTS)


def _extract_best_link(node: ET.Element) -> str:
    for child in node:
        if _local_tag(child.tag) == "link":
            href = (child.attrib.get("href") or child.text or "").strip()
            rel = (child.attrib.get("rel") or "").lower()
            if _is_article_url(href) and rel != "enclosure":
                return href
    for child in node:
        if _local_tag(child.tag) in ("guid", "id") and child.text:
            candidate = child.text.strip()
            if _is_article_url(candidate):
                return candidate
    return ""


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    txt = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", txt).strip()


def fetch_feed(name: str, url: str, limit: int = 3, max_chars: int = 1200) -> dict:
    result = {
        "source": name,
        "feed_url": url,
        "status": "ok",
        "error": None,
        "articles": [],
    }
    try:
        req = urllib.request.Request(url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_data = resp.read()

        root = ET.fromstring(xml_data)
        nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:limit]

        for node in nodes:
            title = desc = content_encoded = ""
            link = _extract_best_link(node)

            for child in node:
                t = _local_tag(child.tag)
                if t == "title" and child.text and not title:
                    title = child.text.strip()
                elif t in ("description", "summary") and child.text and not desc:
                    desc = _clean_html(child.text)
                elif t in ("encoded", "content") and child.text and not content_encoded:
                    content_encoded = _clean_html(child.text)

            text = content_encoded if len(content_encoded) > len(desc) else desc
            text = text[:max_chars]

            if title:
                result["articles"].append({
                    "title": title,
                    "text": text,
                    "text_length": len(text),
                    "link": link,
                })
    except Exception as exc:
        result["status"] = "error"
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def main() -> None:
    sources_out = []
    for name, url in FEEDS:
        print(f"Ophalen: {name} ({url})")
        sources_out.append(fetch_feed(name, url, limit=3))

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": sources_out,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Geschreven naar {OUT_JSON}")


if __name__ == "__main__":
    main()
