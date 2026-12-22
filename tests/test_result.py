from pathlib import Path

import pytest
from ntc_templates.parse import ParsingException

from scarf.result import Result


def make_result(stdout: str | bytes = "Version: 1.0") -> Result:
    return Result(
        target="switch.example.com",
        identity=None,
        command="show version",
        exit_status=0,
        stdout=stdout,
        stderr="",
    )


def test_parse_tries_custom_directories_in_order(monkeypatch, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    calls = []

    def fake_parse_output(**kwargs):
        calls.append(kwargs)
        if kwargs["template_dir"] == str(first):
            raise ParsingException("no matching template index entry")
        return [{"matched_by": "second"}]

    monkeypatch.setattr("scarf.result.parse_output", fake_parse_output)

    parsed = make_result(b"Version: 1.0").parse(
        platform="arista_eos", template_dir=(first, second)
    )

    assert [call["template_dir"] for call in calls] == [str(first), str(second)]
    assert calls[0]["data"] == "Version: 1.0"
    assert parsed.results == [{"matched_by": "second"}]


def test_parse_falls_back_to_bundled_templates_after_custom_misses(
    monkeypatch, tmp_path
):
    custom_dirs = (tmp_path / "first", tmp_path / "second")
    calls = []

    def fake_parse_output(**kwargs):
        calls.append(kwargs)
        if "template_dir" in kwargs:
            raise ParsingException("no matching template index entry")
        return [{"matched_by": "bundled"}]

    monkeypatch.setattr("scarf.result.parse_output", fake_parse_output)

    parsed = make_result().parse(platform="arista_eos", template_dir=custom_dirs)

    assert [call.get("template_dir") for call in calls] == [
        str(custom_dirs[0]),
        str(custom_dirs[1]),
        None,
    ]
    assert parsed.results == [{"matched_by": "bundled"}]


def test_parse_propagates_non_missing_template_errors(monkeypatch, tmp_path):
    error = RuntimeError("invalid custom template")

    def fake_parse_output(**kwargs):
        raise error

    monkeypatch.setattr("scarf.result.parse_output", fake_parse_output)

    with pytest.raises(RuntimeError, match="invalid custom template") as raised:
        make_result().parse(platform="arista_eos", template_dir=Path(tmp_path))

    assert raised.value is error


def test_parse_uses_specific_template_file(monkeypatch, tmp_path):
    template = tmp_path / "version.textfsm"
    template.write_text(
        "Value VERSION (\\S+)\n\nStart\n  ^Version: ${VERSION} -> Record\n",
        encoding="utf-8",
    )

    def fail_if_index_lookup_is_used(**kwargs):
        raise AssertionError("specific template should bypass index lookup")

    monkeypatch.setattr("scarf.result.parse_output", fail_if_index_lookup_is_used)

    parsed = make_result().parse(template=template)

    assert parsed.platform is None
    assert parsed.results == [{"version": "1.0"}]

    parsed_with_platform = make_result().parse(platform="custom_os", template=template)
    assert parsed_with_platform.platform == "custom_os"


def test_parse_requires_platform_for_index_lookup():
    with pytest.raises(ValueError, match="platform is required"):
        make_result().parse()


def test_parse_rejects_template_with_template_dir(tmp_path):
    with pytest.raises(ValueError, match="cannot be used together"):
        make_result().parse(
            platform="arista_eos",
            template=tmp_path / "version.textfsm",
            template_dir=tmp_path,
        )
