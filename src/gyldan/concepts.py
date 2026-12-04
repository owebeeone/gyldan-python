"""Class declarations for the schema applied by ObjectHandle.define."""

from dataclasses import dataclass
from inspect import get_annotations
from types import UnionType
from typing import Union, get_args, get_origin, get_type_hints

from gyldan_core import (
    ROOT_CONCEPT_ID,
    ROOT_PROPERTY_CONCEPT_ID,
    NotAcceptable,
    NotThere,
    QueryKey,
)
from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V

from ._concept_definitions import ConceptDefinition, PropertyDefinition
from .generation import _identifier

_DECLARATION = "__gyldan_declaration__"
_SCALARS = {str: T.STRING, bytes: T.BYTES, int: T.BIGINT, float: T.NUMBER, bool: T.BOOLEAN}
_ENTRY_TYPE_FIELDS = {"list": "element_type", "map": "value_type"}


@dataclass(frozen=True)
class _PropertyOptions:
    required: bool
    validator: object


def concept_property(*, required=False, validator=None):
    """Declare options for an annotated property of a concept."""
    if type(required) is not bool:
        raise NotAcceptable("invalid_definition", "required must be a bool")
    return _PropertyOptions(required, validator)


def _declaration_only(cls, *args, **kwargs):
    raise TypeError(
        f"{cls.__name__} is a concept declaration. Create instances through ObjectHandle."
    )


def concept(declaration=None, *, name=None, parents=()):
    """Mark a schema declaration. Named parents can refer to installed concepts."""
    if isinstance(parents, str):
        raise TypeError("parents must be a sequence of concept names")
    parents = tuple(parents)

    def decorate(cls):
        if not isinstance(cls, type):
            raise NotAcceptable("not_python_class")
        concept_name = _identifier(
            cls.__name__ if name is None else name, "concept name"
        )
        for parent in parents:
            _identifier(parent, "parent concept name")
        setattr(cls, _DECLARATION, (concept_name, parents))
        cls.__new__ = staticmethod(_declaration_only)
        return cls

    return decorate if declaration is None else decorate(declaration)


def is_declaration(cls):
    return isinstance(cls, type) and _DECLARATION in vars(cls)


def _validator_document(validator):
    from gyldan_core.validation import Rule

    try:
        if isinstance(validator, str):
            validator = Rule.from_json(validator)
        if isinstance(validator, Rule) and not validator.fields():
            return validator.to_json()
    except ValueError as error:
        raise NotAcceptable("invalid_validator") from error
    raise NotAcceptable("invalid_validator", "expected a property rule or its JSON")


def _property_definition(field, annotation, options, declaration, name):
    _identifier(field, "property name")
    if get_origin(annotation) in {Union, UnionType}:
        arguments = get_args(annotation)
        if len(arguments) == 2 and type(None) in arguments:
            annotation = next(
                argument for argument in arguments if argument is not type(None)
            )

    shape = ""
    origin = get_origin(annotation)
    if origin is list:
        arguments = get_args(annotation)
        if len(arguments) != 1:
            raise NotAcceptable("unsupported_annotation", field)
        shape = "list"
        annotation = arguments[0]
    elif origin is dict:
        arguments = get_args(annotation)
        if len(arguments) != 2:
            raise NotAcceptable("unsupported_annotation", field)
        key, annotation = arguments
        if key is not QueryKey:
            raise NotAcceptable(
                "unsupported_annotation", f"{field}: use QueryKey for map keys"
            )
        shape = "map"

    target = ""
    if is_declaration(annotation):
        kind = T.CONCEPT_INSTANCE
        target = (
            name if annotation is declaration else vars(annotation)[_DECLARATION][0]
        )
    else:
        kind = _SCALARS.get(annotation) if isinstance(annotation, type) else None
        if kind is None:
            raise NotAcceptable("unsupported_annotation", field)

    validator = ""
    if options.validator is not None:
        validator = _validator_document(options.validator)
    return PropertyDefinition(
        name=field,
        property_type=kind.value,
        required=options.required,
        shape=shape,
        target_concept=target,
        validator=validator,
    )


def definition_from_class(declaration, *, name=None):
    declared_name, named_parents = vars(declaration)[_DECLARATION]
    name = declared_name if name is None else _identifier(name, "concept name")
    parents = list(named_parents)
    for base in declaration.__bases__:
        if base is object:
            continue
        if not is_declaration(base):
            raise NotAcceptable("not_concept_declaration", base.__name__)
        parents.append(vars(base)[_DECLARATION][0])

    local = {base.__name__: base for base in reversed(declaration.__mro__)}
    local.update(vars(declaration))
    try:
        hints = get_type_hints(declaration, localns=local)
    except (NameError, TypeError) as error:
        raise NotAcceptable("unresolved_declaration_annotation", name) from error
    fields = get_annotations(declaration)
    for field, value in vars(declaration).items():
        if isinstance(value, _PropertyOptions) and field not in fields:
            raise NotAcceptable("missing_property_annotation", field)
    properties = []
    for field in fields:
        options = vars(declaration).get(field, _PropertyOptions(False, None))
        if not isinstance(options, _PropertyOptions):
            raise NotAcceptable("invalid_property_declaration", field)
        properties.append(
            _property_definition(field, hints[field], options, declaration, name)
        )
    return ConceptDefinition(
        name=name,
        parents=tuple(dict.fromkeys(parents)),
        properties=tuple(properties),
    )


@dataclass(frozen=True)
class _FieldChange:
    property: PropertyDefinition
    current: object
    check_values: bool
    replace_validator: bool


def _field_changes(definition, own, references):
    changes = []
    for field in definition.properties:
        current = own.get(field.name)
        if current is None:
            changes.append(_FieldChange(field, None, True, bool(field.validator)))
            continue
        shape = current.get_property_or("shape")
        previous_shape = None if shape is None else shape.value
        compatible_shapes = {field.shape} if field.shape else {None, "scalar", "reference"}
        if previous_shape not in compatible_shapes:
            raise NotAcceptable("declaration_shape_mismatch", field.name)
        target = current.get_property_or("target_concept")
        previous_target = None if target is None else target.value
        previous_type = current.get_property("property_type").value
        if field.shape and previous_type == T.UNKNOWN.value:
            entry_type = current.get_property_or(_ENTRY_TYPE_FIELDS[field.shape])
            if entry_type is not None:
                previous_type = entry_type.value
        check_values = (
            previous_type != field.property_type
            or previous_target != references.get(field.target_concept)
        )
        replace_validator = False
        if field.validator:
            current_validator = current.get_property_or("validator")
            replace_validator = (
                current_validator is None
                or _validator_document(current_validator.value) != field.validator
            )
        if check_values or replace_validator:
            changes.append(
                _FieldChange(field, current, check_values, replace_validator)
            )
    return changes


def _validate_type_changes(backend, identity, changes, references):
    fields = [change.property for change in changes if change.check_values]
    if not fields:
        return

    def check(field, value):
        if value is None:
            return
        if value.property_type.value != field.property_type:
            raise NotAcceptable("incompatible_existing_property_value", field.name)
        target = references.get(field.target_concept)
        if target is not None and value.value is not None:
            actual = backend.get_instance(value.value).get_concept_id()
            if not backend.concept_is_a(actual, target):
                raise NotAcceptable("incompatible_existing_property_value", field.name)

    for change in changes:
        if change.current is not None and change.check_values:
            check(change.property, change.current.get_property_or("default"))
    for record in backend.instances_of(identity):
        for field in fields:
            check(field, record.get_property_or(field.name))
            for key in record.get_property_keys(field.name):
                check(field, record.get_keyed_property(field.name, key.value))


def _attach_property(handle, concept_record, change, metadata_names, references):
    field, current = change.property, change.current
    values = {}
    if current is not None:
        for name in metadata_names:
            value = current.get_property_or(name)
            if value is not None:
                values[name, None] = value
            for key in current.get_property_keys(name):
                values[name, key.value] = current.get_keyed_property(name, key.value)
    else:
        values["name", None] = V(field.name, T.STRING)
        values["required", None] = V(field.required, T.BOOLEAN)

    if change.check_values:
        values["property_type", None] = V(field.property_type, T.STRING)
        if field.target_concept:
            values["target_concept", None] = V(
                references[field.target_concept], T.CONCEPT_INSTANCE
            )
        else:
            values.pop(("target_concept", None), None)
        if field.shape:
            values["shape", None] = V(field.shape, T.STRING)
            values.pop((_ENTRY_TYPE_FIELDS[field.shape], None), None)
        elif ("shape", None) in values:
            values["shape", None] = V(
                "reference" if field.target_concept else "scalar", T.STRING
            )
    if change.replace_validator:
        values["validator", None] = V(field.validator, T.STRING)

    # A definition can be shared with another concept. Relink this concept's own
    # field to a replacement so the other concept and existing records stay intact.
    property_record = handle._build_instance(
        ROOT_PROPERTY_CONCEPT_ID,
        "",
        [(name, key, value) for (name, key), value in values.items()],
    )
    concept_record.properties[field.name] = property_record


def apply_definition(handle, definition):
    tx = handle._transaction
    backend = handle._backend
    tx._flush()
    try:
        stored = backend.get_concept(definition.name)
    except NotThere:
        stored = None
    identity = None if stored is None else stored.get_instance_id()
    if identity in {ROOT_CONCEPT_ID, ROOT_PROPERTY_CONCEPT_ID}:
        raise NotAcceptable("protected_concept", definition.name)

    parents = {
        backend.get_concept(name).get_instance_id() for name in definition.parents
    }
    references = {definition.name: identity}
    for field in definition.properties:
        target = field.target_concept
        if target and target not in references:
            references[target] = backend.get_concept(target).get_instance_id()

    own = {} if stored is None else stored.get_own_property_definitions()
    desired = {field.name for field in definition.properties}
    if stored is not None:
        if not parents.issubset(
            key.value for key in stored.get_property_keys("extends")
        ):
            raise NotAcceptable("declaration_parent_mismatch", definition.name)
        inherited = stored.get_property_definitions().keys() - own.keys()
        if inherited & desired:
            raise NotAcceptable(
                "inherited_property_declaration", min(inherited & desired)
            )
    removed = own.keys() - desired
    changes = _field_changes(definition, own, references)
    if stored is not None:
        if not removed and not changes:
            return handle.get(identity)
        _validate_type_changes(backend, identity, changes, references)

    metadata_names = ()
    if any(change.current is not None for change in changes):
        metadata_names = backend.get_instance(
            ROOT_PROPERTY_CONCEPT_ID
        ).get_property_definitions()

    try:
        if stored is None:
            result = handle.create("concept", name=definition.name)
            references[definition.name] = result._state.identity
            for parent in sorted(parents):
                result.extends[parent] = handle.get(parent)
        else:
            result = handle.get(identity)
        for name in sorted(removed):
            del result.properties[name]
        for change in changes:
            _attach_property(handle, result, change, metadata_names, references)
        tx._flush()
    except BaseException as error:
        tx._rollback_only = error
        raise
    return result
