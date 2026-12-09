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


def test_setup_auto_asks_before_gpu_default_lite(monkeypatch):
    """auto may detect a GPU, but the ~2.5 GB CUDA install is opt-in (default N → lite)."""
    monkeypatch.setattr(cli, "best_engine", lambda: "gpu")
    monkeypatch.setattr(cli, "nvidia_gpus", lambda: [{"name": "NVIDIA T500"}])
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda q: "n")
    assert cli.setup_engine("auto") == "lite"
    monkeypatch.setattr("builtins.input", lambda q: "y")
    assert cli.setup_engine("auto") == "gpu"
    assert cli.setup_engine("gpu") == "gpu"   # explicit: never ask
    assert cli.setup_engine("lite") == "lite"
    monkeypatch.setattr(cli, "best_engine", lambda: "lite")
    assert cli.setup_engine("auto") == "lite"  # no GPU: no ask
    monkeypatch.setattr(cli, "best_engine", lambda: "gpu")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)  # CI / piped: no hang
    assert cli.setup_engine("auto") == "lite"


def test_precision_per_engine(monkeypatch):
    monkeypatch.delenv("KOKORO_LITE_PRECISION", raising=False)
    monkeypatch.setattr(cli.models, "precisions_present", lambda: ["int8"])
    assert cli.engine_precision(args_for(["start"]), "lite") == "int8"  # what's downloaded
    monkeypatch.setattr(cli.models, "precisions_present", lambda: [])
    assert cli.engine_precision(args_for(["start"]), "lite") == "fp16"
    assert cli.engine_precision(args_for(["start", "--precision", "fp32"]), "lite") == "fp32"
    assert cli.engine_precision(args_for(["start"]), "gpu") == "fp32"  # Pascal is slow at fp16


def test_uninstall_asks_and_removes_only_our_folders(monkeypatch, tmp_path):
    data, lite, run = tmp_path / "data", tmp_path / ".lite", tmp_path / ".run"
    for d in (data / "models" / "onnx", lite / "venv", run):
        d.mkdir(parents=True)
        (d / "f").write_bytes(b"x" * 10)
    monkeypatch.setenv("KOKORO_DATA_DIR", str(data))
    monkeypatch.setattr(cli, "ENV_DIRS", {"lite": lite / "venv", "gpu": tmp_path / ".gpu" / "venv"})
    monkeypatch.setattr(cli, "RUN_DIR", run)
    monkeypatch.setattr(cli, "health", lambda *a, **k: None)
    monkeypatch.setattr(cli, "read_state", lambda: None)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)  # no docker
    monkeypatch.setattr("builtins.input", lambda q: "n")
    assert cli.main(["uninstall"]) == 0 and data.exists()  # said no: nothing removed
    assert cli.main(["uninstall", "-y"]) == 0
    assert not data.exists() and not lite.exists() and not run.exists()
    assert (tmp_path / "f").exists() is False and tmp_path.exists()


def test_stale_state_is_not_our_process(tmp_path, monkeypatch):
    assert not cli.our_process(None)
    assert not cli.our_process({"pid": 2**22 + 12345})  # no such process
    import os
    assert not cli.our_process({"pid": os.getpid()})    # alive, but not kokoro_reader


def test_status_when_nothing_runs(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "STATE_FILE", tmp_path / "server.json")
    monkeypatch.setattr(cli, "health", lambda *a, **k: None)
    monkeypatch.setattr(cli, "nvidia_gpus", lambda: [])
    assert cli.cmd_status(args_for(["status", "--port", "1"])) == 3
    assert "No Kokoro server running" in capsys.readouterr().out


def test_every_command_has_help():
    for name in ["setup", "start", "stop", "status", "logs", "doctor", "voices", "cache", "benchmark"]:
        with pytest.raises(SystemExit) as e:
            cli.build_parser().parse_args([name, "--help"])
        assert e.value.code == 0


def test_start_env_file_may_repeat_our_settings(monkeypatch, tmp_path):
    """server/.env often sets KOKORO_PORT / KOKORO_API_KEY too: that must not crash."""
    captured = {}

    class Proc:
        pid = 4242

        def poll(self):
            return None

    monkeypatch.setattr(cli, "health", lambda *a, **k: None)
    monkeypatch.setattr(cli, "port_in_use", lambda port: False)
    monkeypatch.setattr(cli, "installed", lambda e: True)
    monkeypatch.setattr(cli, "RUN_DIR", tmp_path)
    monkeypatch.setattr(cli, "STATE_FILE", tmp_path / "s.json")
    monkeypatch.setattr(cli, "LOG_FILE", tmp_path / "s.log")
    monkeypatch.setattr(cli, "wait_until_healthy", lambda *a: {"engine": "lite", "device": "cpu", "model_precision": "fp16"})
    monkeypatch.setattr(cli.subprocess, "Popen", lambda cmd, env, **kw: captured.update(env=env, cmd=cmd) or Proc())
    args = args_for(["start", "--engine", "lite", "--port", "9999"],
                    env={"KOKORO_PORT": "8880", "KOKORO_API_KEY": "from-env-file"})
    assert cli.cmd_start(args) == 0
    assert captured["env"]["KOKORO_API_KEY"] == "from-env-file"
    assert "9999" in captured["cmd"]
    assert "from-env-file" not in " ".join(captured["cmd"])  # never on the command line
