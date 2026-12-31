import json
import re
import statistics
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from bs4 import BeautifulSoup

VRT_RSS_URL = "https://www.vrt.be/vrtnws/nl.rss.articles.xml"
LIMIT = 30
MAX_CHARS = 1800
MIN_CHECK = 700

OUT_JSON = Path(__file__).resolve().parent.parent / "data" / "vrt_lengths.json"


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    txt = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_link(node: ET.Element) -> str:
    for child in node:
        if _local_tag(child.tag) == "link":
            href = (child.attrib.get("href") or child.text or "").strip()
            rel = (child.attrib.get("rel") or "").lower()
            if href.startswith("http") and rel != "enclosure":
                return href
    return ""


def main() -> None:
    req = urllib.request.Request(VRT_RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    nodes = [el for el in root.iter() if _local_tag(el.tag) in ("entry", "item")][:LIMIT]
    print(f"Gevonden nodes: {len(nodes)}\n")

    results = []
    for idx, node in enumerate(nodes, start=1):
        title = desc = ""
        link = _extract_link(node)
        for child in node:
            t = _local_tag(child.tag)
            if t == "title" and child.text and not title:
                title = child.text.strip()
            elif t in ("summary", "description", "content") and child.text and not desc:
                desc = _clean_html(child.text)

        body_text = desc
        source = "rss_desc"
        if link:
            try:
                a_req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(a_req, timeout=10) as a_resp:
                    html = a_resp.read()
                soup = BeautifulSoup(html, "html.parser")
                paragraphs = [
                    p.get_text(" ", strip=True)
                    for p in soup.select("article p, main p")
                    if len(p.get_text(" ", strip=True)) > 40
                ]
                if not paragraphs:
                    all_p = [
                        p.get_text(" ", strip=True)
                        for p in soup.find_all("p")
                        if len(p.get_text(" ", strip=True)) > 40
                    ]
                    print(f"    DEBUG [{idx:02d}]: len_html={len(html)}, article/main p=0, all p={len(all_p)}")
                if paragraphs:
                    body_text = " ".join(paragraphs)
                    source = "html"
            except Exception as exc:
                print(f"[{idx:02d}] Fout bij {link}: {exc}")

        raw_clean = re.sub(r"\s+", " ", body_text).strip()
        capped = raw_clean[:MAX_CHARS]
        chars = len(raw_clean)
        words = len(raw_clean.split())

        results.append({
            "index": idx,
            "title": title,
            "source": source,
            "chars_raw": chars,
            "chars_capped": len(capped),
            "words_raw": words,
            "link": link,
        })
        print(f"[{idx:02d}] {chars:4d} chars | {words:3d} w | {source:8s} | {title[:60]}")

    char_list = [r["chars_raw"] for r in results]
    word_list = [r["words_raw"] for r in results]
    html_only = [r["chars_raw"] for r in results if r["source"] == "html"]

    if char_list:
        print("\n--- Samenvatting ---")
        print(f"Artikels gecontroleerd: {len(results)} (HTML geslaagd: {len(html_only)})")
        print(f"Tekens (raw)   : min={min(char_list)}, gem={round(statistics.mean(char_list))}, mediaan={round(statistics.median(char_list))}, max={max(char_list)}")
        print(f"Woorden (raw)  : min={min(word_list)}, gem={round(statistics.mean(word_list))}, mediaan={round(statistics.median(word_list))}, max={max(word_list)}")
        print(f">= {MIN_CHECK} tekens  : {sum(c >= MIN_CHECK for c in char_list)}/{len(char_list)}")
        print(f">= {MAX_CHARS} tekens (wordt afgekapt): {sum(c >= MAX_CHARS for c in char_list)}/{len(char_list)}")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nOpgeslagen in {OUT_JSON}")


if __name__ == "__main__":
    main()
