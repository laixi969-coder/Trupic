"""Rebuild the 90 paired readings. No external judge, traffic data or model required."""
import json
import re
from collections import Counter
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs" / "owner-month"
NAMES = {"apparel": "通勤女装", "photo": "个人写真", "software": "零售软件"}


def read(name):
    return json.loads((ROOT / (name+".json")).read_text())


def stats(rows):
    assert [r["day"] for r in rows] == list(range(1, 31))
    copy = [re.sub(r"\W", "", r.get("socialPost") or r["body"]) for r in rows]
    triples = [{s[i:i+3] for i in range(len(s)-2)} for s in copy]
    pairs = [(i+1, j+1) for i,j in combinations(range(30),2)
             if 2*len(triples[i] & triples[j]) >= .58*(len(triples[i])+len(triples[j]))]
    words = Counter(s[i:i+8] for s in copy for i in range(len(s)-7))
    fragment = words.most_common(1)[0][0]
    if not all(copy):
        raise ValueError("缺少正文")
    return [len(set(copy)),len({w[:4] for w in copy}),len(pairs),
            f"{fragment}（{sum(fragment in s for s in copy)}天）"]


before, after, edited = map(read, ("before","after","edited"))
for key, name in NAMES.items():
    results = [before[key]["days"], after[key]["days"], edited[key]]
    assert len(before[key]["confirmed"]) == 1 and len(after[key]["confirmed"]) > 1
    counts = Counter(r["author"] for r in results[1])
    calls = after[key]["calls"]
    print(name, len(calls), sum(r["ok"] for r in calls), counts, sum(bool(r.get("reviewHint")) for r in results[1]))
    doc = [f"# {name} · 完整 30 天", "",
           "[读法和实验边界](README.md) · [原始材料](inputs.json) · [旧版记录](before.json) · [新版记录](after.json)","",
           "前两版是系统保存的原文。精修稿由本次助手逐条重写，供选稿、评审和离线测试，未写进产品。","",
           "| 版本 | 不同正文 | 不同开头 | 高相似对数 | 最常重现的八字片段 |","|---|---:|---:|---:|---|"]
    for version, rows in zip(("旧版","新版自动稿","单独精修"),results):
        summary = stats(rows)
        print(version, summary)
        doc.append("| "+" | ".join(map(str,[version,*summary]))+" |")
    doc.extend(["",f"本轮月计划发起 {len(calls)} 次模型请求，{sum(r['ok'] for r in calls)} 次返回有效结构。"
                f"按最终入库来源分，{counts['模型写作']} 天采用模型正文，{counts['模型标题']} 天只采用模型标题，"
                f"{counts['原话整理']} 天使用本地整理稿。", "", "## 老板核对过的线索", ""])
    doc.extend("- "+s for s in after[key]["confirmed"])
    doc.extend(["","## 每日对照",""])
    for old, new, draft in zip(*results):
        hint = new.get("reviewHint")
        doc.extend([f"### 第 {new['day']} 天　{draft['title']}","",
                    f"**旧版**　{old['socialPost']}","",
                    f"**新版自动稿 · {new['author']} · {new['title']}**","",new["socialPost"],"",
                    f"拍法　{new['photoTip']}",""])
        if hint:
            doc.extend(["系统提醒　"+hint,""])
        doc.extend(["**单独精修**　"+draft["body"],"", "选稿理由　"+draft["reason"],""])
    (ROOT/(key+".md")).write_text("\n".join(doc))
