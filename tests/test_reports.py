import json
import re

import analyze
import report


def test_markdown_summary(bad_trip, config):
    text = analyze.build_report(bad_trip, config)
    assert "| PID" in text and "COOLANT_TEMP" in text
    assert "⚠ **LONG_FUEL_TRIM_1** mean +10.0 %" in text
    assert "⚠ **COOLANT_TEMP** max 101 °C" in text
    assert "OK **CONTROL_MODULE_VOLTAGE** min 14.10 V" in text
    assert "Distance (from speed): 5.4 km" in text


def test_html_report_is_self_contained(bad_trip, config):
    html = report.build_html(bad_trip, config)
    # Works offline: no external scripts, styles or images.
    assert not re.search(r"""(src|href)=["']?https?://""", html)
    assert "<style>" in html and "TelemetryCharts" in html
    assert "uPlot, MIT License" in html and "var uPlot=" in html
    data = json.loads(re.search(r'<script type="application/json" id="trip-data">(.*?)</script>', html, re.S).group(1))
    assert len(data["times"]) == 400
    assert {s["name"] for s in data["series"]} >= {"RPM", "COOLANT_TEMP"}
    assert data["refs"]["COOLANT_TEMP"][0]["value"] == 100.0


def test_html_report_shows_codes_and_flags(bad_trip, config):
    html = report.build_html(bad_trip, config)
    assert "P0171" in html and "System Too Lean" in html
    assert html.count('<span class="status" data-status="flag">') == 2
    assert "Bluetooth reconnects" in html
    assert "Not supported by the ECU: O2_B1S1" in html


def test_html_report_escapes_untrusted_text(bad_trip, config):
    state = json.loads(bad_trip.with_suffix(".json").read_text())
    state["dtcs_start"] = [["P0000", "<script>alert(1)</script>"]]
    bad_trip.with_suffix(".json").write_text(json.dumps(state))
    html = report.build_html(bad_trip, config)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
