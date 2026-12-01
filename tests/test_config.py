# @status: green, exercises auditreel/config.py
# @issues: none
# @todo: none

"""config.py, settings loader."""

from auditreel import config


def test_load_settings_has_expected_sections():
    s = config.load_settings()
    for key in ("paths", "brand", "video", "scenes", "tts", "captions"):
        assert key in s
    assert s["video"]["width"] == 1920
    assert s["scenes"]["intro"] == 10
    assert s["capture_browser"]["consumer_maps"]["provider"] == "patchright"
    assert s["capture_browser"]["consumer_maps"]["channel"] == "chrome"
    assert s["capture_browser"]["consumer_maps"]["signed_out_required"] is True
    assert s["capture_browser"]["places_ui"]["channel"] == "bundled"
    assert config.BRAND_DIR.exists()
