"""Server-side ✨ queue: several selected gallery images in one request.

reForge modules are replaced by small fakes, and the per-image upscale by a
recorder that edits the gallery the way reForge does (replace or insert).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install_fake_reforge():
    modules = types.ModuleType("modules")
    modules.__path__ = []

    script_callbacks = types.ModuleType("modules.script_callbacks")
    script_callbacks.on_app_started = lambda fn: None

    infotext_utils = types.ModuleType("modules.infotext_utils")
    infotext_utils.image_from_url_text = lambda item: item
    infotext_utils.parse_generation_parameters = lambda text, _: {}

    ui = types.ModuleType("modules.ui")
    ui.plaintext_to_html = lambda text, classname=None: text

    shared = types.ModuleType("modules.shared")
    shared.state = types.SimpleNamespace(job_count=-1, interrupted=False, skipped=False)
    shared.opts = types.SimpleNamespace(hires_button_gallery_inset=False)

    txt2img = types.ModuleType("modules.txt2img")
    txt2img.txt2img_upscale_function = lambda *a: ("stock",) + a

    for name, mod in {
        "modules": modules,
        "modules.script_callbacks": script_callbacks,
        "modules.infotext_utils": infotext_utils,
        "modules.ui": ui,
        "modules.shared": shared,
        "modules.txt2img": txt2img,
    }.items():
        sys.modules[name] = mod
    modules.script_callbacks = script_callbacks
    modules.infotext_utils = infotext_utils
    modules.ui = ui
    modules.shared = shared
    modules.txt2img = txt2img
    return shared


SHARED = _install_fake_reforge()
_spec = importlib.util.spec_from_file_location("adh_script", ROOT / "scripts" / "adetailer_hires_sync.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


def _geninfo(n, first=0):
    return json.dumps({
        "index_of_first_image": first,
        "all_prompts": ["prompt-%d" % i for i in range(n)],
        "all_negative_prompts": ["neg-%d" % i for i in range(n)],
        "all_seeds": [100 + i for i in range(n)],
        "all_subseeds": [i for i in range(n)],
        "infotexts": ["info-%d" % i for i in range(first + n)],
    })


class Recorder:
    """Stands in for _run_upscale_with_resolved: records the call, edits the gallery."""

    def __init__(self, interrupt_after=None, skip_flag_after=None):
        self.calls = []
        self.interrupt_after = interrupt_after
        self.skip_flag_after = skip_flag_after

    def __call__(self, id_task, request, gallery, position, generation_info, args, resolved):
        self.calls.append({
            "position": position,
            "item": gallery[position],
            "prompt": resolved.prompt if resolved else None,
            "seed": resolved.seed if resolved else None,
            "args0": args[0],
            "skipped_at_start": SHARED.state.skipped,
        })
        result = "hr(" + str(gallery[position]) + ")"
        if SHARED.opts.hires_button_gallery_inset:
            new_gallery = gallery[: position + 1] + [result] + gallery[position + 1:]
        else:
            new_gallery = gallery[:position] + [result] + gallery[position + 1:]
        if self.interrupt_after is not None and len(self.calls) == self.interrupt_after:
            SHARED.state.interrupted = True
        if self.skip_flag_after is not None and len(self.calls) == self.skip_flag_after:
            SHARED.state.skipped = True
        return new_gallery, generation_info, "info-html", "comments-html"


class QueueTests(unittest.TestCase):
    def setUp(self):
        SHARED.state.job_count = -1
        SHARED.state.interrupted = False
        SHARED.state.skipped = False
        SHARED.opts.hires_button_gallery_inset = False
        self.orig_run = script._run_upscale_with_resolved

    def tearDown(self):
        script._run_upscale_with_resolved = self.orig_run

    def run_queue(self, gallery, index_value, geninfo, recorder):
        script._run_upscale_with_resolved = recorder
        return script._patched_txt2img_upscale_function(
            "task", None, gallery, index_value, geninfo, "template", "neg", "styles"
        )

    def test_replace_mode_runs_each_selected_in_order(self):
        rec = Recorder()
        out = self.run_queue(["a", "b", "c", "d"], "3,1", _geninfo(4), rec)
        self.assertEqual([c["item"] for c in rec.calls], ["b", "d"])
        self.assertEqual([c["position"] for c in rec.calls], [1, 3])
        self.assertEqual([c["prompt"] for c in rec.calls], ["prompt-1", "prompt-3"])
        self.assertEqual([c["seed"] for c in rec.calls], [101, 103])
        self.assertEqual([c["args0"] for c in rec.calls], ["prompt-1", "prompt-3"])
        self.assertEqual(out[0], ["a", "hr(b)", "c", "hr(d)"])
        self.assertEqual(SHARED.state.job_count, 2)

    def test_inset_mode_shifts_later_positions(self):
        SHARED.opts.hires_button_gallery_inset = True
        rec = Recorder()
        out = self.run_queue(["a", "b", "c"], "0,1,2", _geninfo(3), rec)
        self.assertEqual([c["item"] for c in rec.calls], ["a", "b", "c"])
        self.assertEqual([c["position"] for c in rec.calls], [0, 2, 4])
        self.assertEqual(out[0], ["a", "hr(a)", "b", "hr(b)", "c", "hr(c)"])

    def test_grid_slot_is_never_upscaled(self):
        rec = Recorder()
        out = self.run_queue(["grid", "a", "b"], "0,1,2", _geninfo(2, first=1), rec)
        self.assertEqual([c["item"] for c in rec.calls], ["a", "b"])
        self.assertEqual([c["prompt"] for c in rec.calls], ["prompt-0", "prompt-1"])
        self.assertEqual(out[0], ["grid", "hr(a)", "hr(b)"])

    def test_out_of_range_indices_dropped(self):
        rec = Recorder()
        self.run_queue(["a", "b"], "1,7,9", _geninfo(2), rec)
        self.assertEqual([c["item"] for c in rec.calls], ["b"])

    def test_nothing_valid_raises(self):
        with self.assertRaises(AssertionError):
            self.run_queue(["grid", "a"], "0,5", _geninfo(1, first=1), Recorder())

    def test_interrupt_stops_queue_and_keeps_done_results(self):
        rec = Recorder(interrupt_after=1)
        out = self.run_queue(["a", "b", "c"], "0,1,2", _geninfo(3), rec)
        self.assertEqual(len(rec.calls), 1)
        self.assertEqual(out[0], ["hr(a)", "b", "c"])

    def test_skip_affects_only_the_current_image(self):
        rec = Recorder(skip_flag_after=1)
        self.run_queue(["a", "b", "c"], "0,1,2", _geninfo(3), rec)
        self.assertEqual(len(rec.calls), 3)
        self.assertEqual([c["skipped_at_start"] for c in rec.calls], [False, False, False])

    def test_missing_prompt_info_falls_back_per_image(self):
        rec = Recorder()
        info = json.dumps({"index_of_first_image": 0, "all_prompts": ["prompt-0"], "infotexts": ["i0", "i1"]})
        self.run_queue(["a", "b"], "0,1", info, rec)
        self.assertEqual([c["prompt"] for c in rec.calls], ["prompt-0", None])
        self.assertEqual([c["args0"] for c in rec.calls], ["prompt-0", "template"])

    def test_single_index_keeps_single_path(self):
        rec = Recorder()
        out = self.run_queue(["a", "b"], "1", _geninfo(2), rec)
        self.assertEqual([c["position"] for c in rec.calls], [1])
        self.assertEqual(out[0], ["a", "hr(b)"])
        self.assertEqual(SHARED.state.job_count, -1)

    def test_single_index_without_info_uses_stock(self):
        rec = Recorder()
        out = self.run_queue(["a", "b"], 1, "", rec)
        self.assertEqual(rec.calls, [])
        self.assertEqual(out[0], "stock")


if __name__ == "__main__":
    unittest.main()
