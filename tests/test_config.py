import pytest
from click.testing import CliRunner

import scarf.scanner as scanner_module
from scarf import application
from scarf.cli import cli
from scarf.config import (
    ConfigError,
    JumpConfigurationNotSupported,
    ScarfConfig,
    load_config,
)
from scarf.device import PasswordListHandler, PublicKeyHandler
from scarf.scanner import ProbeResult
from scarf.settings import configure_settings


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_project_config_merges_over_home_defaults_and_is_found_upward(tmp_path):
    home = tmp_path / "home"
    project = home / "project"
    nested = project / "subdir"
    user_file = write(
        home / ".scarf" / "config.toml",
        '[defaults]\nusername = "home-user"\nport = 2200\n'
        '[jumps.lab]\nhost = "bastion.example.net"\nusername = "jump-user"\n',
    )
    project_file = write(
        project / ".scarf",
        "[defaults]\nport = 2222\n"
        '[networks."192.0.2.0/24"]\nusername = "lab-user"\njump = "lab"\n'
        '[hosts."switch-a.example.net"]\nport = 2201\n'
        "[jumps.lab]\nport = 2203\n",
    )

    config = load_config(cwd=nested, home=home)

    assert config.connection_for("192.0.2.10").username == "lab-user"
    assert config.connection_for("192.0.2.10").port == 2222
    assert config.connection_for("switch-a.example.net").port == 2201
    assert config.connection_for("other.example.net").username == "home-user"
    assert config.jump_for("lab").host == "bastion.example.net"
    assert config.jump_for("lab").port == 2203
    assert user_file.exists() and project_file.exists()


def test_connection_profiles_apply_more_specific_network_and_host_matches(tmp_path):
    config_file = write(
        tmp_path / ".scarf",
        '[networks."192.0.2.0/24"]\nport = 2201\n'
        '[networks."192.0.2.0/28"]\nport = 2202\n'
        '[hosts."*.lab.example"]\nusername = "wildcard"\n'
        '[hosts."switch-a.lab.example"]\nusername = "exact"\n',
    )

    config = load_config(cwd=tmp_path, home=tmp_path / "home")

    assert config.connection_for("192.0.2.10").port == 2202
    assert config.connection_for("192.0.2.30").port == 2201
    assert config.connection_for("SWITCH-A.LAB.EXAMPLE").username == "exact"
    assert config_file.is_file()


def test_project_config_search_stops_at_home(tmp_path):
    home = tmp_path / "home"
    outside = tmp_path / "outside"
    write(home / ".scarf", '[defaults]\nusername = "home-project"\n')
    write(outside / ".scarf", '[defaults]\nusername = "outside"\n')

    config = load_config(cwd=home / "nested", home=home)
    assert config.defaults.username is None


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not = valid = TOML", "Could not read Scarf config"),
        ("unknown = true", "Unknown top-level config key"),
        ('[networks."bad-cidr"]\nport = 22\n', "must use CIDR notation"),
        ("[defaults]\nport = 0\n", "defaults.port"),
        ("[defaults]\nport = true\n", "defaults.port"),
        ('[defaults]\nusername = ""\n', "defaults.username"),
        ("version = 2\n", "unsupported Scarf config version"),
        (
            '[defaults]\nidentity_file = "key"\npassword_env = "SCARF_PASS"\n',
            "identity_file cannot be combined with password",
        ),
        ('[defaults]\njump = "missing"\n', "unknown jump profile"),
        ("[jumps.lab]\nport = 22\n", "host is required"),
    ],
)
def test_invalid_config_fails_with_context(tmp_path, content, message):
    write(tmp_path / ".scarf", content)
    with pytest.raises(ConfigError, match=message):
        load_config(cwd=tmp_path, home=tmp_path / "home")


def test_missing_config_is_empty(tmp_path):
    assert load_config(cwd=tmp_path, home=tmp_path / "home") == ScarfConfig.empty()


def test_settings_resolve_profile_options_and_secret_from_environment(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[defaults]\nusername = "default-user"\n'
        '[networks."192.0.2.0/24"]\n'
        'username = "lab-user"\nport = 2202\ntimeout = 3.5\n'
        'password_env = "SCARF_LAB_PASSWORD"\n'
        'known_hosts = "./lab_known_hosts"\nallow_ip_reuse = true\n',
    )
    monkeypatch.setenv("SCARF_LAB_PASSWORD", "lab-secret")
    monkeypatch.delenv("SCARF_SSH_USERNAME", raising=False)
    monkeypatch.delenv("SCARF_SSH_PASSWORD", raising=False)
    monkeypatch.delenv("SCARF_VERIFY_HOST_KEY", raising=False)
    monkeypatch.delenv("SCARF_ALLOW_IP_REUSE", raising=False)

    settings = configure_settings(targets=["192.0.2.10"], cwd=project, home=home)
    options = settings.connection_options("192.0.2.10")

    assert options.auth == ("lab-user", "lab-secret")
    assert options.port == 2202
    assert options.timeout == 3.5
    assert options.known_hosts == project / "lab_known_hosts"
    assert options.allow_ip_reuse is True


def test_password_list_resolves_plain_environment_and_fallback_sources(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\n'
        'username = "lab-user"\n'
        'password = ["first-secret", { value = "fallback", env = "SCARF_ALT_PASS" }, '
        '{ env = "SCARF_REQUIRED_PASS" }]\n',
    )
    monkeypatch.setenv("SCARF_ALT_PASS", "override")
    monkeypatch.setenv("SCARF_REQUIRED_PASS", "environment-secret")
    for name in (
        "SCARF_SSH_USERNAME",
        "SCARF_SSH_PASSWORD",
        "SCARF_VERIFY_HOST_KEY",
        "SCARF_ALLOW_IP_REUSE",
    ):
        monkeypatch.delenv(name, raising=False)

    auth = (
        configure_settings(targets=["switch-a.example.net"], cwd=project, home=home)
        .connection_options("switch-a.example.net")
        .auth
    )

    assert isinstance(auth, PasswordListHandler)
    assert auth.passwords == ("first-secret", "override", "environment-secret")
    assert "first-secret" not in repr(auth)


@pytest.mark.parametrize(
    ("password_config", "message"),
    [
        ("password = []", "at least one password source"),
        ('password = ["", "valid"]', "password sources must not be empty"),
        (
            'password = ["first", "second"]\npassword_env = "SCARF_PASS"',
            "cannot be combined with a password list",
        ),
    ],
)
def test_invalid_password_lists_fail_config_validation(
    tmp_path, password_config, message
):
    write(tmp_path / ".scarf", f"[defaults]\n{password_config}\n")

    with pytest.raises(ConfigError, match=message):
        load_config(cwd=tmp_path, home=tmp_path / "home")


def test_cli_and_environment_values_override_profile(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\nusername = "profile-user"\n'
        'password_env = "SCARF_PROFILE_PASSWORD"\nport = 2200\n',
    )
    monkeypatch.setenv("SCARF_SSH_USERNAME", "environment-user")
    monkeypatch.setenv("SCARF_SSH_PASSWORD", "environment-secret")
    monkeypatch.setenv("SCARF_PROFILE_PASSWORD", "profile-secret")
    settings = configure_settings(
        targets=["switch-a.example.net"],
        username="cli-user",
        password="cli-secret",
        cwd=project,
        home=home,
    )

    assert settings.connection_options("switch-a.example.net").auth == (
        "cli-user",
        "cli-secret",
    )


def test_environment_values_override_profile_without_cli_values(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\nusername = "profile-user"\n'
        'password_env = "SCARF_PROFILE_PASSWORD"\n',
    )
    monkeypatch.setenv("SCARF_SSH_USERNAME", "environment-user")
    monkeypatch.setenv("SCARF_SSH_PASSWORD", "environment-secret")
    monkeypatch.setenv("SCARF_PROFILE_PASSWORD", "profile-secret")
    settings = configure_settings(
        targets=["switch-a.example.net"], cwd=project, home=home
    )

    assert settings.connection_options("switch-a.example.net").auth == (
        "environment-user",
        "environment-secret",
    )


def test_identity_file_profile_creates_public_key_auth(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    key_file = project / "keys" / "lab_key"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\nidentity_file = "keys/lab_key"\n',
    )
    for name in (
        "SCARF_SSH_USERNAME",
        "SCARF_SSH_PASSWORD",
        "SCARF_VERIFY_HOST_KEY",
        "SCARF_ALLOW_IP_REUSE",
    ):
        monkeypatch.delenv(name, raising=False)
    options = configure_settings(
        targets=["switch-a.example.net"], cwd=project, home=home
    ).connection_options("switch-a.example.net")

    assert isinstance(options.auth, PublicKeyHandler)
    assert options.auth.client_keys == [str(key_file)]


def test_jump_profile_is_validated_but_not_yet_applied(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\njump = "lab"\n'
        '[jumps.lab]\nhost = "bastion.example.net"\n',
    )
    for name in (
        "SCARF_SSH_USERNAME",
        "SCARF_SSH_PASSWORD",
        "SCARF_VERIFY_HOST_KEY",
        "SCARF_ALLOW_IP_REUSE",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = configure_settings(
        targets=["switch-a.example.net"], cwd=project, home=home
    )

    with pytest.raises(JumpConfigurationNotSupported, match="not implemented yet"):
        settings.connection_options("switch-a.example.net")


def test_profile_password_environment_variable_is_required(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\npassword_env = "SCARF_MISSING_PASSWORD"\n',
    )
    monkeypatch.delenv("SCARF_MISSING_PASSWORD", raising=False)
    monkeypatch.delenv("SCARF_SSH_PASSWORD", raising=False)
    settings = configure_settings(
        targets=["switch-a.example.net"], cwd=project, home=home
    )

    with pytest.raises(ConfigError, match="SCARF_MISSING_PASSWORD is required"):
        settings.connection_options("switch-a.example.net")


@pytest.mark.asyncio
async def test_scan_only_commands_use_probe_options_without_password(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[networks."192.0.2.0/24"]\n'
        "port = 2202\ntimeout = 3.5\n"
        'password_env = "SCARF_MISSING_PASSWORD"\n',
    )
    monkeypatch.delenv("SCARF_MISSING_PASSWORD", raising=False)
    settings = configure_settings(
        targets=(), scan_targets=["192.0.2.10/32"], cwd=project, home=home
    )
    probed = []

    async def check_ssh(address, timeout, port):
        probed.append((str(address), timeout, port))
        return ProbeResult(address, True, "SHA256:lab")

    monkeypatch.setattr(scanner_module, "_check_ssh", check_ssh)
    monkeypatch.setattr(application.console, "log", lambda message: None)

    await application.scan_targets(settings, rate=0, watch=False)
    await application.show_info(settings)

    assert probed == [
        ("192.0.2.10", 3.5, 2202),
        ("192.0.2.10", 3.5, 2202),
    ]


def test_invalid_project_config_is_reported_as_cli_usage_error(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "project"
    write(project / ".scarf", "invalid = TOML = content")
    monkeypatch.chdir(project)

    result = CliRunner().invoke(
        cli,
        ["--target", "switch-a.example.net", "run", "show", "version"],
        env={"HOME": str(home)},
        catch_exceptions=False,
    )

    assert result.exit_code == 2
    assert "Could not read Scarf config" in result.output


def test_configured_jump_is_rejected_before_any_target_connection(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    project = home / "project"
    write(
        project / ".scarf",
        '[hosts."switch-a.example.net"]\njump = "lab"\n'
        '[jumps.lab]\nhost = "bastion.example.net"\n',
    )
    monkeypatch.chdir(project)

    result = CliRunner().invoke(
        cli,
        ["--target", "switch-a.example.net", "run", "show", "version"],
        env={"HOME": str(home)},
        catch_exceptions=False,
    )

    assert result.exit_code == 1
    assert "jump-box tunneling is not implemented yet" in result.output
