"""Offline scoring of immutable merchant API captures. Never called by the writer."""
import json
from collections import Counter
from pathlib import Path

from server.owner_editor import publication_warning

ROOT = Path(__file__).resolve().parents[1] / "docs"
OUT = ROOT / "editorial-month"
SHOPS = {"apparel": "通勤女装", "photo": "个人写真", "software": "零售软件"}
MODELS = {"qwen": "qwen3.8-flash", "deepseek": "deepseek-v4.1-flash"}
PROBLEMS = ("原稿可试发", "未经证实的断言", "偏离原动作或偷换概念", "缺少判断办法或新信息", "套话、残句或书面腔", "冒犯或替顾客表态")
ISSUES = dict(ok="保留", fact="事实", drift="跑题", thin="信息不足", style="表达", tone="语气", repeat="重复")


def read(path):
    return json.loads(path.read_text())


def rate(note):
    return note[0] in "发传"


def save(name, lines):
    (OUT / name).write_text("\n".join(lines).rstrip()+"\n")


def main():
    grades = read(OUT/"notes.json")
    old = read(ROOT/"month-series"/"series.json")
    notes = read(ROOT/"month-series"/"notes.json")
    results = {m: read(OUT/f"{m}.json") for m in MODELS}
    metrics = ["# 用相同的门店资料比较两款模型", "",
               "表中计数来自三份各 30 天的完整计划。可发数包含可转述数。采用模型正文包含原话配模型追问，原话整理单计。", "",
               "| 百炼模型 | 门店 | 可发 | 可转述 | 要修 | 退回 | 模型正文可发 / 采用 | 整理稿可发 / 采用 | 秒 | 调用 |",
               "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    checks, costs = [], []
    for m, model in MODELS.items():
        calls = []
        for shop, label in SHOPS.items():
            series = results[m][shop]
            assert all(r["ok"] and r["model"] == model and r["platform"] == "bailian" for r in series["calls"])
            calls.extend(series["calls"])
            rows = series["days"]
            assert len(rows) == len(old[shop]["days"]) == len(grades[shop]) == 30
            counts, authors, direct = Counter(), Counter(), Counter()
            for day, (row, oldrow, g, note) in enumerate(zip(rows, old[shop]["days"], grades[shop], notes[shop]), 1):
                assert day == row["day"] == oldrow["day"]
                assert oldrow["source"] in row["source"] and oldrow.get("partner", "") in row["source"]
                assert (g["problem"] == 0) == (note[0] == "发")
                grade = g[m]
                assert grade[0] in "发传修退" and len(grade) > 1
                counts[grade[0]] += 1
                author = row["author"]
                authors[author] += 1
                if rate(grade):
                    assert not row.get("reviewHint")
                    direct[author] += 1
                if author == "模型写作":
                    assert (row["socialPost"] in [row["候选"][key] for key in row.get("复核", [])]
                            or (row["socialPost"] == row.get("补稿") and row.get("补稿复核") == ["A"]))
                    if publication_warning(row["socialPost"], row["source"]):
                        checks.append(f"{model} · {label} · 第 {day} 天 · {grade}")
            metrics.append(f"| {model} | {label} | {sum(direct.values())} | {counts['传']} | {counts['修']} | {counts['退']} | "
                           f"{direct['模型写作']} / {authors['模型写作']} | {direct['原话整理']} / {authors['原话整理']} | "
                           f"{series['seconds']} | {len(series['calls'])} |")
        costs.append(f"- {model} 共 {len(calls)} 次成功调用，输入 {sum(c['input_tokens'] for c in calls):,} tokens，"
                     f"输出 {sum(c['output_tokens'] for c in calls):,} tokens。")
    metrics += ["", *costs, "", "上述用量只含存档的两轮完整验收。探索、小样、此前迭代另耗额度。服务端每份计划仍只记一次咨询，积分不变。", "",
                "## 逐条复盘原来需要修改的 64 篇", "",
                "按最影响发布的一个问题归类。同日比较的是相同的店主证据，模型未读旧稿或编辑打分。分子为这次可直接发布的篇数。", "",
                "| 旧稿主要问题 | 篇数 | Qwen 可发 | DeepSeek 可发 |", "|---|---:|---:|---:|"]
    for code in (1, 2, 3, 4, 5, 0):
        group = [g for shop in SHOPS for g in grades[shop] if g["problem"] == code]
        metrics.append(f"| {PROBLEMS[code]} | {len(group)} | {sum(rate(g['qwen']) for g in group)} | {sum(rate(g['deepseek']) for g in group)} |")
    metrics += ["", "## 定稿后新增的核对提示", "",
                "将上线前的保守检查离线应用于这 180 篇原始返回值。以下条目会额外提示发前核对，不直接复用到今天。原始记录和打分保持不动。", "",
                *["- "+s for s in checks]]
    save("metrics.md", metrics)
    for shop, label in SHOPS.items():
        lines = [f"# {label} · 30 天原文对读", "", "[总表](README.md) · [数据和旧稿归类](metrics.md)", "",
                 "传和发都计入可直接发布。传表示有明确的转述理由，修表示要修改，退表示存在事实、逻辑或分寸问题。", ""]
        for idx, g in enumerate(grades[shop]):
            before = old[shop]["days"][idx]
            lines += [f"## 第 {idx+1} 天 · {PROBLEMS[g['problem']]}", "",
                      "店主材料　"+results["qwen"][shop]["days"][idx]["source"], "",
                      "**上轮**　"+before["socialPost"], "", notes[shop][idx], ""]
            for m, model in MODELS.items():
                r = results[m][shop]["days"][idx]
                verdict = g[m]
                lines += [f"**{model} · {verdict[0]} · {r['author']}**　{r['socialPost']}", "", verdict[1:]]
                if r.get("reviewHint"):
                    lines += ["", "商家提示　"+r["reviewHint"]]
                lines += [""]
            lines += ["<details><summary>初稿、改稿和复核记录</summary>", ""]
            for m, model in MODELS.items():
                r = results[m][shop]["days"][idx]
                lines += [f"**{model}**", "", "- 初稿　"+(r.get("笔记") or "未取到"),
                          "- 初审　"+ISSUES.get(r.get("待校对"), "初稿未通过本地检查或无有效返回")]
                if r.get("改稿要求"):
                    lines.append("- 改稿任务　"+r["改稿要求"])
                if r.get("改稿"):
                    lines.append("- 改稿　"+r["改稿"])
                lines += [f"- {k}　{v}" for k, v in r.get("候选", {}).items()]
                lines.append("- 模型终审列为可选　"+("、".join(r.get("复核") or []) or "无"))
                if r.get("补稿"):
                    lines.append("- 补稿　"+r["补稿"]+"（"+("复核通过" if r.get("补稿复核") == ["A"] else "未获通过")+"）")
                lines += [""]
            lines += ["</details>", ""]
        save(shop+".md", lines)


if __name__ == "__main__":
    main()
