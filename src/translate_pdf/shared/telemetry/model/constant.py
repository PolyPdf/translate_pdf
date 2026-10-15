import tomllib
from pathlib import Path
from typing import TypedDict, cast


class ProjectMetadata(TypedDict):
    name: str
    version: str


class PyProject(TypedDict):
    project: ProjectMetadata


def _load_project_metadata() -> ProjectMetadata:
    project_path = Path(__file__).resolve().parents[5] / "pyproject.toml"
    with project_path.open("rb") as project_file:
        pyproject = cast(PyProject, tomllib.load(project_file))
    return pyproject["project"]


_project_metadata = _load_project_metadata()


class TelemetryConfig:
    SERVICE_NAME = _project_metadata["name"]
    SERVICE_VERSION = _project_metadata["version"]
