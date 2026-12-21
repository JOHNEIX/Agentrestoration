"""Offline task comparison and low-light gate diagnostics from a completed batch."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"src")]
from agentrestoration.core import digest, write_json
from experiments.experiment2.protocol import evaluate
from experiments.experiment2.supplement import OfficialLPIPS
from experiments.experiment2.tasks import TASKS


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    batch = args.batch.resolve()
    spec = json.loads((batch/"batch.json").read_text(encoding="utf-8"))
    published = ROOT/"experiments/experiment2/results"/batch.name
    published.mkdir(parents=True, exist_ok=True)
    info = {}
    for item in spec["runs"]:
        directory = Path(item["directory"])
        summary = json.loads((directory/"summary.json").read_text(encoding="utf-8"))
        supplement = json.loads((directory/"supplement/summary.json").read_text(encoding="utf-8"))
        info[item["dataset"]] = dict(directory=directory, summary=summary, supplement=supplement)
        for name in ("dataset_source.json", "pairing_preview.png"):
            if (directory/name).exists():
                shutil.copyfile(directory/name, published.parent/directory.name/name)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 3, figsize=(12, 10), layout="constrained")
    for row, (dataset, data) in zip(axes, info.items()):
        for ax, metric in zip(row, ("psnr", "ssim", "lpips")):
            values = [data["supplement"]["perceptual"]["groups"][g]["mean_lpips"] if metric == "lpips"
                      else data["summary"]["groups"][g]["mean"][metric] for g in "ABC"]
            ax.bar(list("ABC"), values, color=["#89a6cd", "#4391d3", "#36a477"])
            for i, value in enumerate(values):
                ax.text(i, value, f"{value:.4f}", ha="center", va="bottom", fontsize=9)
            ax.set_title(f"{dataset}: {metric.upper()} ({'lower' if metric=='lpips' else 'higher'} is better)")
            ax.grid(axis="y", alpha=.18)
    fig.suptitle("Task-wise A/B/C comparison; scene means after averaging repetitions")
    fig.savefig(published/"task_quality.png", dpi=160)
    plt.close(fig)

    data = info["lol_v1"]
    directory = data["directory"]
    scenes = {s["scene"]: s for s in json.loads((directory/"manifest.json").read_text(encoding="utf-8"))}
    scorer = OfficialLPIPS()
    cache, diagnostics = {}, []
    for path in sorted((directory/"trials").glob("*/*/C/*/record.json")):
        job = json.loads(path.read_text(encoding="utf-8"))
        if job["accepted"]:
            continue
        for candidate in job["candidates"]:
            proposed, effective = candidate.get("vlm_verdict", {}), candidate.get("verdict", {})
            if not (candidate["source"] == "tool" and proposed.get("decision") == "accept"
                    and proposed.get("quality_improved") is True and proposed.get("structure_preserved") is True
                    and proposed.get("appearance_change") == "normal_repair"
                    and candidate.get("checks", {}).get("appearance", {}).get("status") == "suspect"
                    and effective.get("decision") == "uncertain"):
                continue
            scene = scenes[job["experiment"]["scene"]]
            output = path.parent/candidate["path"]
            key = (digest(output), scene["reference_sha256"])
            if key not in cache:
                metrics = evaluate(output, scene["reference"], batch/"gate_evaluation"/(scene["scene"]+".png"))
                metrics["lpips"] = scorer(metrics["evaluated_image"], scene["reference"])
                cache[key] = metrics
            diagnostics.append(dict(scene=scene["scene"], repeat=job["experiment"]["repeat"],
                record_file=str(path), candidate=str(output), candidate_sha256=key[0],
                proposed=proposed, effective=effective, rejected_tool_metrics=cache[key],
                final_input_metrics=scene["input_metrics"]))
    write_json(published/"low_light_gate_review.json", dict(stage="post_hoc_diagnostic", 
        formal_abc_results_changed=False, restoration_api_calls=0, vlm_api_calls=0,
        source_code_sha256=digest(Path(__file__)), rows=diagnostics))
    unique_cases = [next(r for r in diagnostics if r["scene"] == name)
                    for name in sorted({r["scene"] for r in diagnostics})]
    if unique_cases:
        from PIL import Image
        fig, axes = plt.subplots(len(unique_cases), 3, figsize=(12, 3.4*len(unique_cases)),
                                 layout="constrained", squeeze=False)
        for row, case in zip(axes, unique_cases):
            sample = scenes[case["scene"]]
            panels = [("Returned input", sample["input"]), ("Clean reference", sample["reference"]),
                      ("Rejected tool; PSNR "+f"{case['rejected_tool_metrics']['psnr']:.2f}", case["candidate"])]
            for ax, (title, source) in zip(row, panels):
                ax.imshow(Image.open(source));ax.axis("off");ax.set_title(case["scene"]+": "+title, fontsize=10)
        fig.savefig(published/"low_light_gate_cases.png", dpi=150)
        plt.close(fig)

    def delta(dataset, first, second):
        record = info[dataset]
        a, b = [record["summary"]["groups"][g]["mean"] for g in (first, second)]
        lp = record["supplement"]["perceptual"]["groups"]
        return (f"PSNR {b['psnr']-a['psnr']:+.4f} dB、SSIM {b['ssim']-a['ssim']:+.4f}、"
                f"LPIPS {lp[second]['mean_lpips']-lp[first]['mean_lpips']:+.4f}")
    sots = info["sots"]; rain = info["rain100l"]
    sots_groups = sots["summary"]["groups"]
    rescue = sots["supplement"]["rescue"]
    rain_trials = json.loads((rain["directory"]/"results.json").read_text(encoding="utf-8"))
    equal = sum(next(r for r in t["rows"] if r["group"]=="B")["output_sha256"] ==
                next(r for r in t["rows"] if r["group"]=="C")["output_sha256"] for t in rain_trials)
    total_scenes = sum(d["summary"]["groups"]["A"]["metric_scenes"] for d in info.values())
    total_trials = sum(d["summary"]["completed_trials"] for d in info.values())
    total_outputs = sum(g["trials"] for d in info.values() for g in d["summary"]["groups"].values())
    conflict_scenes = "、".join(sorted({r["scene"] for r in diagnostics}))
    lines = ["# 多退化实验结果解读", "",
        f"本轮完成 {total_scenes} 个不同场景、{total_trials} 个 A/B/C 配对试次和 {total_outputs} 份分组输出；三类数据分别统计。", "",
        "## 项目价值对应的观察", "",
        f"- **SOTS 去雾**：C 相对 A 的变化为 {delta('sots','A','C')}。"
        f"B 接受 {sots_groups['B']['accepted']}/{sots_groups['B']['trials']}，"
        f"C 接受 {sots_groups['C']['accepted']}/{sots_groups['C']['trials']}；"
        f"C 在 B 未接受的 {rescue['B_not_accepted']} 次中补救 {rescue['rescued']} 次，"
        "这些补救同时满足 PSNR、SSIM 高于 B。",
        f"- **Rain100L 去雨**：B 相对 A 的变化为 {delta('rain100l','A','B')}。"
        f"本轮未配置去雨专用工具，B/C 最终输出相同 {equal}/{len(rain_trials)} 对。",
        f"- **LOL-v1 低光增强**：C 相对 B 的变化为 {delta('lol_v1','B','C')}；"
        f"C 相对 A 的变化为 {delta('lol_v1','A','C')}。", "",
        "![各任务质量指标](task_quality.png)", "", "## 低光任务的规则冲突", "",
        f"发现 {len(diagnostics)} 次工具候选被 VLM 判为 accept，随后被本地颜色规则改为 uncertain。"
        f"涉及 {conflict_scenes or '无'}，正式输出因此保留原图。",
        "VLM 对这些候选明确给出质量改善、内容保持和 normal_repair；"
        "本地颜色检测将暗区提亮后的新显色标为 suspect，触发冲突规则。", "",
        "以下是被拦截工具候选的离线诊断指标，不替换正式 A/B/C 结果，也不增加 API 请求。", "",
        "| 场景 | 正式返回原图 PSNR | 被拦截工具图 PSNR | 工具图 SSIM | 工具图 LPIPS |",
        "| --- | --- | --- | --- | --- |"]
    for name in sorted({r["scene"] for r in diagnostics}):
        r = next(r for r in diagnostics if r["scene"] == name)
        m = r["rejected_tool_metrics"]
        lines.append(f"| {name} | {r['final_input_metrics']['psnr']:.4f} | {m['psnr']:.4f} | {m['ssim']:.4f} | {m['lpips']:.4f} |")
    if unique_cases:
        lines += ["", "![低光规则冲突案例](low_light_gate_cases.png)"]
    lines += ["", "逐次原始判断、实际判断与记录路径见 [规则冲突记录](low_light_gate_review.json)。"
              "人工内容标签保持待复核，复核页面提供原图、干净参考与候选。", "",
              "## 报告与复核入口", ""]
    for dataset, entry in info.items():
        name = entry["directory"].name
        lines.append(f"- {TASKS[dataset]['label']}：[完整报告](../{name}/report.md)、"
                     f"[B 非原图配对子集](../{name}/b_non_original/report.md)、"
                     f"[人工复核页面](../../../runs/{name}/supplement/review/review.html)。")
    lines += ["", "## 核对", ""]
    test_path = batch/"test_validation.json"
    if test_path.exists():
        validation = json.loads(test_path.read_text(encoding="utf-8"))
        lines.append(f"{validation['passed']} 项测试通过。")
        shutil.copyfile(test_path, published/test_path.name)
    audit_path = batch/"audit.json"
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        unique_count = sum(r["unique_metric_outputs_recomputed"] for r in audit)
        lines.append(f"{unique_count} 组场景—最终输出组合已独立复算 PSNR/SSIM；"
                     "输入参考哈希、三组首次候选一致性、真实请求和每路线两次编辑及一次工具的额度均已核对。"
                     "详见 [核对记录](audit.json)。")
    image_count = sum(d["summary"]["actual_requests"]["image"] for d in info.values())
    vlm_count = sum(d["summary"]["actual_requests"]["vlm"] for d in info.values())
    tool_count = sum(d["summary"]["actual_tools"] for d in info.values())
    lines += ["", f"实际发送编辑 {image_count} 次、VLM {vlm_count} 次，工具启动 {tool_count} 次。"
              "人工复核分享包保存在各运行目录 supplement/content_review.zip。"]
    (published/"结论.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    report = published/"report.md"
    text = report.read_text(encoding="utf-8")
    marker = "<!-- task-interpretation -->"
    if marker in text:text = text.split(marker)[0].rstrip()+"\n"
    report.write_text(text+"\n"+marker+"\n\n[结果解读、任务对比图与低光规则冲突](结论.md)。\n", encoding="utf-8")
    print("INTERPRETATION="+str(published/"结论.md"))


if __name__ == "__main__":
    main()
