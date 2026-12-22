from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ntc_templates.parse import ParsingException, parse_output
from pydantic import BaseModel, ConfigDict
from textfsm import TextFSM  # type: ignore[import-untyped]  # TextFSM has no stubs.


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
        platform: str | None = None,
        template_dir: Path | Sequence[Path] | None = None,
        template: Path | None = None,
    ) -> "ParsedResult":
        """Parse stdout with a specific template or indexed NTC templates.

        A specific ``template`` cannot be combined with ``template_dir`` and
        allows ``platform`` to be omitted. Indexed lookup requires ``platform``;
        a custom directory is skipped only when its index has no matching
        platform and command entry. Other template or parsing errors propagate.
        """
        if template is not None:
            if template_dir is not None:
                raise ValueError("template and template_dir cannot be used together")
        elif platform is None:
            raise ValueError("platform is required when template is not provided")

        output = self.stdout
        if isinstance(output, bytes):
            output = output.decode("utf-8")

        if template is not None:
            with template.open(encoding="utf-8") as template_file:
                parser = TextFSM(template_file)
                records = [
                    {
                        key.lower(): value
                        for key, value in zip(parser.header, row, strict=True)
                    }
                    for row in parser.ParseText(output)
                ]
        else:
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
    """Command result with parsed TextFSM records."""

    platform: str | None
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
