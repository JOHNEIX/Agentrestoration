"""Run the three additional paired datasets with the existing A/B/C protocol."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/"src")]
from agentrestoration.core import write_json
from experiments.experiment2.runner import prepare_run
from experiments.experiment2.tasks import TASKS


def publish(directory):
    destination = ROOT/"experiments/experiment2/results"/directory.name
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("protocol.json", "manifest.json", "report.md", "summary.json", "results.csv"):
        shutil.copyfile(directory/name, destination/name)
    shutil.copytree(directory/"figures", destination/"figures", dirs_exist_ok=True)
    return destination


def batch_report(batch):
    spec = json.loads((batch/"batch.json").read_text(encoding="utf-8"))
    lines = ["# 实验二：多退化任务扩展", "",
             "A：单次编辑；B：验证与编辑重试；C：B 加适用工具回退。各试次共享退化分析和首次候选。", "",
             "SOTS、Rain100L 各选择 20 个不同场景，LOL-v1 使用全部 15 个测试场景；每场景重复 3 次，种子 20261112。", "",
             "C 在 SOTS 使用 DehazeFormer，在 LOL-v1 使用 Retinexformer；Rain100L 的 B/C 均关闭专用工具。", "",
             "指标先在同场景重复内平均，再按场景等权统计；不同数据集分别报告。返回原图按实际输出计入指标。", "",
             "| 数据集 | 组别 | 场景 | 完成试次 | PSNR ↑ | SSIM ↑ | LPIPS ↓ | 接受 | 返回原图 | 工具启动 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    values = {}
    for item in spec["runs"]:
        directory = Path(item["directory"])
        if not (directory/"summary.json").exists():
            continue
        summary = json.loads((directory/"summary.json").read_text(encoding="utf-8"))
        supplement_path = directory/"supplement/summary.json"
        supplement = json.loads(supplement_path.read_text(encoding="utf-8")) if supplement_path.exists() else {}
        values[item["dataset"]] = dict(summary=summary, supplement=supplement)
        for group in "ABC":
            row = summary["groups"][group]
            def fmt(v):return f"{v:.4f}" if v is not None else "待计算"
            lpips = supplement.get("perceptual", {}).get("groups", {}).get(group, {}).get("mean_lpips")
            accepted = f"{row['accepted']}/{row['trials']}" if group != "A" else "直接输出"
            lines.append(f"| {TASKS[item['dataset']]['label']} | {group} | {row['metric_scenes']} | {row['trials']} | "
                         f"{fmt(row['mean']['psnr'])} | {fmt(row['mean']['ssim'])} | {fmt(lpips)} | "
                         f"{accepted} | {row['original_returns']} | {row['tools']} |")
    lines += ["", "## 各数据集报告", ""]
    for item in spec["runs"]:
        directory = Path(item["directory"])
        lines.append(f"- [{TASKS[item['dataset']]['label']}](../{directory.name}/report.md)")
    lines += ["", "## 配对与来源", "",
              "- SOTS：本地 IN 与 GT 同名配对，同一原始场景只选择一个退化版本。",
              "- Rain100L：本地 input 与 target 同名配对。",
              "- LOL-v1：test/low 与 test/high 同名配对，使用原始测试划分。",
              "- 所有样本保存输入与参考图 SHA-256、尺寸、亮度和梯度相关性；配对预览保存在各运行目录。",
              "- LOL-v1 下载来源与文件哈希保存在 dataset_source.json。",
              "- 人工复核入口在各运行目录 supplement/review/review.html，标注状态为待复核。", "",
              "已有 CBSD68 去噪实验保留在 [去噪实验报告](../experiment2_20261122_222733_5d9a17/report.md)。"]
    output = ROOT/"experiments/experiment2/results"/batch.name
    output.mkdir(parents=True, exist_ok=True)
    write_json(batch/"summary.json", values)
    write_json(output/"summary.json", values)
    for destination in (batch, output):
        (destination/"report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
        shutil.copyfile(batch/"batch.json", destination/"batch.json") if destination != batch else None
    return output/"report.md"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--report-only", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    if args.report_only:
        print(batch_report(args.report_only.resolve()), flush=True)
        return
    if args.resume:
        batch = args.resume.resolve()
        runs = json.loads((batch/"batch.json").read_text(encoding="utf-8"))["runs"]
    else:
        batch = ROOT/"experiments/runs"/("multidataset_"+datetime.now().strftime("%Y%m%d_%H%M%S_")+uuid.uuid4().hex[:6])
        batch.mkdir(parents=True)
        runs = []
        for dataset, count in (("sots", 20), ("rain100l", 20), ("lol_v1", 15)):
            directory, protocol, scenes = prepare_run(SimpleNamespace(
                config="configs/default.json", data_root=None, dataset=dataset,
                scenes=count, repeats=3, seed=20261112, workers=args.workers))
            if dataset == "lol_v1":
                shutil.copyfile(TASKS[dataset]["root"]/"source.json", directory/"dataset_source.json")
            runs.append(dict(dataset=dataset, directory=str(directory.resolve())))
        write_json(batch/"batch.json", dict(seed=20261112, repeats=3, runs=runs,
                   note="CBSD68 is retained as the prior denoising experiment; this batch adds three datasets."))
    print("BATCH_DIRECTORY="+str(batch), flush=True)
    for item in runs:print(item["dataset"]+"="+item["directory"], flush=True)
    if args.prepare_only:return
    for item in runs:
        directory = Path(item["directory"])
        subprocess.run([sys.executable, str(ROOT/"experiments/run_experiment2.py"), "--resume", str(directory)], cwd=ROOT, check=True)
        subprocess.run([sys.executable, str(ROOT/"experiments/supplement_experiment2.py"), str(directory)], cwd=ROOT, check=True)
        publish(directory)
        print("BATCH_REPORT="+str(batch_report(batch)), flush=True)
    print("FINISHED_BATCH="+str(batch_report(batch)), flush=True)


if __name__ == "__main__":
    main()
