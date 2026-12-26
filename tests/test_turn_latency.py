"""The "Latency" log line must split a spoken turn into the steps that make Ultron
feel slow, so the slowest step can be found and fixed instead of guessed."""

from ultron.ultron_desktop import Turn


def test_report_splits_each_step():
    t = Turn(spoke=100.0, heard=101.5)
    t.t.update(first_text=102.3, first_sentence=103.0, speaking=103.8)
    t.mark("first_text")  # a later mark never moves an earlier one
    assert t.t["first_text"] == 102.3
    assert t.report() == (
        "Latency 3.80 s (pause+speech-to-text 1.50, brain first words 0.80, "
        "first sentence 0.70, voice 0.80)"
    )


def test_report_without_brain_steps():
    t = Turn(spoke=10.0, heard=10.6)
    t.t["speaking"] = 11.0  # instant replies skip the brain
    assert t.report() == "Latency 1.00 s (pause+speech-to-text 0.60, voice 0.40)"
