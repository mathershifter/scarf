from click.testing import CliRunner

import scarf.cli as cli_module


def test_run_accepts_repeated_template_dirs_in_order(monkeypatch, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    captured = {}

    async def fake_run_command(settings, command, **kwargs):
        captured["command"] = command
        captured["template_dir"] = kwargs["template_dir"]

    monkeypatch.setattr(cli_module, "run_command", fake_run_command)
    result = CliRunner().invoke(
        cli_module.cli,
        [
            "--target",
            "switch.example.com",
            "--log-dir",
            str(tmp_path / "logs"),
            "run",
            "--parse",
            "--platform",
            "arista_eos",
            "--template-dir",
            str(first),
            "--template-dir",
            str(second),
            "show",
            "version",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured["command"] == ("show", "version")
    assert captured["template_dir"] == (first, second)
