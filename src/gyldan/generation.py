"""Schema facts and YIDL factories, adapted from the probe harvester/cache."""

import ast
import keyword
import unicodedata
import weakref
from dataclasses import dataclass
from types import MappingProxyType

from gyldan_core import NotAcceptable
from gyldan_core import PropertyType as T

from . import _generated

_FACTORIES = weakref.WeakKeyDictionary()
_RESERVED = {"where", "first", "_state", "_current", "_gyld_facts", "_property"}


def _identifier(value, label):
    if (
        not isinstance(value, str)
        or not value.isidentifier()
        or keyword.iskeyword(value)
        or unicodedata.normalize("NFKC", value) != value
        or value.startswith("__")
        or value in _RESERVED
    ):
        raise NotAcceptable(
            "invalid_python_name",
            f"{label}: {value!r} is not an available Python identifier",
        )
    return value


@dataclass(frozen=True)
class PropertyFacts:
    attribute: str
    storage_name: str
    property_type: T
    shape: str
    target_concept: str | None


@dataclass(frozen=True)
class ClassFacts:
    owner: object
    concept_id: str
    properties: object
    ancestry: frozenset[str]
    signature: tuple

    def handle(self):
        result = self.owner()
        if result is None:
            raise NotAcceptable("expired_object_handle")
        return result


def class_facts(cls):
    return cls.__dict__.get("_gyld_facts") if isinstance(cls, type) else None


def property_facts(descriptor, graph):
    result = {}
    for prop in sorted(descriptor.properties, key=lambda p: p.name):
        metadata = dict(prop.metadata)
        name = _identifier(
            metadata["python_name"].value if "python_name" in metadata else prop.name,
            f"property {prop.name}",
        )
        if name in result:
            raise NotAcceptable(
                "duplicate_python_name",
                f"property {prop.name}: duplicate attribute {name}",
            )
        kind = prop.property_type
        shape = (
            metadata["shape"].value
            if "shape" in metadata
            else ("reference" if kind is T.CONCEPT_INSTANCE else "scalar")
        )
        if shape not in {"scalar", "reference", "list", "map"}:
            raise NotAcceptable(
                "invalid_shape", f"property {prop.name}: unsupported shape {shape}"
            )
        if (
            shape == "reference"
            and kind is not T.CONCEPT_INSTANCE
            or shape == "scalar"
            and kind is T.CONCEPT_INSTANCE
        ):
            raise NotAcceptable(
                "invalid_shape", f"property {prop.name}: shape and type disagree"
            )
        if kind is T.UNKNOWN and shape in {"list", "map"}:
            field = "element_type" if shape == "list" else "value_type"
            try:
                kind = T(metadata[field].value)
            except (KeyError, ValueError) as error:
                raise NotAcceptable(
                    "missing_entry_type", f"property {prop.name}: needs {field}"
                ) from error
            if kind is T.UNKNOWN:
                raise NotAcceptable("invalid_entry_type")
        target = metadata.get("target_concept")
        target = None if target is None else target.value
        if target is not None and target not in graph:
            raise NotAcceptable(
                "invisible_target_concept",
                f"property {prop.name}: target is unavailable",
            )
        if shape in {"list", "map"} and kind is T.CONCEPT_INSTANCE:
            shape = "reference_" + shape
        result[name] = PropertyFacts(name, prop.name, kind, shape, target)
    return MappingProxyType(result)


def signature(descriptor, props):
    return (
        _identifier(descriptor.python_name or descriptor.name, "concept name"),
        tuple(
            (
                p.attribute,
                p.storage_name,
                p.property_type.value,
                p.shape,
                p.target_concept,
            )
            for p in props.values()
        ),
        descriptor.parents,
    )


def generate_source(class_name, props):
    builder = _generated.new_builder()
    builder.add(
        _generated.ClassesCollection, _generated.ClassDefinition(class_name=class_name)
    )
    for order, prop in enumerate(props.values()):
        builder.add(
            _generated.FieldsCollection,
            _generated.FieldDefinition(
                field_name=prop.attribute,
                field_key=prop.storage_name,
                field_order=order,
            ),
        )
    tree = _generated.build_ObjectWrapper(builder.freeze()).to_executable_ast()
    return ast.unparse(tree) + "\n"


def factory(scope, key, props):
    table = _FACTORIES.setdefault(scope, {})
    if key not in table:
        source = generate_source(key[0], props)
        namespace = {"_property": property, "__name__": "gyldan.generated"}
        exec(  # noqa: S102 -- execute only the YIDL-generated AST from validated schema facts
            compile(source, "<gyldan-yidl-object>", "exec", dont_inherit=True),
            namespace,
        )
        table[key] = namespace["build_concept_class"]
    return table[key]
