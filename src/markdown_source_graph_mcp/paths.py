import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MARKDOWN_EXTENSIONS = {".md", ".mdx", ".markdown", ".mdown", ".mkd", ".mkdn"}


@dataclass(frozen=True)
class MarkdownRoot:
    root_id: str
    path: Path
    public_path: str | None

    def require_root(self, root_id: str) -> None:
        if root_id != self.root_id:
            raise ValueError(f"Unknown Markdown root: {root_id!r}.")

    def safe_document_path(self, relative_path: str) -> Path:
        normalized = self.validate_relative_markdown_path(relative_path)
        resolved_root = self.path.resolve()
        target = (resolved_root / Path(*PurePosixPath(normalized).parts)).resolve()
        if not target.is_relative_to(resolved_root):
            raise ValueError("Path escapes the configured Markdown root.")
        return target

    @staticmethod
    def validate_relative_markdown_path(relative_path: str) -> str:
        normalized = relative_path.replace("\\", "/")
        pure = PurePosixPath(normalized)
        if (
            not normalized
            or pure.is_absolute()
            or re.match(r"^[A-Za-z]:[\\/]", normalized)
            or ".." in pure.parts
            or Path(normalized).suffix.lower() not in MARKDOWN_EXTENSIONS
        ):
            raise ValueError("Path must be a relative Markdown path inside the configured root.")
        return pure.as_posix()

    def document_uri(self, relative_path: str) -> str:
        relative = relative_path.replace("\\", "/").lstrip("/")
        if not self.public_path:
            return f"md://{self.root_id}/{relative}"
        if "\\" in self.public_path:
            return self.public_path.rstrip("\\/") + "\\" + relative.replace("/", "\\")
        return self.public_path.rstrip("/") + "/" + relative
