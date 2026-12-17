"""Where designs are stored. The service only knows the DesignRepository protocol.

Two implementations:
    InMemoryDesignRepository  - for tests, and for quick local runs (lost on restart)
    JsonFileDesignRepository  - one JSON file per design in a folder; survives restarts

Both store *copies*. A Design is mutable through its methods, so handing out the stored
object itself would let a caller change what's "in the database" without saving.

Both do the version check inside the same lock as the write (compare-and-swap). Checking
the version in the service and writing afterwards would leave a gap where two saves of
the same version could both succeed.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Protocol
from uuid import UUID

from src.domain import Design


class DesignNotFound(Exception):
    def __init__(self, design_id: UUID) -> None:
        super().__init__(f"There is no design '{design_id}'.")
        self.design_id = design_id


class VersionConflict(Exception):
    def __init__(self, design_id: UUID, expected: int, current: int) -> None:
        super().__init__(
            f"Design '{design_id}' is at version {current}, but the save was based on "
            f"version {expected}. Reload it and try again."
        )
        self.design_id = design_id
        self.expected = expected
        self.current = current


class DesignRepository(Protocol):
    def add(self, design: Design) -> None: ...

    def get(self, design_id: UUID) -> Design: ...

    def list(self) -> list[Design]: ...

    def replace(self, design: Design, expected_version: int) -> None:
        """Store `design` only if the stored version still equals `expected_version`."""
        ...


def _copy(design: Design) -> Design:
    return design.model_copy(deep=True)


class InMemoryDesignRepository:
    def __init__(self) -> None:
        self._designs: dict[UUID, Design] = {}
        self._lock = threading.Lock()

    def add(self, design: Design) -> None:
        with self._lock:
            if design.id in self._designs:
                raise ValueError(f"Design '{design.id}' already exists.")
            self._designs[design.id] = _copy(design)

    def get(self, design_id: UUID) -> Design:
        with self._lock:
            if design_id not in self._designs:
                raise DesignNotFound(design_id)
            return _copy(self._designs[design_id])

    def list(self) -> list[Design]:
        with self._lock:
            return [_copy(d) for d in self._designs.values()]

    def replace(self, design: Design, expected_version: int) -> None:
        with self._lock:
            stored = self._designs.get(design.id)
            if stored is None:
                raise DesignNotFound(design.id)
            if stored.version != expected_version:
                raise VersionConflict(design.id, expected_version, stored.version)
            self._designs[design.id] = _copy(design)


class JsonFileDesignRepository:
    """One `<id>.json` file per design. Fine for a single-process dev server."""

    def __init__(self, folder: str | Path) -> None:
        self._folder = Path(folder)
        self._folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, design_id: UUID) -> Path:
        return self._folder / f"{design_id}.json"

    def _read(self, path: Path) -> Design:
        return Design.model_validate_json(path.read_text(encoding="utf-8"))

    def _write(self, design: Design) -> None:
        # Write to a temp file, then rename: a crash mid-write never leaves half a file.
        data = json.dumps(design.model_dump(mode="json"), indent=2)
        fd, tmp = tempfile.mkstemp(dir=self._folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, self._path(design.id))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def add(self, design: Design) -> None:
        with self._lock:
            if self._path(design.id).exists():
                raise ValueError(f"Design '{design.id}' already exists.")
            self._write(design)

    def get(self, design_id: UUID) -> Design:
        with self._lock:
            path = self._path(design_id)
            if not path.exists():
                raise DesignNotFound(design_id)
            return self._read(path)

    def list(self) -> list[Design]:
        with self._lock:
            return [self._read(p) for p in sorted(self._folder.glob("*.json"))]

    def replace(self, design: Design, expected_version: int) -> None:
        with self._lock:
            path = self._path(design.id)
            if not path.exists():
                raise DesignNotFound(design.id)
            current = self._read(path).version
            if current != expected_version:
                raise VersionConflict(design.id, expected_version, current)
            self._write(design)
