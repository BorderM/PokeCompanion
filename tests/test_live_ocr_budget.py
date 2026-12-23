from __future__ import annotations

import queue
import sys
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "battle_monitor"))
import ocr_engine
import battle_monitor_app as app_module
from battle_monitor_app import BattleMonitorApp
from region_selector import Rect


def fake_engine(monkeypatch, response):
    calls = []
    def image_to_string(image, *, config, timeout):
        calls.append((image.size, config, timeout))
        return response
    monkeypatch.setattr(ocr_engine, "pytesseract", SimpleNamespace(image_to_string=image_to_string))
    engine = ocr_engine.OcrEngine.__new__(ocr_engine.OcrEngine)
    engine.tesseract_cmd = __file__
    return engine, calls


def test_live_blank_reads_count_toward_hard_limit(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "")
    attempts = list(engine.iter_text_attempts(Image.new("RGB", (180, 24)), live=True, max_calls=5))
    assert len(calls) == 5
    assert attempts == []


def test_live_wrong_reads_prioritize_distinct_crops_before_psm_retries(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "wrong")
    attempts = list(engine.iter_text_attempts(Image.new("RGB", (180, 24)), live=True, max_calls=5))
    assert len(attempts) == 5
    assert len({a.preset.split("/")[0] for a in attempts[:4]}) >= 3
    assert len({a.preset.split("/")[1] for a in attempts[:4]}) >= 2
    assert all(a.preset.endswith("/psm7") for a in attempts[:4])
    assert len({size for size, _, _ in calls[:4]}) >= 3


def test_offline_blank_reads_keep_existing_filtered_attempt_semantics(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "")
    assert engine.read_text(Image.new("RGB", (180, 24))) == []
    assert len(calls) > 5


def test_live_timeouts_consume_budget_without_reporting_text(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "")
    def timeout(image, *, config, timeout):
        calls.append((image.size, config, timeout))
        raise RuntimeError("OCR timed out")
    monkeypatch.setattr(ocr_engine.pytesseract, "image_to_string", timeout)
    assert list(engine.iter_text_attempts(Image.new("RGB", (180, 24)), live=True, max_calls=4)) == []
    assert len(calls) == 4


def test_live_worker_budget_shared_across_slots_and_blank_reads(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "")
    class Capture:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def grab(self, monitor):
            size = (monitor["width"], monitor["height"])
            return SimpleNamespace(size=size, rgb=Image.new("RGB", size).tobytes())
    monkeypatch.setattr(app_module.mss, "mss", Capture)
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    app.ocr = engine
    app.scan_result_queue = queue.Queue()
    app._match_precise_text = lambda *_: None
    app.slot_layout = lambda _: "single"
    app._scan_worker(Rect(0, 0, 400, 200), [(i, Rect(0, i * 30, 180, 24)) for i in range(3)], 90, {}, 1)
    _, results, error = app.scan_result_queue.get_nowait()
    assert error is None
    assert len(results) == 3
    assert len(calls) <= app_module.LIVE_OCR_CALL_LIMIT_PER_SCAN
    assert all(r["attempts"] == [] for r in results)


def test_live_auto_area_budget_reaches_both_panels_when_first_is_blank(monkeypatch):
    engine, calls = fake_engine(monkeypatch, "")
    class Capture:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def grab(self, monitor):
            size = (monitor["width"], monitor["height"])
            return SimpleNamespace(size=size, rgb=Image.new("RGB", size).tobytes())
    monkeypatch.setattr(app_module.mss, "mss", Capture)
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    seen_input_widths = []
    real_attempts = engine.iter_text_attempts
    def recorded_attempts(image, **kwargs):
        seen_input_widths.append(image.width)
        return real_attempts(image, **kwargs)
    engine.iter_text_attempts = recorded_attempts
    app.ocr = engine
    app.scan_result_queue = queue.Queue()
    app._match_auto_area_text = lambda *_: None
    app.detect_nameplate_regions_from_image = lambda _: [Rect(0, 0, 80, 20), Rect(80, 30, 100, 20)]
    app.auto_panel_scan_variants = lambda _img, panel: [
        (f"crop_{n}", Image.new("RGB", (panel.w, panel.h))) for n in range(6)
    ]
    app._scan_worker(Rect(0, 0, 200, 80), [Rect(0, 0, 200, 80)], 90, {}, 1, True)
    _, results, error = app.scan_result_queue.get_nowait()
    assert error is None
    assert [r["idx"] for r in results] == [1, 2]
    assert all(r["capture_error"] is None for r in results)
    assert len(calls) <= app_module.LIVE_OCR_CALL_LIMIT_PER_SCAN
    assert {80, 100}.issubset(seen_input_widths)


def test_watchdog_and_poll_do_not_overlap_stuck_worker(monkeypatch):
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    jobs = []
    statuses = []
    app.running = True
    app.scan_worker_active = True
    app.active_scan_tick = 12
    app.active_scan_started_at = 1.0
    app.scan_result_queue = queue.Queue()
    app.scan_status_var = SimpleNamespace(set=statuses.append)
    app.root = SimpleNamespace(after=lambda delay, callback: jobs.append((delay, callback)))
    app.scan_watchdog_job = None
    app.scan_once = lambda: jobs.append((0, "NEW WORKER"))
    monkeypatch.setattr(app_module.time, "monotonic", lambda: 10.0)
    app.scan_watchdog()
    app.poll_scan_result()
    assert app.scan_worker_active
    assert app.active_scan_tick == 12
    assert not any(callback == "NEW WORKER" for _, callback in jobs)
    app.scan_result_queue.put((12, [], None))
    app.finish_scan = lambda *args: jobs.append((0, args))
    app.poll_scan_result()
    assert (0, (12, [], None)) in jobs


def test_stop_start_does_not_clear_still_running_worker():
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    alive = SimpleNamespace(is_alive=lambda: True)
    app.scan_worker_thread = alive
    app.running = False
    app.game_region = Rect(0, 0, 180, 24)
    app.effective_name_regions = lambda: [Rect(0, 0, 180, 24)]
    app.ocr = SimpleNamespace(available=True)
    app.auto_window_region = SimpleNamespace(get=lambda: False)
    app.dock_on_start = SimpleNamespace(get=lambda: False)
    app.tracking_button_text = SimpleNamespace(set=lambda _: None)
    app.scan_status_var = SimpleNamespace(set=lambda _: None)
    app.status_var = SimpleNamespace(set=lambda _: None)
    app.root = SimpleNamespace(after=lambda *_: None)
    app.schedule_scan_watchdog = lambda: None
    app.schedule_follow_window = lambda: None
    app.scan_result_queue = queue.Queue()
    app.current_keys = {0: "x"}
    app.scan_worker_active = True
    app.active_scan_tick = 9
    app.start_tracking()
    assert app.scan_worker_active
    assert app.active_scan_tick == 0
    app.scan_once()
    assert app.scan_worker_active


def test_stale_result_after_restart_does_not_render_and_releases_worker():
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    scheduled = []
    app.running = True
    app.scan_worker_active = True
    app.active_scan_tick = 0  # Stop invalidated the previous generation.
    app.scan_worker_thread = SimpleNamespace(is_alive=lambda: False)
    app.scan_result_queue = queue.Queue()
    app.scan_result_queue.put((9, [{"best": "stale"}], None))
    app.root = SimpleNamespace(after=lambda delay, callback: scheduled.append(callback))
    app.scan_once = lambda: None
    app.finish_scan = lambda *_: (_ for _ in ()).throw(AssertionError("rendered stale result"))
    app.poll_scan_result()
    assert not app.scan_worker_active
    assert app.scan_once in scheduled


def test_completed_stale_worker_without_queued_result_recovers():
    app = BattleMonitorApp.__new__(BattleMonitorApp)
    scheduled = []
    app.running = True
    app.scan_worker_active = True
    app.active_scan_tick = 0
    app.active_scan_started_at = 0
    app.scan_worker_thread = SimpleNamespace(is_alive=lambda: False)
    app.scan_result_queue = queue.Queue()
    app.root = SimpleNamespace(after=lambda delay, callback: scheduled.append(callback))
    app.scan_once = lambda: None
    app.poll_scan_result()
    assert not app.scan_worker_active
    assert app.scan_once in scheduled
