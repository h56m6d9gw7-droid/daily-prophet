import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = ROOT / "data" / "vrt_test.json"

VRT_RSS_URL = "https://vrtnws.be/nl.rss.articles.xml"
HTTP_HEADERS = {
    "User-Agent": "DailyProphetBot/1.0 (+https://github.com/h56m6d9gw7-droid/daily-prophet)",
    "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.5",
}

SCIENCE_HINTS = (
    "/wetenschap", "/ruimte", "/klimaat", "/gezondheid",
    "/tech", "/technologie", "/ai", "/onderzoek",
)
SIDE_HINTS = (
    "/cultuur", "/media", "/muziek", "/film", "/boeken",
    "/regio", "/dieren", "/lifestyle", "/opmerkelijk", "/expo",
)
HARD_SKIP_HINTS = (
    "/liveblog", "/video/", "/podcast",
    "images.vrt.be", ".jpg", ".jpeg", ".png", ".webp",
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


def _classify(item: dict) -> str:
    cats = " ".join(item.get("categories", []))
    hay = f"{item.get('link', '')} {cats} {item.get('title', '')}".lower()
    if any(h in hay for h in SCIENCE_HINTS):
        return "science"
    if any(h in hay for h in SIDE_HINTS):
        return "side"
    return "general"


def _fetch_body(link: str, fallback_desc: str, max_chars: int = 1800) -> str:
    body_text = fallback_desc
    if link:
        try:
            req = urllib.request.Request(link, headers=HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read()
            soup = BeautifulSoup(html, "html.parser")
            for bad in soup.select("nav, footer, aside, script, style, noscript"):
                bad.decompose()
            paragraphs = [
                p.get_text(" ", strip=True)
                for p in soup.select("article p, main p")
                if len(p.get_text(" ", strip=True)) > 45
            ]
            if paragraphs:
                body_text = " ".join(paragraphs)
        except Exception as exc:
            print(f"Artikeltekst overgeslagen ({link}): {exc}")
    return re.sub(r"\s+", " ", body_text).strip()[:max_chars]


def main() -> None:
    req = urllib.request.Request(VRT_RSS_URL, headers=HTTP_HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:35]

    candidates = []
    skipped_no_link = 0
    for node in nodes:
        title = desc = ""
        categories = []
        link = _extract_best_link(node)

        for child in node:
            t = _local_tag(child.tag)
            if t == "title" and child.text and not title:
                title = child.text.strip()
            elif t in ("summary", "description", "content") and child.text and not desc:
                desc = BeautifulSoup(child.text, "html.parser").get_text(" ", strip=True)
            elif t == "category" and child.text:
                categories.append(child.text.strip())

        if not title:
            continue
        if not link:
            skipped_no_link += 1
            continue

        candidates.append({
            "title": title,
            "desc": desc,
            "link": link,
            "categories": categories,
        })

    picked = []
    used = set()

    def take(role: str, pred) -> None:
        for c in candidates:
            if c["link"] in used:
                continue
            if pred(c):
                body = _fetch_body(c["link"], c["desc"])
                picked.append({
                    "role": role,
                    "bucket": _classify(c),
                    "categories": c["categories"],
                    "title": c["title"],
                    "text": body,
                    "source": "VRT NWS",
                    "link": c["link"],
                })
                used.add(c["link"])
                return

    take("lead", lambda c: True)
    take("science", lambda c: _classify(c) == "science")
    take("side", lambda c: _classify(c) == "side")

    for c in candidates:
        if len(picked) >= 3:
            break
        if c["link"] in used:
            continue
        body = _fetch_body(c["link"], c["desc"])
        picked.append({
            "role": "extra",
            "bucket": _classify(c),
            "categories": c["categories"],
            "title": c["title"],
            "text": body,
            "source": "VRT NWS",
            "link": c["link"],
        })
        used.add(c["link"])

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidates_checked": len(candidates),
        "skipped_no_link": skipped_no_link,
        "sample_links": [c["link"] for c in candidates[:8]],
        "articles": picked,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Geschreven naar {OUT_JSON} ({len(picked)} artikels uit {len(candidates)} kandidaten).")


if __name__ == "__main__":
    main()
