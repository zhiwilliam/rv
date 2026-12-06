from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import frontmatter
import yaml


class PromptRegistry:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def load(self, relative: str) -> tuple[dict[str, Any], str]:
        path = self.root / relative
        post = frontmatter.load(str(path))
        meta = dict(post.metadata)
        return meta, str(post.content)

    def render(self, relative: str, variables: dict[str, Any]) -> str:
        meta, body = self.load(relative)
        declared = meta.get("variables") or {}
        for key in declared:
            if key not in variables:
                raise KeyError(f"missing prompt variable: {key} for {relative}")

        def replacer(match: re.Match[str]) -> str:
            name = match.group(1)
            val = variables.get(name, "")
            if isinstance(val, (dict, list)):
                return yaml.safe_dump(val, allow_unicode=True, sort_keys=False)
            return str(val)

        return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", replacer, body)
