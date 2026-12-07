"""Tests for the kokoro-reader command (no server, no network)."""


import pytest

from kokoro_reader import cli


def args_for(argv, env=None):
    args = cli.build_parser().parse_args(argv)
    args.env = env or {}
    return args


def test_env_file_parsing(tmp_path):
    f = tmp_path / ".env"
    f.write_text('# comment\nKOKORO_PORT=9000\nKOKORO_API_KEY="quoted value"\n\nBROKEN LINE\n')
    assert cli.read_env_file(f) == {"KOKORO_PORT": "9000", "KOKORO_API_KEY": "quoted value"}


def test_setting_precedence(monkeypatch):
    monkeypatch.delenv("KOKORO_PORT", raising=False)
    args = args_for(["start"], env={"KOKORO_PORT": "9000"})
    assert cli.setting(args, "port", "KOKORO_PORT", 8880) == "9000"           # .env beats default
    monkeypatch.setenv("KOKORO_PORT", "9100")
    assert cli.setting(args, "port", "KOKORO_PORT", 8880) == "9100"           # environment beats .env
    assert cli.setting(args_for(["start", "--port", "9200"]), "port", "KOKORO_PORT") == 9200  # flag wins


def test_start_refuses_public_host_without_key(monkeypatch):
    monkeypatch.delenv("KOKORO_API_KEY", raising=False)
    with pytest.raises(cli.CliError, match="API key"):
        cli.cmd_start(args_for(["start", "--host", "0.0.0.0"]))


def test_auto_prefers_the_machine_best_engine(monkeypatch):
    monkeypatch.setattr(cli, "best_engine", lambda: "gpu")
    monkeypatch.setattr(cli, "installed", lambda e: True)
    assert cli.pick_engine("auto") == "gpu"
    monkeypatch.setattr(cli, "installed", lambda e: e == "lite")  # gpu not installed yet
    assert cli.pick_engine("auto") == "lite"
    monkeypatch.setattr(cli, "installed", lambda e: False)
    with pytest.raises(cli.CliError, match="setup"):
        cli.pick_engine("auto")
    assert cli.pick_engine("lite") == "lite"  # explicit choice is kept


def test_lite_precision_uses_what_is_downloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LITE_MODELS_DIR", tmp_path)
    monkeypatch.delenv("KOKORO_LITE_PRECISION", raising=False)
    (tmp_path / "kokoro-v1.0.int8.onnx").write_bytes(b"x")
    assert cli.lite_precision(args_for(["start"])) == "int8"
    (tmp_path / "kokoro-v1.0.fp16.onnx").write_bytes(b"x")
    assert cli.lite_precision(args_for(["start"])) == "fp16"
    assert cli.lite_precision(args_for(["start", "--precision", "fp32"])) == "fp32"


def test_stale_state_is_not_our_process(tmp_path, monkeypatch):
    assert not cli.our_process(None)
    assert not cli.our_process({"pid": 2**22 + 12345})  # no such process
    import os
    assert not cli.our_process({"pid": os.getpid()})    # alive, but not kokoro_reader


def test_download_checks_the_checksum(tmp_path, monkeypatch):
    src = tmp_path / "src.bin"
    src.write_bytes(b"model bytes")
    good = cli.sha256(src)
    dest = tmp_path / "out" / "model.bin"
    cli.download(src.as_uri(), dest, good)
    assert dest.read_bytes() == b"model bytes"
    with pytest.raises(cli.CliError, match="checksum"):
        cli.download(src.as_uri(), tmp_path / "out" / "bad.bin", "0" * 64)
    assert not (tmp_path / "out" / "bad.bin.part").exists()


def test_status_when_nothing_runs(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "STATE_FILE", tmp_path / "server.json")
    monkeypatch.setattr(cli, "health", lambda *a, **k: None)
    monkeypatch.setattr(cli, "nvidia_gpus", lambda: [])
    assert cli.cmd_status(args_for(["status", "--port", "1"])) == 3
    assert "No Kokoro server running" in capsys.readouterr().out


def test_every_command_has_help():
    for name in ["setup", "start", "stop", "status", "logs", "doctor", "voices", "benchmark"]:
        with pytest.raises(SystemExit) as e:
            cli.build_parser().parse_args([name, "--help"])
        assert e.value.code == 0
