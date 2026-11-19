"""The pure object facade; importing it does not require a native backend."""

from gyldan_core import HandleEnum, QueryKey

from .concepts import concept, concept_property
from .keys import KeyMap
from .logging import disable_logging, enable_logging, enable_logging_in, set_log_level
from .objects import ObjectHandle, Transaction, current, instance_id
from .query import query

__all__ = [
    "HandleEnum",
    "KeyMap",
    "ObjectHandle",
    "QueryKey",
    "Transaction",
    "concept",
    "concept_property",
    "current",
    "disable_logging",
    "enable_logging",
    "enable_logging_in",
    "instance_id",
    "query",
    "set_log_level",
]
