"""config: strict; unknown names, wrong types, bad caps and out-of-order thresholds are rejected."""

import pytest

from mailerlm import config
from mailerlm.errors import MailerlmError


def write(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    return path


def test_an_absent_file_means_defaults(tmp_path):
    settings = config.load(tmp_path / "none.toml")
    assert settings.get("classifier", "confirm_min_probability") == 0.95


@pytest.mark.parametrize(
    "text, message",
    [
        ("[nope]\nx = 1", "unknown config section"),
        ("caps = 1", r"\[caps\] in config.toml must be a table"),
        ("[caps]\nmax_sends_per_day = true", "must be int"),
        ("[classifier]\nconfirm_min_probability = true", "must be float"),
        ("[caps]\nnope = 1", "unknown config key caps.nope"),
        ('[caps]\nmax_sends_per_day = "many"', "must be int"),
        ("[caps]\nmax_sends_per_day = 0", "must be positive"),
        (
            "[classifier]\nunsubscribe_min_probability = 0.9\nconfirm_min_probability = 0.8",
            "must not be below",
        ),
        ("not toml [", "not valid TOML"),
    ],
)
def test_bad_config_is_rejected_by_name(tmp_path, text, message):
    with pytest.raises(MailerlmError, match=message):
        config.load(write(tmp_path, text))


def test_a_valid_file_overrides_defaults(tmp_path):
    settings = config.load(write(tmp_path, "[caps]\nmax_sends_per_day = 5"))
    assert settings.get("caps", "max_sends_per_day") == 5


def test_section_merging_preserves_defaults_and_converts_integer_probabilities(tmp_path):
    settings = config.load(
        write(
            tmp_path,
            "[classifier]\nconfirm_min_probability = 1\n"
            '[template_editor]\nmodel = "gemini/gemini-3.6-flash"\n',
        )
    )
    assert settings.get("classifier", "confirm_min_probability") == 1.0
    assert type(settings.get("classifier", "confirm_min_probability")) is float
    assert settings.get("classifier", "unsubscribe_min_probability") == 0.80
    assert settings.get("caps", "max_sends_per_day") == 100
    assert settings.get("template_editor", "max_request_characters") == 2000
    assert settings.get("template_editor", "model") == "gemini/gemini-3.6-flash"

    defaults = config.load(tmp_path / "absent.toml")
    assert defaults.section("template_editor") is None
    assert defaults.get("classifier", "confirm_min_probability") == 0.95


@pytest.mark.parametrize("value", ["nan", "+nan", "-nan"])
def test_a_nan_editor_cap_is_rejected_by_name(tmp_path, value):
    text = f'[template_editor]\nmodel = "gemini/gemini-3.6-flash"\nmax_usd_per_day = {value}\n'
    with pytest.raises(MailerlmError, match=r"template_editor\.max_usd_per_day must be positive"):
        config.load(write(tmp_path, text))
