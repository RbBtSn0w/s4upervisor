from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import s4


def make_runtime_config(**overrides: object) -> s4.RuntimeConfig:
    defaults: dict[str, object] = {
        "supervisor_model": "cli/copilot",
        "supervisor_execution_mode": "sdk_controlled",
        "supervisor_transport": "auto",
        "codex_path": "/usr/bin/codex",
        "codex_execution_mode": "cli_autonomous",
        "codex_transport": "auto",
        "codex_model": None,
        "gemini_path": "/usr/bin/gemini",
        "gemini_execution_mode": "cli_autonomous",
        "gemini_transport": "auto",
        "gemini_model": "gemini-2.5-pro",
        "gemini_timeout_seconds": 90,
        "copilot_path": "/usr/bin/copilot",
        "copilot_execution_mode": "cli_autonomous",
        "copilot_transport": "auto",
        "copilot_model": "gpt-4.1",
        "workdir": Path.cwd(),
        "tracing_disabled": True,
    }
    defaults.update(overrides)
    return s4.RuntimeConfig(**defaults)


class DotenvTests(unittest.TestCase):
    def test_load_dotenv_file_parses_export_and_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            dotenv_path = Path(temp_dir) / ".env"
            dotenv_path.write_text(
                'export SUPERVISOR_MODEL="cli/copilot:gpt-4.1"\n'
                "SUPERVISOR_GEMINI_MODEL=gemini-2.5-pro\n"
                "SUPERVISOR_GEMINI_TRANSPORT=acp\n",
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {}, clear=True):
                s4.load_dotenv_file(dotenv_path)
                self.assertEqual(os.environ["SUPERVISOR_MODEL"], "cli/copilot:gpt-4.1")
                self.assertEqual(os.environ["SUPERVISOR_GEMINI_MODEL"], "gemini-2.5-pro")
                self.assertEqual(os.environ["SUPERVISOR_GEMINI_TRANSPORT"], "acp")

    def test_load_dotenv_file_rejects_invalid_lines(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            dotenv_path = Path(temp_dir) / ".env"
            dotenv_path.write_text("BROKEN_LINE\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaisesRegex(RuntimeError, "Invalid .env entry"):
                    s4.load_dotenv_file(dotenv_path)


class RuntimeConfigTests(unittest.TestCase):
    @mock.patch("s4.load_dotenv_file")
    @mock.patch("s4.resolve_copilot_executable_override")
    @mock.patch("s4.require_command_path")
    def test_load_runtime_config_defaults_to_local_cli_supervisor(
        self,
        require_command_path: mock.Mock,
        resolve_copilot_executable_override: mock.Mock,
        load_dotenv_file: mock.Mock,
    ) -> None:
        del load_dotenv_file
        require_command_path.side_effect = lambda name: f"/usr/bin/{name}"
        resolve_copilot_executable_override.return_value = "/usr/bin/copilot"

        with mock.patch.dict(os.environ, {}, clear=True):
            config = s4.load_runtime_config()

        self.assertEqual(config.supervisor_model, "cli/copilot")
        self.assertEqual(config.supervisor_execution_mode, "sdk_controlled")
        self.assertEqual(config.supervisor_transport, "auto")
        self.assertEqual(config.codex_path, "/usr/bin/codex")
        self.assertEqual(config.codex_execution_mode, "cli_autonomous")
        self.assertEqual(config.codex_transport, "auto")
        self.assertEqual(config.gemini_path, "/usr/bin/gemini")
        self.assertEqual(config.gemini_execution_mode, "cli_autonomous")
        self.assertEqual(config.gemini_transport, "auto")
        self.assertEqual(config.copilot_path, "/usr/bin/copilot")
        self.assertEqual(config.copilot_execution_mode, "cli_autonomous")
        self.assertEqual(config.copilot_transport, "auto")
        self.assertTrue(config.tracing_disabled)

    @mock.patch("s4.load_dotenv_file")
    @mock.patch("s4.resolve_copilot_executable_override")
    @mock.patch("s4.require_command_path")
    def test_load_runtime_config_rejects_non_cli_supervisor_model(
        self,
        require_command_path: mock.Mock,
        resolve_copilot_executable_override: mock.Mock,
        load_dotenv_file: mock.Mock,
    ) -> None:
        del load_dotenv_file
        require_command_path.side_effect = lambda name: f"/usr/bin/{name}"
        resolve_copilot_executable_override.return_value = "/usr/bin/copilot"

        with mock.patch.dict(os.environ, {"SUPERVISOR_MODEL": "gpt-5.4"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "SUPERVISOR_MODEL must be a local CLI model"):
                s4.load_runtime_config()

    @mock.patch("s4.load_dotenv_file")
    @mock.patch("s4.resolve_copilot_executable_override")
    @mock.patch("s4.require_command_path")
    def test_load_runtime_config_rejects_non_sdk_controlled_supervisor_mode(
        self,
        require_command_path: mock.Mock,
        resolve_copilot_executable_override: mock.Mock,
        load_dotenv_file: mock.Mock,
    ) -> None:
        del load_dotenv_file
        require_command_path.side_effect = lambda name: f"/usr/bin/{name}"
        resolve_copilot_executable_override.return_value = "/usr/bin/copilot"

        with mock.patch.dict(os.environ, {"SUPERVISOR_EXECUTION_MODE": "cli_autonomous"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "SUPERVISOR_EXECUTION_MODE must be 'sdk_controlled'"):
                s4.load_runtime_config()

    @mock.patch("s4.load_dotenv_file")
    @mock.patch("s4.resolve_copilot_executable_override")
    @mock.patch("s4.require_command_path")
    def test_load_runtime_config_rejects_invalid_vendor_transport_combo(
        self,
        require_command_path: mock.Mock,
        resolve_copilot_executable_override: mock.Mock,
        load_dotenv_file: mock.Mock,
    ) -> None:
        del load_dotenv_file
        require_command_path.side_effect = lambda name: f"/usr/bin/{name}"
        resolve_copilot_executable_override.return_value = "/usr/bin/copilot"

        with mock.patch.dict(os.environ, {"SUPERVISOR_CODEX_TRANSPORT": "acp"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "SUPERVISOR_CODEX_TRANSPORT must be 'auto'"):
                s4.load_runtime_config()

    @mock.patch("s4.shutil.which")
    def test_resolve_copilot_executable_override_allows_gh_fallback(
        self,
        which_mock: mock.Mock,
    ) -> None:
        which_mock.side_effect = lambda name: {"gh": "/usr/bin/gh"}.get(name)
        self.assertIsNone(s4.resolve_copilot_executable_override())

    @mock.patch("s4.shutil.which")
    def test_resolve_copilot_executable_override_requires_binary_or_gh(
        self,
        which_mock: mock.Mock,
    ) -> None:
        which_mock.return_value = None
        with self.assertRaisesRegex(RuntimeError, "copilot or gh"):
            s4.resolve_copilot_executable_override()


class CLIModelReferenceTests(unittest.TestCase):
    def test_normalize_cli_model_reference_accepts_short_vendor_name(self) -> None:
        self.assertEqual(
            s4.normalize_cli_model_reference(
                "copilot:gpt-4.1",
                env_name="SUPERVISOR_MODEL",
                default="cli/copilot",
            ),
            "cli/copilot:gpt-4.1",
        )

    def test_build_cli_model_name_rejects_unknown_vendor(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Unsupported CLI vendor"):
            s4.build_cli_model_name("unknown", None)

    def test_validate_cli_runtime_settings_rejects_invalid_copilot_sdk_transport(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "SUPERVISOR_COPILOT_TRANSPORT='acp'"):
            s4.validate_cli_runtime_settings(
                vendor="copilot",
                execution_mode="sdk_controlled",
                transport="acp",
                env_prefix="SUPERVISOR_COPILOT",
            )


class AgentBuildTests(unittest.TestCase):
    def test_build_codex_specialist_uses_cli_autonomous_model(self) -> None:
        agent = s4.build_codex_specialist(make_runtime_config(codex_model="gpt-5-codex"))

        self.assertEqual(agent.model, "cli/codex:gpt-5-codex")
        self.assertEqual(agent.model_settings.extra_args["cli_execution_mode"], "cli_autonomous")
        self.assertEqual(agent.model_settings.extra_args["cli_transport"], "auto")
        self.assertEqual(agent.model_settings.extra_args["cli_cwd"], str(Path.cwd()))
        self.assertEqual(agent.model_settings.extra_args["cli_executable_path"], "/usr/bin/codex")

    def test_build_gemini_specialist_uses_configured_transport(self) -> None:
        agent = s4.build_gemini_specialist(
            make_runtime_config(
                gemini_execution_mode="cli_autonomous",
                gemini_transport="acp",
            )
        )

        self.assertEqual(agent.model_settings.extra_args["cli_execution_mode"], "cli_autonomous")
        self.assertEqual(agent.model_settings.extra_args["cli_transport"], "acp")

    def test_build_supervisor_agent_exposes_three_specialists(self) -> None:
        agent = s4.build_supervisor_agent(make_runtime_config())

        self.assertEqual(agent.model, "cli/copilot")
        self.assertEqual(agent.model_settings.extra_args["cli_execution_mode"], "sdk_controlled")
        self.assertEqual(agent.model_settings.extra_args["cli_transport"], "auto")
        self.assertEqual(
            [tool.name for tool in agent.tools],
            [
                "ask_codex_specialist",
                "ask_gemini_specialist",
                "ask_copilot_specialist",
            ],
        )


class RunPromptTests(unittest.IsolatedAsyncioTestCase):
    @mock.patch("s4.Runner.run", new_callable=mock.AsyncMock)
    async def test_run_prompt_uses_cli_provider(self, run_mock: mock.AsyncMock) -> None:
        run_mock.return_value = SimpleNamespace(final_output="OK")

        output = await s4.run_prompt("Summarize the repo", make_runtime_config())

        self.assertEqual(output, "OK")
        self.assertEqual(run_mock.await_count, 1)
        _, kwargs = run_mock.await_args
        self.assertIsInstance(kwargs["run_config"].model_provider, s4.CLIProvider)
        self.assertTrue(kwargs["run_config"].tracing_disabled)


if __name__ == "__main__":
    unittest.main()
