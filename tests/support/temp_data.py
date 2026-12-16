"""Temporary test data directories and safe fixture copying."""

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from tests.support.fixtures import fixture_path


class TempDataSource:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def _resolve(self, name: str) -> Path:
        candidate = (self._root / name).resolve()
        if not candidate.is_relative_to(self._root):
            raise ValueError(f"temporary path escapes test data root: {name}")
        return candidate

    def write_bytes(self, name: str, content: bytes) -> Path:
        target = self._resolve(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return target

    def write_text(self, name: str, content: str) -> Path:
        return self.write_bytes(name, content.encode("utf-8"))

    def copy_fixture(self, relative_path: str, *, target_name: str | None = None) -> Path:
        source = fixture_path(relative_path)
        target = target_name if target_name is not None else Path(relative_path).name
        return self.write_bytes(target, source.read_bytes())

    def list_files(self) -> tuple[Path, ...]:
        return tuple(sorted(path for path in self._root.rglob("*") if path.is_file()))

    def cleanup(self) -> None:
        shutil.rmtree(self._root, ignore_errors=True)


@contextmanager
def temporary_fixture_store() -> Iterator[TempDataSource]:
    with tempfile.TemporaryDirectory(prefix="aksara-test-data-") as temporary_root:
        yield TempDataSource(Path(temporary_root))
