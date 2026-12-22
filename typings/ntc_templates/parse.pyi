"""Typing surface for ntc_templates.parse used by Scarf."""

class ParsingException(Exception): ...

def parse_output(
    platform: str | None = ...,
    command: str | None = ...,
    data: str | None = ...,
    template_dir: str | None = ...,
    try_fallback: bool = ...,
) -> list[dict[str, str]]: ...
