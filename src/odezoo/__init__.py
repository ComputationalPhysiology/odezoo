"""odezoo: a curated registry of ODE models, fetched and verified by sha256"""

from ._version import __version__
from .api import get, model, models, search, values
from .errors import (
    FetchError,
    ModelNotFound,
    OdezooError,
    OutputExistsError,
    RegistryError,
    VersionNotFound,
)
from .schema import Composition, Model, Paper, Part, Source, Split, Version

__all__ = [
    "Composition",
    "FetchError",
    "Model",
    "ModelNotFound",
    "OdezooError",
    "OutputExistsError",
    "Paper",
    "Part",
    "RegistryError",
    "Source",
    "Split",
    "Version",
    "VersionNotFound",
    "__version__",
    "get",
    "model",
    "models",
    "search",
    "values",
]
