"""Offline, synthetic demonstration of a provenance-first intelligence pipeline."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

AS_OF = "2026-11-26T16:00:00Z"
MAX_AGE = timedelta(hours=24)
KINDS = {"rss", "telegram", "filing", "macro"}


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timezone required")
    return parsed.astimezone(timezone.utc)


def canonical_url(value: str) -> str:
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or any(c in value for c in "\r\n\t <>()")):
        raise ValueError("plain HTTPS source URL required")
    # Only fragment removal: query parameters may identify a different article.
    return urlunsplit((url.scheme, url.netloc.lower(), url.path, url.query, ""))


def build(rows: list[dict], analyses: list[dict], as_of: str = AS_OF) -> dict:
    now = timestamp(as_of)
    accepted, rejected, seen_ids, seen_urls = [], [], set(), set()
    for index, raw in enumerate(rows):
        try:
            row = {key: raw[key] for key in (
                "id", "kind", "source", "url", "published_at", "observed_at",
                "title", "body", "event", "stance")}
            if not all(isinstance(v, str) and v.strip() for v in row.values()):
                raise ValueError("nonempty strings required")
            if row["kind"] not in KINDS or row["stance"] not in {"support", "challenge", "context"}:
                raise ValueError("unknown kind or stance")
            published, observed = timestamp(row["published_at"]), timestamp(row["observed_at"])
            if published > now or observed > now or published > observed:
                raise ValueError("future or inconsistent timestamp")
            if now - published > MAX_AGE:
                raise ValueError("stale")
            row["url"] = canonical_url(row["url"])
            if row["id"] in seen_ids or row["url"] in seen_urls:
                raise ValueError("duplicate id or canonical URL")
            accepted.append(row)
            seen_ids.add(row["id"])
            seen_urls.add(row["url"])
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            rejected.append({"row": index, "reason": str(exc)})

    sources = {row["id"]: row for row in accepted}
    groups: dict[str, list[dict]] = {}
    for row in sorted(accepted, key=lambda x: (timestamp(x["published_at"]), x["id"])):
        groups.setdefault(row["event"], []).append(row)

    by_event = {}
    for analysis in analyses:
        event = analysis["event"]
        if event in by_event:
            raise ValueError("duplicate analysis event")
        if event not in groups:
            raise ValueError("analysis has no accepted evidence")
        for key in ("summary", "implication", "uncertainty"):
            if not isinstance(analysis.get(key), str) or not analysis[key].strip():
                raise ValueError("analysis text missing")
        refs = analysis.get("evidence_ids")
        if not isinstance(refs, list) or not refs or any(
            not isinstance(ref, str) or ref not in sources or sources[ref]["event"] != event
            for ref in refs
        ):
            raise ValueError("unknown, rejected or cross-event evidence reference")
        by_event[event] = analysis

    events = []
    for event, evidence in groups.items():
        stances = {row["stance"] for row in evidence}
        conflict = {"support", "challenge"} <= stances
        analysis = by_event.get(event)
        events.append({
            "event": event, "title": evidence[0]["title"],
            "evidence": evidence, "analysis": analysis,
            "conflict": conflict, "review_required": conflict or analysis is None,
            "route": "review" if conflict or analysis is None else "brief",
        })
    payload = {"as_of": as_of, "mode": "synthetic-offline-replay",
               "analysis_provider": "hand-authored fixture; no model call",
               "input_count": len(rows), "accepted_count": len(accepted),
               "rejected": rejected, "events": events,
               "delivery": {"state": "not_attempted", "message_id": None}}
    identity = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    payload["run_id"] = sha256(identity).hexdigest()[:16]
    return payload


def markdown(report: dict) -> str:
    lines = ["# Telegram Intelligence · 示例简报", "",
             "> 全部为虚构数据；分析为人工编写的 fixture。未调用模型，未发送 Telegram。", "",
             f"时间：{report['as_of']} · Run: `{report['run_id']}`", "",
             f"输入 {report['input_count']} → 有效 {report['accepted_count']} → 事件 {len(report['events'])}", ""]
    for event in report["events"]:
        lines += [f"## {event['title']}", "",
                  f"状态：{'需人工复核' if event['review_required'] else '简报候选'} · 路由：{event['route']}", ""]
        analysis = event["analysis"]
        if analysis:
            lines += [f"**摘要：** {analysis['summary']}", "",
                      f"**可能影响：** {analysis['implication']}", "",
                      f"**不确定性：** {analysis['uncertainty']}", "",
                      "分析引用：" + ", ".join(analysis["evidence_ids"]), ""]
        else:
            lines += ["分析缺失，保留来源等待复核。", ""]
        if event["conflict"]:
            lines += ["**分歧：** 来源标签同时包含支持与质疑，不能将重复报道计作独立验证。", ""]
        for row in event["evidence"]:
            lines.append(f"- [{row['id']} · {row['source']}]({row['url']}) · {row['published_at']}")
        lines.append("")
    lines += ["## 处理记录", ""]
    lines += [f"- 输入行 {row['row'] + 1}：{row['reason']}" for row in report["rejected"]]
    lines += ["", "**发送状态：not_attempted**。生成文件不等于送达。", ""]
    return "\n".join(lines)


def html_preview(report: dict) -> str:
    cards = []
    for number, event in enumerate(report["events"], 1):
        analysis = event["analysis"]
        state = "Needs review" if event["review_required"] else "Brief candidate"
        content = "" if not analysis else "".join(
            f'<div class="section"><span>{label}</span><p>{escape(analysis[key])}</p></div>'
            for label, key in [("摘要", "summary"), ("可能影响", "implication"), ("不确定性", "uncertainty")])
        refs = "".join(f'<li><b>{escape(row["id"])}</b> · {escape(row["source"])} · {escape(row["kind"])}</li>'
                       for row in event["evidence"])
        cards.append(f'<article><div class="cardtop"><span>0{number} / {escape(event["event"])}</span>'
                     f'<em class="{"review" if event["review_required"] else "ready"}">{state}</em></div>'
                     f'<h2>{escape(event["title"])}</h2>{content}<ul>{refs}</ul></article>')
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Telegram Intelligence · Synthetic Demo</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#172d3b;font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}main{max-width:1200px;margin:auto;padding:42px 38px}.eyebrow{font-size:12px;font-weight:700;letter-spacing:2px;color:#326f80}.hero{display:flex;justify-content:space-between;gap:30px;border-bottom:1px solid #d8e2e7;padding-bottom:24px}h1{font-size:40px;line-height:1.2;margin:14px 0 12px;letter-spacing:-1.4px}.subtitle{max-width:680px;color:#526774;margin:0;font-size:17px}.stamp{text-align:right;white-space:nowrap;font-size:12px;color:#657d8a;padding-top:12px}.pill{display:inline-block;background:#dceef1;color:#226575;padding:5px 12px;border-radius:25px;font-weight:600}.funnel{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:24px 0}.stat{background:#fff;border:1px solid #dce4e9;border-radius:12px;padding:14px 20px}.stat strong{display:block;font-size:28px;line-height:1.25}.stat span{font-size:12px;color:#627a89}.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}article{background:#fff;border:1px solid #dce4e9;border-radius:16px;padding:24px}.cardtop{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:11px;color:#708490;letter-spacing:.3px}em{font-style:normal;border-radius:5px;padding:3px 8px;white-space:nowrap}.review{background:#fff1d4;color:#866126}.ready{background:#e3f1ed;color:#22644e}h2{font-size:22px;margin:18px 0 22px;line-height:1.45}.section{display:grid;grid-template-columns:72px 1fr;gap:12px;margin:14px 0}.section span{color:#7b8c96;font-size:12px;padding-top:3px}.section p{margin:0}ul{padding:16px 0 0;list-style:none;border-top:1px solid #e6ecef;margin:22px 0 0;font-size:11px;color:#6a8190}li{margin:4px 0}li b{color:#2d7485}footer{display:flex;justify-content:space-between;gap:24px;margin-top:24px;color:#738793;font-size:12px}.note{padding:12px 18px;border-radius:8px;background:#e7eef2;margin-top:22px;font-size:12px;color:#556f7e}@media(max-width:750px){main{padding:24px 18px}.hero{display:block}h1{font-size:30px}.stamp{text-align:left}.cards{grid-template-columns:1fr}.funnel{grid-template-columns:repeat(2,1fr)}footer{display:block}}
</style><main><div class="hero"><div><div class="eyebrow">TIANYU ZHOU / PRODUCT ENGINEERING</div><h1>Telegram Intelligence</h1><p class="subtitle">把分散的信息变成可追溯的分析。<br>多源聚合 · 去重与时效 · 证据与分歧 · 分主题简报</p></div><div class="stamp"><span class="pill">SYNTHETIC DEMO</span><p>Offline replay / No credentials<br>''' + escape(report["as_of"]) + '''</p></div></div><div class="funnel">''' + "".join(
        f'<div class="stat"><strong>{value}</strong><span>{label}</span></div>' for value, label in [
            (report["input_count"], "SOURCE ITEMS / 输入"), (report["accepted_count"], "ACCEPTED / 有效证据"),
            (len(report["events"]), "EVENTS / 合并事件"), ("0", "MESSAGES SENT / 实际发送")]) + '''</div><div class="cards">''' + "".join(cards) + '''</div><div class="note">可复现演示：来源、实体与内容均为虚构。分析文本、事件键和立场标签为预置 fixture；程序执行校验、去重、分组、引用检查与路由。</div><footer><span>COLLECT → VALIDATE → GROUP → ANALYZE → REVIEW → OUTBOX</span><span>Delivery: not_attempted · Evidence before conclusions</span></footer></main></html>'''


def run(input_path: Path, analysis_path: Path, output: Path, as_of: str) -> dict:
    report = build(json.loads(input_path.read_text()), json.loads(analysis_path.read_text()), as_of)
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    (output / "digest.md").write_text(markdown(report))
    (output / "demo.html").write_text(html_preview(report))
    # A draft outbox has no transport, token, recipient, receipt or resend mechanism.
    outbox = [{"run_id": report["run_id"], "event": event["event"], "route": event["route"],
               "state": "draft", "attempted": False, "message_id": None}
              for event in report["events"]]
    (output / "outbox.json").write_text(json.dumps(outbox, ensure_ascii=False, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(__file__).with_name("sources.fixture.json"))
    parser.add_argument("--analysis", type=Path, default=Path(__file__).with_name("analysis.fixture.json"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--as-of", default=AS_OF, help="Fixed replay timestamp, with timezone")
    args = parser.parse_args()
    result = run(args.input, args.analysis, args.output, args.as_of)
    print(f"{result['input_count']} input → {result['accepted_count']} accepted → "
          f"{len(result['events'])} events; delivery=not_attempted; run={result['run_id']}")
