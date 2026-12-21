"""Task-specific paired test sets and restoration requests for experiment 2."""
from pathlib import Path
import random

import numpy as np

from agentrestoration.core import ROOT, digest
from .protocol import evaluate, pixels


DATA_ROOT = Path(r"F:\cvlab\datasets\test-data")
TASKS = {
    "sots": dict(label="SOTS 去雾", root=DATA_ROOT/"SOTS", task="dehazing", tool="DehazeFormer",
                 requirement="去除图像中的雾，恢复清晰度与自然对比度，保留主要物体、背景、构图和物体位置。"),
    "rain100l": dict(label="Rain100L 去雨", root=DATA_ROOT/"Rain100L", task="auto", tool=None,
                    requirement="去除图像中的雨丝，恢复清晰度，保留主要物体、背景、自然颜色、构图和物体位置。"),
    "lol_v1": dict(label="LOL-v1 低光增强", root=ROOT/".cache/datasets/LOL-v1", task="low_light", tool="Retinexformer",
                  requirement="增强低光图像，使暗处内容清晰可见，保持自然曝光和颜色，保留主要物体、背景、构图和物体位置。"),
}


def available_pairs(base, dataset):
    base = Path(base)
    if dataset == "sots":
        source_dir, target_dir = base/"IN", base/"GT"
    elif dataset == "rain100l":
        source_dir, target_dir = base/"input", base/"target"
    elif dataset == "lol_v1":
        base = base/"test" if (base/"test/low").is_dir() else base
        source_dir, target_dir = base/"low", base/"high"
    else:
        raise ValueError("Unknown dataset: "+dataset)
    groups = {}
    for source in sorted(source_dir.glob("*")):
        if source.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            continue
        reference = target_dir/source.name
        if not reference.is_file():
            raise ValueError("Missing paired reference: "+str(reference))
        scene = source.stem.split("_")[0] if dataset == "sots" else source.stem
        groups.setdefault(scene, []).append((source, reference))
    if not groups:
        raise ValueError("No paired images found: "+str(base))
    return groups


def make_task_manifest(data_root, count, seed, output, dataset):
    groups = available_pairs(data_root, dataset)
    names = sorted(groups)
    rng = random.Random(seed)
    rng.shuffle(names)
    if len(names) < count:
        raise ValueError(f"{dataset}: requested {count} scenes, available {len(names)}")
    spec, rows = TASKS[dataset], []
    seen_references = set()
    for name in names[:count]:
        source, reference = rng.choice(groups[name])
        a, b = pixels(source), pixels(reference)
        if a.size != b.size:
            raise ValueError("Pair dimensions differ: "+str(source))
        a_array, b_array = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        if np.array_equal(a_array, b_array):
            raise ValueError("Input equals reference: "+str(source))
        reference_hash = digest(reference)
        if reference_hash in seen_references:
            raise ValueError("Repeated reference scene: "+str(reference))
        seen_references.add(reference_hash)
        # Record alignment evidence; task-specific brightness/color changes are allowed.
        a_grad = np.concatenate([np.diff(a_array.mean(2), axis=i).ravel() for i in (0, 1)])
        b_grad = np.concatenate([np.diff(b_array.mean(2), axis=i).ravel() for i in (0, 1)])
        corr = float(np.corrcoef(a_grad, b_grad)[0, 1]) if min(a_grad.std(), b_grad.std()) else None
        scene = dataset+"_"+name
        rows.append(dict(scene=scene, dataset=dataset, dataset_label=spec["label"],
                         input=str(source.resolve()), reference=str(reference.resolve()),
                         input_sha256=digest(source), reference_sha256=reference_hash,
                         dimensions=list(a.size), requirement=spec["requirement"],
                         disable_tools=spec["tool"] is None,
                         pairing=dict(method="dataset_filename_and_dimensions", original_scene=name,
                                      gradient_correlation=corr, input_mean=float(a_array.mean()),
                                      reference_mean=float(b_array.mean())),
                         input_metrics=evaluate(source, reference, Path(output)/"input_metrics"/(scene+".png"))))
    return rows
