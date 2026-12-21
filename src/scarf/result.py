from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ntc_templates.parse import ParsingException, parse_output
from pydantic import BaseModel, ConfigDict


class Result(BaseModel):
    """Command output and execution status before parsing."""

    model_config = ConfigDict(frozen=True)

    target: str
    identity: str | None
    command: str
    exit_status: int
    stdout: str | bytes
    stderr: str | bytes

    def parse(
        self,
        *,
        platform: str,
        template_dir: Path | Sequence[Path] | None = None,
    ) -> "ParsedResult":
        """Parse stdout, trying custom directories in order then NTC defaults.

        A custom directory is skipped only when its index has no matching
        platform and command entry. Other template or parsing errors propagate.
        """
        output = self.stdout
        if isinstance(output, bytes):
            output = output.decode("utf-8")

        template_dirs: Sequence[Path]
        if isinstance(template_dir, Path):
            template_dirs = (template_dir,)
        else:
            template_dirs = template_dir or ()

        for custom_template_dir in template_dirs:
            try:
                records = parse_output(
                    platform=platform,
                    command=self.command,
                    data=output,
                    template_dir=str(custom_template_dir),
                )
            except ParsingException:
                continue
            break
        else:
            records = parse_output(
                platform=platform,
                command=self.command,
                data=output,
            )

        return ParsedResult(
            **self.model_dump(exclude={"platform", "results"}),
            platform=platform,
            results=records,
        )

    @property
    def to_json(self) -> str:
        """Serialize the result as JSON."""
        return self.model_dump_json()


class ParsedResult(Result):
    """Command result with parsed records from a platform template."""

    platform: str
    results: list[dict[str, Any]]

    @property
    def to_parsed_dict(self) -> dict[str, Any]:
        """Return the parsed CLI output shape, omitting raw command streams."""
        return self.model_dump(
            include={"target", "identity", "platform", "command", "results"},
            mode="json",
        )

    @property
    def to_parsed_json(self) -> str:
        """Serialize the parsed CLI output shape as JSON."""
        return self.model_dump_json(
            include={"target", "identity", "platform", "command", "results"}
        )
