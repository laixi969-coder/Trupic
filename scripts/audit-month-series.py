"""Rebuild the day-by-day comparisons from the saved public synthetic outputs, without network."""
import itertools
import json
import re
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "month-series"
SHOPS = {"apparel": "通勤女装", "photo": "个人写真", "software": "零售软件"}
MODEL = "qwen3.8-flash"


def read(name):
    return json.loads((OUT / name).read_text())


def clean(text):
    return re.sub(r"\W", "", text)


def grams(text, n):
    return {text[i:i+n] for i in range(len(text)-n+1)}


def dice(a, b, n=3):
    a, b = grams(a,n), grams(b,n)
    return 2 * len(a & b) / max(1,len(a)+len(b))


def stats(days, past=None):
    lines = [clean(r["socialPost"]) for r in days]
    other = [clean(r["socialPost"]) for r in past] if past else lines
    pairs = list(itertools.product(range(30), repeat=2) if past else itertools.combinations(range(30),2))
    assert len(lines) == len(other) == 30
    exact, close, wide = [], [], []
    for i,j in pairs:
        a,b = other[i], lines[j]
        key = f"{i+1}→{j+1}"
        if a == b:
            exact.append(key)
        if dice(a,b) >= .58:
            close.append(key)
        if dice(a,b) >= .58 or (min(len(a),len(b)) >= 20 and dice(a,b,2) >= .46):
            wide.append(key)
    return dict(exact=exact,close=close,wide=wide, openings=len({s[:4] for s in lines}),
                phrases=Counter(p for s in lines for p in sorted(grams(s,8))).most_common(1),
                flagged=sum(bool(r.get("reviewHint")) for r in days),
                written=sum(r.get("author")=="模型写作" for r in days))


def check(entry):
    assert all(c["model"] == MODEL and c["platform"] == "bailian" for c in entry["calls"])
    assert [i["day"] for i in entry["days"]] == list(range(1,31))
    assert all(i["socialPost"] and i["title"] and i["photoTip"] for i in entry["days"])


def post(row):
    return f'**{row["title"]}**　{row["socialPost"]}（{row["author"]}）'


def compare(key, name, base, now, manual):
    later = now["next"]
    notes = read("notes.json")[key]
    pending = read("checks.json")[key]
    labels = {"发":"可试发","修":"可改进","改":"先改再发"}
    assert len(notes) == 30
    for entry in (base,now,later):
        check(entry)
    a,b,c = (e["days"] for e in (base,now,later))
    edited = [{"socialPost":r["body"]} for r in manual]
    prev = {(r["source"], r["direction"]) for r in b}
    current = {(r["source"], r["direction"]) for r in c}
    cross = stats(c,b)
    titles = {clean(r["title"]) for r in c} & {clean(r["title"]) for r in b}
    out = [f"# {name}的两轮 30 天", "", "[回到实测说明](README.md) · [虚构输入](../owner-month/inputs.json)", "",
           "首月逐天列出同一序号下的结果。之前的精修稿只作独立参考，编排不保证同一天讲同一件事。次月另列，同一门店沿用首月记忆。", "",
           "## 发后反馈改变了什么", "",
           "| 做法 | 首月标记日 | 虚构结果 | 不标记时次月天数 | 标记后次月天数 |","|---|---|---|---:|---:|"]
    for f in now["feedback"]:
        out.append(f'| {f["source"]} | {"、".join(map(str,f["days"]))} | {f["outcome"]} | {f["control"]} | {f["adjusted"]} |')
    out += ["",f'两月按正文交叉检查 900 对。全文相同 {len(cross["exact"])} 对，三字高相似 {len(cross["close"])} 对，扩大检查后 {len(cross["wide"])} 对。标题完全相同 {len(titles)} 个，做法和切入点同时重复 {len(prev & current)} 组。',
            "", "扩大检查命中（首月日 → 次月日）　" + ("、".join(cross["wide"]) or "无"),"",
            "## 首月逐日对照",""]
    for old,new,ref in zip(a,b,manual,strict=True):
        out += [f'### 第 {new["day"]} 天 · {new["direction"]}',"",
                "改前　"+post(old),"","自动稿　"+post(new),"",
                f'精修参考　**{ref["title"]}**　{ref["body"]}',"", "拍法　"+new["photoTip"],""]
        grade, comment = notes[new["day"]-1].split(" ",1)
        out += [f"**{labels[grade]}**　{comment}",""]
        if hint := pending["first"]["hints"].get(str(new["day"])):
            out += ["独立事实核对　"+hint,""]
        if new.get("reviewHint"):
            out += ["系统提醒　"+new["reviewHint"],""]
    out += ["## 次月逐日自动稿",""]
    for row in c:
        out += [f'### 第 {row["day"]} 天 · {row["direction"]}',"",post(row),"","拍法　"+row["photoTip"],""]
        if hint := pending["next"]["hints"].get(str(row["day"])):
            out += ["独立事实核对　"+hint,""]
        if row.get("reviewHint"):
            out += ["系统提醒　"+row["reviewHint"],""]
    (OUT / (key+".md")).write_text("\n".join(out))
    return [stats(d) for d in [a,b,edited,c]], cross, titles, prev & current


def main():
    base, new, manual = read("before.json"), read("series.json"), read("../owner-month/edited.json")
    table = ["# 两个月的重复检查与调用记录", "", "[回到实测说明](README.md)", "",
             "| 门店 | 稿件 | 采用模型正文 | 不同开头 | 相同正文对 | 三字高相似对 | 扩大检查对 | 高频八字片段及篇数 |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    total = Counter()
    calls = []
    crossing = []
    for key,name in SHOPS.items():
        groups, cross, titles, repeat = compare(key,name,base[key],new[key],manual[key])
        for label,g in zip(("改前","首月","精修参考","次月"),groups):
            instance,n = g["phrases"][0]
            count = g["written"] if label != "精修参考" else "—"
            table.append(f'| [{name}]({key}.md) | {label} | {count} | {g["openings"]} | {len(g["exact"])} | {len(g["close"])} | {len(g["wide"])} | {instance} × {n} |')
            total[label+"模型"] += g["written"]
            total[label+"高相似"] += len(g["close"])
            total[label+"扩大"] += len(g["wide"])
        crossing.append(f'| {name} | {len(cross["exact"])} | {len(cross["close"])} | {len(cross["wide"])} | {len(titles)} | {len(repeat)} |')
        for label,entry in zip(("改前","首月","次月"),(base[key],new[key],new[key]["next"])):
            log = entry["calls"]
            ok = sum(c["ok"] for c in log)
            calls.append(f'| {name} | {label} | {ok}/{len(log)} | {entry.get("seconds","—")} | '+
                         ("、".join(str(c["error"]) for c in log if not c["ok"]) or "—")+" |")
    table += ["","## 两个月交叉比较","","| 门店 | 全文相同 | 三字高相似 | 扩大检查 | 重复标题 | 重复做法及切入点 |",
              "|---|---:|---:|---:|---:|---:|", *crossing, "", "## 真实平台请求","","| 门店 | 轮次 | 成功数 / 请求数 | 单份计划耗时（秒） | 失败原因 |",
              "|---|---|---:|---:|---|", *calls,"",
              "成功表示模型返回了有效结构。正文还需经过选稿。单份耗时包括并行请求和补写，不能用各请求耗时直接相加。","","## 核算口径","",
              "每店每月 30 篇，两两比较 435 对。按门店跨月全比较 900 对。去掉标点与空白后，前四字计开头。三字高相似按去重后的连续三字集合计算，两倍交集大小除以两个集合大小之和，达到 0.58 就标记。扩大检查另计双方至少 20 字、连续两字集合相似度达到 0.46 的文案，两项取并集。每个八字片段在一篇里只计一次。手工精修与自动稿用同一口径。","",
              "这些数可发现照抄和部分近似改写。相同物件反复出现、顾客感受相近或逻辑有误，仍需逐篇看。切入点是排题意图，模型未必完全采用。"]
    table.extend(["", "## 对已保存文案的独立复核", "",
                  "| 门店 | 首月可试发 | 可改进 | 先改再发 | 系统首月提示 | 系统次月提示 |", "|---|---:|---:|---:|---:|---:|"])
    for key, shop in SHOPS.items():
        grades = Counter(s[0] for s in read("notes.json")[key])
        passes = read("checks.json")[key]
        for record in passes.values():
            assert record["call"]["model"] == MODEL and record["call"]["platform"] == "bailian"
        table.append(f'| {shop} | {grades["发"]} | {grades["修"]} | {grades["改"]} | {len(passes["first"]["hints"])} | {len(passes["next"]["hints"])} |')
    table.extend(["", "前三列来自本次逐条编辑判断，后两列是独立核对提示数。核对不会改写稿件，未提示也不代表内容一定准确。",""])
    (OUT/"metrics.md").write_text("\n".join(table).rstrip()+"\n")
    print(total)


if __name__ == "__main__":
    main()
