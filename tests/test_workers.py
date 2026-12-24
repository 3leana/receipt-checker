"""Reading several receipts at the same time must give the same answers, in the same order."""
import threading
import time
from types import SimpleNamespace

import app as app_module
from pipeline import process_receipts
from suite import load_cases, run_suite


def reply(fields):
    block = SimpleNamespace(type="tool_use", input=fields)
    return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=100, output_tokens=40))


class SlowKeyClient:
    """Answers from the answer key after a short pause, and records how many calls overlapped."""

    def __init__(self, data, pause=0.02):
        self.answers = {c["text"]: c for c in data["cases"]}
        self.pause = pause
        self.messages = self
        self._lock = threading.Lock()
        self.active = 0
        self.most_active = 0

    def create(self, **kwargs):
        with self._lock:
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        time.sleep(self.pause)
        with self._lock:
            self.active -= 1
        return reply(dict(self.answers[kwargs["messages"][0]["content"]]["expected"]))


def strip_timing(result):
    """Everything about a suite result except the clock readings."""
    return {
        "overall": result["summary"]["overall"],
        "cases": [{k: v for k, v in c.items() if k != "seconds"} for c in result["cases"]],
    }


def test_several_workers_really_do_overlap_and_one_worker_does_not():
    data = load_cases()
    items = [c["text"] for c in data["cases"][:12]]

    many = SlowKeyClient(data)
    process_receipts(many, items, None, workers=4)
    assert many.most_active > 1

    one = SlowKeyClient(data)
    process_receipts(one, items, None, workers=1)
    assert one.most_active == 1


def test_rows_stay_in_order_with_several_workers():
    data = load_cases()
    items = [c["text"] for c in data["cases"][:12]]
    run = process_receipts(SlowKeyClient(data), items, None, workers=6)
    assert [r["index"] for r in run["rows"]] == list(range(1, 13))
    assert [r["fields"]["vendor"] for r in run["rows"]] == [c["expected"]["vendor"] for c in data["cases"][:12]]


def test_a_whole_suite_scores_the_same_with_one_worker_or_many():
    data = load_cases()
    assert strip_timing(run_suite(SlowKeyClient(data, pause=0), data, workers=1)) == \
           strip_timing(run_suite(SlowKeyClient(data, pause=0), data, workers=6))


def test_one_failed_call_does_not_stop_the_others():
    data = load_cases()
    import anthropic

    class Flaky(SlowKeyClient):
        def create(self, **kwargs):
            if kwargs["messages"][0]["content"] == data["cases"][3]["text"]:
                raise anthropic.APIConnectionError(request=SimpleNamespace())
            return super().create(**kwargs)

    items = [c["text"] for c in data["cases"][:8]]
    run = process_receipts(Flaky(data, pause=0), items, None, workers=4)
    assert [r["ok"] for r in run["rows"]] == [True, True, True, False, True, True, True, True]
    assert run["summary"]["failed"] == 1


def test_the_worker_setting_is_read_safely():
    assert app_module._workers("4") == 4
    assert app_module._workers("0") == 1
    assert app_module._workers("99") == 8
    assert app_module._workers("lots") == 4