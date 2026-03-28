from __future__ import annotations

import argparse
import asyncio
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

try:
    from agents import Agent, CLIProvider, ModelSettings, RunConfig, Runner
except ImportError as exc:
    raise RuntimeError(
        "Could not import the required forked 'agents' SDK. This project must run against the "
        "vendored ./openai-agents-python source tree, not a stock PyPI installation. Install it "
        "into the project virtualenv first, for example: "
        "./.venv/bin/pip install -e ./openai-agents-python"
    ) from exc

APP_NAME = "s4upervisor"
DEFAULT_GEMINI_TIMEOUT_SECONDS = 120
DEFAULT_TRACING_DISABLED = True
LOCAL_CLI_VENDORS = frozenset({"codex", "gemini", "copilot"})
CLI_EXECUTION_MODES = frozenset({"sdk_controlled", "cli_autonomous"})
CLI_TRANSPORTS = frozenset({"auto", "acp", "json", "jsonl", "stream_json"})


@dataclass(frozen=True)
class RuntimeConfig:
    supervisor_model: str
    supervisor_execution_mode: str
    supervisor_transport: str
    codex_path: str
    codex_execution_mode: str
    codex_transport: str
    codex_model: str | None
    gemini_path: str
    gemini_execution_mode: str
    gemini_transport: str
    gemini_model: str | None
    gemini_timeout_seconds: int
    copilot_path: str | None
    copilot_execution_mode: str
    copilot_transport: str
    copilot_model: str | None
    workdir: Path
    tracing_disabled: bool


def load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    if not path.is_file():
        raise RuntimeError(f"{path} exists but is not a file.")

    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            raise RuntimeError(f"Invalid .env entry at line {line_number}: {raw_line}")

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            raise RuntimeError(f"Missing key in .env at line {line_number}.")
        if value and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def require_non_empty(value: str | None, name: str) -> str:
    if value is None:
        raise RuntimeError(f"{name} is required.")
    trimmed = value.strip()
    if not trimmed:
        raise RuntimeError(f"{name} must not be empty.")
    return trimmed


def read_optional_env(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        raise RuntimeError(f"{name} must not be empty when set.")
    return trimmed


def read_bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default

    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be one of 1/0, true/false, yes/no, on/off.")


def read_positive_int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if parsed <= 0:
        raise RuntimeError(f"{name} must be greater than 0.")
    return parsed


def read_choice_env(name: str, default: str, *, allowed: frozenset[str]) -> str:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip()
    if normalized not in allowed:
        allowed_values = ", ".join(sorted(allowed))
        raise RuntimeError(f"{name} must be one of: {allowed_values}.")
    return normalized


def require_command_path(command_name: str) -> str:
    path = shutil.which(command_name)
    if path is None:
        raise RuntimeError(f"Required command not found in PATH: {command_name}")
    return path


def resolve_copilot_executable_override() -> str | None:
    copilot_path = shutil.which("copilot")
    if copilot_path is not None:
        return copilot_path
    if shutil.which("gh") is not None:
        return None
    raise RuntimeError("Required command not found in PATH: copilot or gh")


def normalize_cli_model_reference(value: str | None, *, env_name: str, default: str) -> str:
    raw = value.strip() if value is not None else default
    lowered = raw.lower()
    if lowered.startswith("cli/") or lowered.startswith("cli:"):
        vendor = lowered[4:].split(":", 1)[0].strip()
        if vendor not in LOCAL_CLI_VENDORS:
            raise RuntimeError(
                f"{env_name} must reference a supported local CLI vendor: "
                "cli/codex, cli/gemini[:MODEL], or cli/copilot[:MODEL]."
            )
        return raw

    vendor = lowered.split(":", 1)[0].strip()
    if vendor in LOCAL_CLI_VENDORS:
        return f"cli/{raw}"

    raise RuntimeError(
        f"{env_name} must be a local CLI model such as "
        "cli/copilot, cli/gemini:gemini-2.5-pro, or cli/codex."
    )


def extract_cli_vendor(model_name: str) -> str:
    normalized = normalize_cli_model_reference(
        model_name,
        env_name="model_name",
        default="cli/copilot",
    )
    raw = normalized[4:] if normalized.startswith(("cli/", "cli:")) else normalized
    vendor = raw.split(":", 1)[0].strip().lower()
    if vendor not in LOCAL_CLI_VENDORS:
        raise RuntimeError(f"Unsupported CLI vendor: {vendor}")
    return vendor


def build_cli_model_name(vendor: str, model_name: str | None) -> str:
    if vendor not in LOCAL_CLI_VENDORS:
        raise RuntimeError(f"Unsupported CLI vendor: {vendor}")
    if model_name is None:
        return f"cli/{vendor}"
    return f"cli/{vendor}:{require_non_empty(model_name, f'{vendor} model')}"


def build_cli_model_settings(
    *,
    execution_mode: str,
    transport: str,
    cwd: Path,
    executable_path: str | None = None,
    timeout_seconds: int | None = None,
) -> ModelSettings:
    extra_args: dict[str, object] = {
        "cli_execution_mode": execution_mode,
        "cli_transport": transport,
        "cli_cwd": str(cwd),
    }
    if executable_path is not None:
        extra_args["cli_executable_path"] = executable_path
    if timeout_seconds is not None:
        extra_args["cli_timeout_seconds"] = timeout_seconds
    return ModelSettings(extra_args=extra_args)


def validate_cli_runtime_settings(
    *,
    vendor: str,
    execution_mode: str,
    transport: str,
    env_prefix: str,
) -> None:
    if execution_mode not in CLI_EXECUTION_MODES:
        allowed_modes = ", ".join(sorted(CLI_EXECUTION_MODES))
        raise RuntimeError(f"{env_prefix}_EXECUTION_MODE must be one of: {allowed_modes}.")
    if transport not in CLI_TRANSPORTS:
        allowed_transports = ", ".join(sorted(CLI_TRANSPORTS))
        raise RuntimeError(f"{env_prefix}_TRANSPORT must be one of: {allowed_transports}.")

    if vendor == "codex":
        if transport != "auto":
            raise RuntimeError(f"{env_prefix}_TRANSPORT must be 'auto' for codex.")
        return

    if vendor == "gemini":
        allowed_transports = (
            {"auto", "json"} if execution_mode == "sdk_controlled" else {"auto", "acp", "stream_json"}
        )
    elif vendor == "copilot":
        allowed_transports = (
            {"auto", "jsonl"} if execution_mode == "sdk_controlled" else {"auto", "acp", "jsonl"}
        )
    else:
        raise RuntimeError(f"Unsupported CLI vendor: {vendor}")

    if transport not in allowed_transports:
        allowed_list = ", ".join(sorted(allowed_transports))
        raise RuntimeError(
            f"{env_prefix}_TRANSPORT={transport!r} is not supported for {vendor} when "
            f"{env_prefix}_EXECUTION_MODE={execution_mode!r}. Use one of: {allowed_list}."
        )


def build_supervisor_model_settings(config: RuntimeConfig) -> ModelSettings:
    vendor = extract_cli_vendor(config.supervisor_model)
    timeout_seconds: int | None = None
    executable_path: str | None = None

    if vendor == "codex":
        executable_path = config.codex_path
    elif vendor == "gemini":
        executable_path = config.gemini_path
        timeout_seconds = config.gemini_timeout_seconds
    elif vendor == "copilot":
        executable_path = config.copilot_path

    return build_cli_model_settings(
        execution_mode=config.supervisor_execution_mode,
        transport=config.supervisor_transport,
        cwd=config.workdir,
        executable_path=executable_path,
        timeout_seconds=timeout_seconds,
    )


def load_runtime_config() -> RuntimeConfig:
    load_dotenv_file(Path(".env"))

    supervisor_model = normalize_cli_model_reference(
        read_optional_env("SUPERVISOR_MODEL"),
        env_name="SUPERVISOR_MODEL",
        default="cli/copilot",
    )
    supervisor_execution_mode = read_choice_env(
        "SUPERVISOR_EXECUTION_MODE",
        "sdk_controlled",
        allowed=CLI_EXECUTION_MODES,
    )
    if supervisor_execution_mode != "sdk_controlled":
        raise RuntimeError(
            "SUPERVISOR_EXECUTION_MODE must be 'sdk_controlled' because the supervisor depends "
            "on SDK-managed tool delegation."
        )
    supervisor_transport = read_choice_env(
        "SUPERVISOR_TRANSPORT",
        "auto",
        allowed=CLI_TRANSPORTS,
    )
    codex_path = require_command_path("codex")
    codex_execution_mode = read_choice_env(
        "SUPERVISOR_CODEX_EXECUTION_MODE",
        "cli_autonomous",
        allowed=CLI_EXECUTION_MODES,
    )
    codex_transport = read_choice_env(
        "SUPERVISOR_CODEX_TRANSPORT",
        "auto",
        allowed=CLI_TRANSPORTS,
    )
    codex_model = read_optional_env("SUPERVISOR_CODEX_MODEL")
    gemini_path = require_command_path("gemini")
    gemini_execution_mode = read_choice_env(
        "SUPERVISOR_GEMINI_EXECUTION_MODE",
        "cli_autonomous",
        allowed=CLI_EXECUTION_MODES,
    )
    gemini_transport = read_choice_env(
        "SUPERVISOR_GEMINI_TRANSPORT",
        "auto",
        allowed=CLI_TRANSPORTS,
    )
    gemini_model = read_optional_env("SUPERVISOR_GEMINI_MODEL")
    gemini_timeout_seconds = read_positive_int_env(
        "SUPERVISOR_GEMINI_TIMEOUT_SECONDS",
        DEFAULT_GEMINI_TIMEOUT_SECONDS,
    )
    copilot_path = resolve_copilot_executable_override()
    copilot_execution_mode = read_choice_env(
        "SUPERVISOR_COPILOT_EXECUTION_MODE",
        "cli_autonomous",
        allowed=CLI_EXECUTION_MODES,
    )
    copilot_transport = read_choice_env(
        "SUPERVISOR_COPILOT_TRANSPORT",
        "auto",
        allowed=CLI_TRANSPORTS,
    )
    copilot_model = read_optional_env("SUPERVISOR_COPILOT_MODEL")
    tracing_disabled = read_bool_env(
        "SUPERVISOR_DISABLE_TRACING",
        default=DEFAULT_TRACING_DISABLED,
    )

    workdir_value = read_optional_env("SUPERVISOR_WORKDIR")
    workdir = Path(workdir_value).expanduser().resolve() if workdir_value else Path.cwd().resolve()
    if not workdir.exists():
        raise RuntimeError(f"SUPERVISOR_WORKDIR does not exist: {workdir}")
    if not workdir.is_dir():
        raise RuntimeError(f"SUPERVISOR_WORKDIR is not a directory: {workdir}")

    validate_cli_runtime_settings(
        vendor=extract_cli_vendor(supervisor_model),
        execution_mode=supervisor_execution_mode,
        transport=supervisor_transport,
        env_prefix="SUPERVISOR",
    )
    validate_cli_runtime_settings(
        vendor="codex",
        execution_mode=codex_execution_mode,
        transport=codex_transport,
        env_prefix="SUPERVISOR_CODEX",
    )
    validate_cli_runtime_settings(
        vendor="gemini",
        execution_mode=gemini_execution_mode,
        transport=gemini_transport,
        env_prefix="SUPERVISOR_GEMINI",
    )
    validate_cli_runtime_settings(
        vendor="copilot",
        execution_mode=copilot_execution_mode,
        transport=copilot_transport,
        env_prefix="SUPERVISOR_COPILOT",
    )

    return RuntimeConfig(
        supervisor_model=supervisor_model,
        supervisor_execution_mode=supervisor_execution_mode,
        supervisor_transport=supervisor_transport,
        codex_path=codex_path,
        codex_execution_mode=codex_execution_mode,
        codex_transport=codex_transport,
        codex_model=codex_model,
        gemini_path=gemini_path,
        gemini_execution_mode=gemini_execution_mode,
        gemini_transport=gemini_transport,
        gemini_model=gemini_model,
        gemini_timeout_seconds=gemini_timeout_seconds,
        copilot_path=copilot_path,
        copilot_execution_mode=copilot_execution_mode,
        copilot_transport=copilot_transport,
        copilot_model=copilot_model,
        workdir=workdir,
        tracing_disabled=tracing_disabled,
    )


def build_codex_specialist(config: RuntimeConfig) -> Agent:
    return Agent(
        name="Codex Specialist",
        instructions=(
            "You are the Codex specialist. Handle tasks that depend on the local workspace, "
            "source files, shell reasoning, debugging, implementation planning, or edits. "
            "Use the current repository as ground truth and answer in the caller's language."
        ),
        model=build_cli_model_name("codex", config.codex_model),
        model_settings=build_cli_model_settings(
            execution_mode=config.codex_execution_mode,
            transport=config.codex_transport,
            cwd=config.workdir,
            executable_path=config.codex_path,
        ),
    )


def build_gemini_specialist(config: RuntimeConfig) -> Agent:
    return Agent(
        name="Gemini Specialist",
        instructions=(
            "You are the Gemini specialist. Focus on read-only analysis, planning, summaries, "
            "comparisons, and second opinions. Do not modify files. Answer in the caller's "
            "language."
        ),
        model=build_cli_model_name("gemini", config.gemini_model),
        model_settings=build_cli_model_settings(
            execution_mode=config.gemini_execution_mode,
            transport=config.gemini_transport,
            cwd=config.workdir,
            executable_path=config.gemini_path,
            timeout_seconds=config.gemini_timeout_seconds,
        ),
    )


def build_copilot_specialist(config: RuntimeConfig) -> Agent:
    return Agent(
        name="Copilot Specialist",
        instructions=(
            "You are the Copilot specialist. Focus on code review, GitHub-aware analysis, "
            "cross-checking, and second opinions. Treat the local workspace and any configured "
            "provider-native tools as your context. Answer in the caller's language."
        ),
        model=build_cli_model_name("copilot", config.copilot_model),
        model_settings=build_cli_model_settings(
            execution_mode=config.copilot_execution_mode,
            transport=config.copilot_transport,
            cwd=config.workdir,
            executable_path=config.copilot_path,
        ),
    )


def build_supervisor_agent(config: RuntimeConfig) -> Agent:
    codex_specialist = build_codex_specialist(config)
    gemini_specialist = build_gemini_specialist(config)
    copilot_specialist = build_copilot_specialist(config)

    codex_delegate = codex_specialist.as_tool(
        tool_name="ask_codex_specialist",
        tool_description=(
            "Delegate workspace-aware tasks to Codex. Use this for local code inspection, shell "
            "reasoning, implementation work, debugging, and anything tied to current files."
        ),
    )
    gemini_delegate = gemini_specialist.as_tool(
        tool_name="ask_gemini_specialist",
        tool_description=(
            "Delegate read-only analysis to Gemini. Use this for planning, rewrites, summaries, "
            "comparisons, and broad second opinions."
        ),
    )
    copilot_delegate = copilot_specialist.as_tool(
        tool_name="ask_copilot_specialist",
        tool_description=(
            "Delegate review and cross-checking to Copilot. Use this for code review, "
            "GitHub-aware analysis, validation, and explicit Copilot requests."
        ),
    )

    return Agent(
        name="Local CLI Supervisor",
        instructions=(
            "You coordinate specialized local CLI agents. Always delegate to at least one "
            "specialist before answering. Choose ask_codex_specialist for local workspace and "
            "implementation tasks. Choose ask_gemini_specialist for read-only analysis, planning, "
            "and summaries. Choose ask_copilot_specialist for code review, validation, GitHub-"
            "aware analysis, and explicit Copilot requests. Call multiple specialists only when "
            "cross-checking materially improves the result. Return a concise final answer in the "
            "user's language."
        ),
        tools=[codex_delegate, gemini_delegate, copilot_delegate],
        model=config.supervisor_model,
        model_settings=build_supervisor_model_settings(config),
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the local CLI supervisor.")
    parser.add_argument(
        "prompt",
        nargs="?",
        help="User prompt. If omitted, stdin is used when piped.",
    )
    return parser.parse_args()


def resolve_prompt(prompt_argument: str | None) -> str:
    if prompt_argument is not None:
        return require_non_empty(prompt_argument, "prompt")

    if not sys.stdin.isatty():
        return require_non_empty(sys.stdin.read(), "prompt")

    raise RuntimeError("Provide a prompt argument or pipe a prompt into stdin.")


async def run_prompt(prompt: str, config: RuntimeConfig) -> str:
    supervisor = build_supervisor_agent(config)
    run_config = RunConfig(
        model_provider=CLIProvider(),
        tracing_disabled=config.tracing_disabled,
        workflow_name=APP_NAME,
    )
    result = await Runner.run(supervisor, prompt, run_config=run_config)
    return str(result.final_output)


def main() -> int:
    args = parse_args()
    prompt = resolve_prompt(args.prompt)
    config = load_runtime_config()
    output = asyncio.run(run_prompt(prompt, config))
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
