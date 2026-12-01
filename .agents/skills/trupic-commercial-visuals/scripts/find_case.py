"""Look up a handbook method by positive keywords, course title, URL or ID."""

import argparse
import json
import re
import unicodedata
from pathlib import Path


INDEX = Path(__file__).resolve().parents[1] / "references" / "cases.json"
GENERIC = {"案例", "课程", "教程", "产品", "商品", "图片", "海报", "广告", "品牌", "视频", "短片", "设计"}


def normalize(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def lookup(rows, terms, media, excluded, limit):
    query = normalize(" ".join(terms))
    number = re.fullmatch(r"(?:课程|教程|课例|案例)?[#编号第:]*([0-9]{4})", query)
    url = re.fullmatch(r"https?://(?:www\.)?super-i\.cn/info-([0-9]+)\.html(?:[?#].*)?", query)
    course_id = (number or url).group(1) if number or url else None
    terms = [normalize(term) for term in terms if normalize(term) not in GENERIC]
    exclusions = [normalize(term) for term in excluded if term.strip()]
    ranked = []
    for row in rows:
        title = normalize(row["title"])
        names = [title, *(normalize(tag) for tag in row["keywords"])]
        exact = course_id == row["id"] if course_id else query == title
        if course_id and not exact:
            continue
        if row["status"] == "case-only":
            if exact or any(term == alias for term in terms for alias in names):
                return {"status": "case-only", "title": row["title"], "source": row["source"],
                        "note": row["observation"]}
            continue
        if media and row["media"] not in ("both", media):
            if exact:
                return {"status": "different-media", "title": row["title"], "media": row["media"],
                        "source": row["source"]}
            continue
        if any(term in name for term in exclusions for name in names):
            if exact:
                return {"status": "excluded", "title": row["title"], "source": row["source"]}
            continue
        if exact:
            ranked = [((1, 0), row)]
            break
        # A second matching term is stronger evidence than one longer shared word.
        hits = []
        for term in terms:
            best = 0
            for name in names:
                if term == name:
                    best = max(best, 20 + len(name))
                elif len(term) >= 2 and (term in name or name in term):
                    best = max(best, min(len(term), len(name)))
            if best:
                hits.append(best)
        if hits:
            ranked.append(((len(hits), sum(hits)), row))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    fields = ("id", "title", "media", "direction", "observation", "source")
    cases = [{key: row[key] for key in fields} for _, row in ranked[:limit]]
    return {"status": "matched" if cases else "no-match", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description="按商品、表现手法、课名或课号查商业视觉方法。")
    parser.add_argument("keywords", nargs="+", help="肯定的查询词，也可用单个课号、课名或原页链接")
    parser.add_argument("--media", choices=("image", "video"), help="限定交付媒介")
    parser.add_argument("--exclude", action="append", default=[], help="回避的手法，可多次使用")
    parser.add_argument("--limit", choices=range(1, 6), type=int, default=3, help="最多返回几项，默认 3")
    args = parser.parse_args()
    rows = json.loads(INDEX.read_text(encoding="utf-8"))
    result = lookup(rows, args.keywords, args.media, args.exclude, args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
