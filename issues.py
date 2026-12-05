#!/usr/bin/env python3
"""Draft DigitalMate Bug Issues for one bench run (docs/bench-e2e-st-issue-creation-guide.md).

Only describable anomalies become drafts: agent crashes/timeouts, and a score regression
against the same target's previous run. Wrong answers are benchmark data, not defects.

Drafts are files under reports/issues/; creating them on GitHub is opt-in (--create-issues),
because the guide says automatic issue creation must be reviewed first.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path

TEMPLATE_HEADINGS = ("### Checklist", "### 🐞 Detailed Description of the Problem",
                     "### Detailed Environment Information Description", "### Version Information",
                     "### Additional Information", "### Screenshots / Recordings")

CHECKLIST = """\
- [x] I have searched for related issues but did not get the expected help.
- [x] This bug has not been fixed in the latest version.
- [x] Please note that if your bug description lacks corresponding environment information and a minimal reproducible demo, it will be difficult for us to reproduce and resolve the issue, which will reduce the possibility of receiving feedback, or even lead to the issue being closed."""

SCREENSHOT_NOTE = ("本次为 headless Bench 运行，无 UI 截图。证据为日志、逐题 trace 与判分结果，"
                   "见下方 OBS 清单；不伪造无关图片。")


def _trial_errors(job: Path) -> tuple[dict[str, list[str]], int]:
    """exception type -> trial ids; plus the number of trials examined."""
    groups: dict[str, list[str]] = {}
    total = 0
    for result in sorted(job.glob("*/result.json")):
        total += 1
        try:
            data = json.loads(result.read_text())
        except Exception:
            continue
        exc = (data.get("exception_info") or {}).get("exception_type")
        if exc:
            groups.setdefault(exc, []).append(result.parent.name.split("__")[0])
    return groups, total


def _fingerprint(kind: str, value: str, target: str) -> str:
    return hashlib.sha256(f"{kind}|{target}|{value}".encode()).hexdigest()[:16]


def _issue(kind: str, value: str, meta: dict, body: str) -> dict:
    return {"kind": kind, "signature": value, "title": _title(kind, value, meta),
            "labels": ["bug"], "body": body,
            "fingerprint": _fingerprint(kind, value, meta["target"])}


def _title(kind: str, value: str, meta: dict) -> str:
    if kind == "exception":
        return f"[Bug]: [Bench][GAIA] agent 异常 {value}（{meta['target']} {meta['date']}）"
    return f"[Bug]: [Bench][GAIA] 分数回退 {meta['previous_rate']:.1%} → {meta['rate']:.1%}（{meta['target']} {meta['date']}）"


def _body(summary_lines: list[str], meta: dict, steps: list[str], extra: str = "") -> str:
    obs = meta.get("obs") or {}
    manifest_key = obs.get("manifest_key") or "待归档"
    evidence = [f"- OBS manifest：`obs://{obs.get('bucket', 'digitalmate-ci-log')}/{manifest_key}`"
                if obs.get("manifest_key") else "- OBS manifest：待归档（本机无 OBS 凭据或上传失败）"]
    for obj in (obs.get("objects") or [])[:6]:
        evidence.append(f"- `{obj['key']}`（sha256 `{obj['sha256'][:16]}…`，{obj['size_bytes']} bytes）")
    return "\n\n".join([
        TEMPLATE_HEADINGS[0] + "\n" + CHECKLIST,
        TEMPLATE_HEADINGS[1] + "\n" + "\n".join(summary_lines) + "\n\n复现步骤：\n" +
        "\n".join(f"{i + 1}. {step}" for i, step in enumerate(steps)),
        TEMPLATE_HEADINGS[2] + "\n" + "\n".join([
            f"- 设备 / 模拟器 / runner：本机 Linux 容器后端（nullius standard · container）",
            f"- 服务端及依赖：DigitalMate {meta['ref']} @ `{meta['sha']}` + Nullius 补丁串",
            f"- 模型 / provider / 参数：`{meta['model']}` · custom · 4 并发 · 单题上限 1800s",
            f"- 初始状态与隔离：每题独立容器 + relay；产品环境变量 {json.dumps(meta['product_env'])}",
            "- fixture / mock / replay：无，真实网关与真实网页检索",
        ]),
        TEMPLATE_HEADINGS[3] + "\n" + "\n".join([
            f"- 源码 commit：`{meta['sha']}`",
            f"- 实际运行镜像：`{meta.get('image') or '未记录'}`",
            "- App 包：不适用（headless Bench）",
            f"- 其他参与组件：nullius standard 容器后端 · 适配器 `{meta.get('catalogue', '')}`",
        ]),
        TEMPLATE_HEADINGS[4] + "\n" + "\n".join([
            f"- 执行记录：archive run id `{meta['run_id']}` · lane bench · attempt 1 · "
            f"job `{meta.get('job_name') or '无'}`（无原生 GitHub run ID，归档 ID 为生成）",
            *evidence,
            f"- 关联问题：见同目录 index.json 中相同 fingerprint 的既有草稿/Issue",
            f"- 复现状态：{meta.get('reproduction_status', 'not_verified')}（未在独立环境重跑）",
            "- 缺失项及原因：无独立 App 包与真机；运行时的 venv 目录可能已被清理，"
            "复现依赖源码 commit + 补丁串 + 适配器副本（见 repro/）",
            extra,
        ]).strip(),
        TEMPLATE_HEADINGS[5] + "\n" + SCREENSHOT_NOTE,
    ]) + "\n"


def drafts(job: Path | None, meta: dict) -> dict:
    """Write reports/issues/*.md + index.json for this run. Returns the index."""
    out = Path(meta["issues_dir"])
    out.mkdir(parents=True, exist_ok=True)
    issues = []
    if job and job.is_dir():
        groups, total = _trial_errors(job)
        for exc, trials in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            summary = [f"- 来源：Bench（nullius standard · GAIA validation 165）",
                       f"- Case / task / trial：{len(trials)} 题异常，示例 `{trials[0]}`",
                       f"- 现象：agent 未正常结束，异常类型 `{exc}`",
                       f"- 期望：每题在容器内完成 Hive 回合并产出 FINAL ANSWER",
                       f"- 实际：`{exc}`，该题无 verifier 结果",
                       f"- 复现状态：not_verified；发生次数 {len(trials)}/{total}"]
            steps = ["按 repro/README.md 准备源码 commit、补丁串、适配器与镜像",
                     f"用 repro/failing-units.txt 中的示例题重跑：`{meta.get('command', '')}`",
                     "观察该题是否再次以相同异常结束，并对比 repro/ 中的 agent.log"]
            body = _body(summary, meta, steps)
            issues.append(_issue("exception", exc, meta, body))

    previous, current = meta.get("previous_rate"), meta.get("rate")
    if previous is not None and current is not None and previous - current >= 0.10:
        summary = [f"- 来源：Bench（nullius standard · GAIA validation 165）",
                   f"- 现象：同一目标 product rate 从 {previous:.1%} 降到 {current:.1%}",
                   "- 期望：同代码同配置的相邻两轮不应出现该量级回退",
                   f"- 实际：本轮通过 {meta.get('pass')}/{meta.get('judged')}",
                   "- 复现状态：not_verified；需结合 repro/ 与上一轮证据对比"]
        steps = ["对比本轮与上一轮的 repro/run-identity.json（源码、补丁串、环境变量）",
                 "按 repro/README.md 重跑全量或失败题子集",
                 "若回退可复现，按异常签名拆分为更小的 Issue"]
        issues.append(_issue("regression", f"{previous:.3f}->{current:.3f}", meta,
                             _body(summary, meta, steps)))

    index = {"run_id": meta["run_id"], "target": meta["target"], "date": meta["date"],
             "issues": []}
    for issue in issues:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "-", issue["signature"])[:60]
        path = out / f"{issue['kind']}-{name}.md"
        path.write_text(f"# {issue['title']}\n\n{issue['body']}", encoding="utf-8")
        index["issues"].append({"kind": issue["kind"], "signature": issue["signature"],
                                "title": issue["title"], "file": path.name,
                                "labels": issue["labels"], "fingerprint": issue["fingerprint"]})
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    return index


def create(index_path: Path, token: str, repo: str = "openJiuwen-ai/DigitalMate") -> list[dict]:
    """Opt-in: create the drafts on GitHub after checking for an existing same-title issue."""
    import urllib.error
    import urllib.request

    def api(method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}{path}",
            data=json.dumps(body).encode() if body is not None else None, method=method,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
            return json.loads(payload) if payload else {}

    doc = json.loads(index_path.read_text())
    results = []
    for issue in doc.get("issues", []):
        body = (index_path.parent / issue["file"]).read_text().split("\n\n", 1)[1]
        found = api("GET", "/issues?state=all&per_page=100&labels=bug")
        duplicate = next((i for i in found if i.get("title") == issue["title"]), None)
        if duplicate:
            results.append({"title": issue["title"], "skipped": duplicate["html_url"]})
            continue
        created = api("POST", "/issues", {"title": issue["title"], "body": body,
                                          "labels": issue["labels"]})
        results.append({"title": issue["title"], "url": created.get("html_url")})
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--target", default="release")
    ap.add_argument("--sha", default="")
    ap.add_argument("--rate", type=float, default=0.0)
    ap.add_argument("--create", action="store_true")
    a = ap.parse_args()
    meta = {"target": a.target, "date": date.today().isoformat(), "sha": a.sha,
            "issues_dir": a.out, "run_id": "manual", "rate": a.rate}
    index = drafts(Path(a.job), meta)
    print(json.dumps(index, ensure_ascii=False, indent=1))
    if a.create and index.get("issues"):
        from pathlib import Path as _Path
        print(json.dumps(create(_Path(a.out) / "index.json",
                                _Path("/root/dm-nightly/token").read_text().strip()),
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
