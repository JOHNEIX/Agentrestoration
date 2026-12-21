import threading

import numpy as np
from PIL import Image
import pytest

from agentrestoration.core import Settings
from .tasks import available_pairs, make_task_manifest
from .runner import run_trial
from .test_experiment2 import API, Detector, Tool, scene


def pair(base, inp, ref, name, value):
    for folder, offset in ((inp, 0), (ref, 40)):
        path = base/folder/name
        path.parent.mkdir(parents=True, exist_ok=True)
        array = np.full((32, 32, 3), value+offset, dtype=np.uint8)
        array[8:20, 8:20] += 10
        Image.fromarray(array).save(path)


def test_sots_variants_remain_one_scene_and_manifest_is_reproducible(tmp_path):
    pair(tmp_path, "IN", "GT", "0001_0.8_0.2.png", 20)
    pair(tmp_path, "IN", "GT", "0001_0.9_0.1.png", 30)
    pair(tmp_path, "IN", "GT", "0002_0.8_0.2.png", 50)
    assert len(available_pairs(tmp_path, "sots")) == 2
    a = make_task_manifest(tmp_path, 2, 20261112, tmp_path/"out", "sots")
    b = make_task_manifest(tmp_path, 2, 20261112, tmp_path/"out", "sots")
    assert a == b
    assert len({r["scene"] for r in a}) == 2
    assert all("雾" in r["requirement"] and not r["disable_tools"] for r in a)


def test_lol_requires_paired_test_images_and_never_duplicates_to_meet_count(tmp_path):
    pair(tmp_path, "test/low", "test/high", "111.png", 20)
    row = make_task_manifest(tmp_path, 1, 1, tmp_path/"out", "lol_v1")[0]
    assert row["pairing"]["input_mean"] < row["pairing"]["reference_mean"]
    with pytest.raises(ValueError, match="available 1"):
        make_task_manifest(tmp_path, 2, 1, tmp_path/"out", "lol_v1")
    (tmp_path/"test/high/111.png").unlink()
    with pytest.raises(ValueError, match="Missing paired"):
        available_pairs(tmp_path, "lol_v1")


def test_task_request_reaches_analysis_and_validation_and_rain_c_cannot_use_tool(tmp_path):
    class TaskAPI(API):
        def analyze(self, original, requirement, job):
            assert requirement == "remove rain"
            return super().analyze(original, requirement, job)

        def compare(self, original, candidate, checks, job):
            assert job.data["requirement"] == "remove rain"
            return super().compare(original, candidate, checks, job)

    class WrongTool(Tool):
        def available(self, analysis):
            raise AssertionError("Rain task must not consult unrelated tools")

    sample = dict(scene(tmp_path), requirement="remove rain", disable_tools=True)
    result = run_trial(sample, 1, Settings(), tmp_path/"trial", Detector(), threading.Lock(),
                       api=TaskAPI(), tool=WrongTool())
    assert result["status"] == "completed"
    a, b, c = result["rows"]
    assert b["output_sha256"] == c["output_sha256"]
    assert c["tool_runs"] == 0
    assert max(r["equivalent_image_requests"] for r in result["rows"]) <= 2
