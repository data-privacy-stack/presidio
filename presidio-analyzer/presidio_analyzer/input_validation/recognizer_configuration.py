"""Registry entry settings derived from each recognizer's constructor.

A registry entry for a recognizer can set every keyword parameter of the
recognizer's constructor, and of the parent constructors it passes ``**kwargs``
on to. Each setting is validated with its parameter's type annotation, as far as
YAML can express the type, so adding a parameter to a recognizer's constructor
makes it a setting with no change to the configuration layer. Registry keys,
such as ``name`` and ``supported_languages``, keep their own validation.
"""

import collections.abc
import inspect
import logging
import types
import typing
import warnings
from difflib import get_close_matches
from enum import Enum
from typing import (
    Annotated,
    Any,
    ClassVar,
    Dict,
    FrozenSet,
    Iterator,
    List,
    Literal,
    Mapping,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from presidio_analyzer import PatternRecognizer
from presidio_analyzer._model_options import REMOTE_CODE_OPTION, TYPO_CUTOFF
from presidio_analyzer.chunkers import BaseTextChunker

from .yaml_recognizer_models import (
    BaseRecognizerConfig,
    CustomRecognizerConfig,
    PredefinedRecognizerConfig,
    TextChunkerConfig,
    _reject_keys_that_are_not_text,
)

logger = logging.getLogger("presidio-analyzer")

# A predefined entry can't set these, so its model leaves them out: the
# registry rejects them on an entry marked as predefined.
_CUSTOM_ONLY_KEYS = frozenset({"patterns", "deny_list"})
_ENTITY_KEYS = ("supported_entity", "supported_entities")

_KEYWORD_KINDS = (
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
    inspect.Parameter.KEYWORD_ONLY,
)
_SEQUENCES = (
    list,
    collections.abc.Sequence,
    collections.abc.MutableSequence,
    collections.abc.Collection,
    collections.abc.Iterable,
)
_SETS = (set, collections.abc.Set, collections.abc.MutableSet)
_MAPPINGS = (dict, collections.abc.Mapping, collections.abc.MutableMapping)
_SCALARS = (str, int, float, bool, type(None), list, dict, tuple, set, frozenset)

# Where each model is cached on its recognizer class, so it lives and goes away
# with the class.
_MODELS_ATTRIBUTE = "_derived_config_models"

_STUB_CODE = (lambda: None).__code__


def constructor_parameters(recognizer_cls: type) -> Dict[str, inspect.Parameter]:
    """Return the keyword parameters that a registry entry can set on a class.

    These are the parameters of the class's constructor and of the parent
    constructors that it passes ``**kwargs`` on to, up to the first one that
    takes no ``**kwargs`` or whose class sets ``CONFIG_PASS_THROUGH``. A
    parameter that several of them declare counts as declared by the one
    closest to the class. A parameter whose name pydantic reserves, such as
    ``model_config`` or one that starts with an underscore, isn't a setting.
    Annotations are resolved, keeping ``Annotated`` metadata.

    :param recognizer_cls: The recognizer class.
    :return: The parameters, by name.
    """
    parameters = {}
    for _, init, signature in _constructor_chain(recognizer_cls):
        hints = _type_hints(init)
        for name, parameter in signature.parameters.items():
            if name == "self" or name in parameters or not _can_be_a_field(name):
                continue
            if parameter.kind in _KEYWORD_KINDS:
                parameters[name] = parameter.replace(
                    annotation=hints.get(name, parameter.annotation)
                )
    return parameters


def nullable_settings(recognizer_cls: type) -> Set[str]:
    """Return the settings of a class that an entry can set to null.

    They're the constructor parameters (see :func:`constructor_parameters`)
    that accept None. A null for another setting keeps the constructor default.

    :param recognizer_cls: The recognizer class.
    :return: The names of the settings.
    """
    return {
        name
        for name, parameter in constructor_parameters(recognizer_cls).items()
        if _accepts_none(parameter)
    }


def chunker_settings(recognizer_cls: type) -> Set[str]:
    """Return the settings of a class that take a text chunker's settings.

    They're the constructor parameters (see :func:`constructor_parameters`)
    annotated with a text chunker class, or an optional one, which an entry
    configures with the chunker's settings. ``text_chunker`` is one as well,
    as before, unless its annotation says otherwise.

    :param recognizer_cls: The recognizer class.
    :return: The names of the settings.
    """
    parameters = constructor_parameters(recognizer_cls)
    names = {
        name
        for name, parameter in parameters.items()
        if _takes_chunker(parameter.annotation)
    }
    text_chunker = parameters.get("text_chunker")
    if text_chunker is None or _yaml_type(text_chunker.annotation, False) in (
        Any,
        Optional[Any],
    ):
        names.add("text_chunker")
    return names


def derive_config_model(recognizer_cls: type) -> Type[PredefinedRecognizerConfig]:
    """Return the model that validates the predefined entries of a recognizer.

    Besides the registry keys, its fields are the recognizer's constructor
    parameters (see :func:`constructor_parameters`) other than ``patterns``
    and ``deny_list``, which only a custom entry can set. Each field has the
    parameter's default and the type of its annotation, with ``Any`` for the
    parts YAML can't express, such as a class built in Python; a text chunker is
    configured with its settings. A parameter that defaults to None also
    accepts None. The recognizer's ``CONFIG_MODEL`` validators apply as well.
    The model is built once per class.

    :param recognizer_cls: The recognizer class.
    :return: A subclass of PredefinedRecognizerConfig for the class.
    :raises TypeError: If the class's CONFIG_MODEL isn't a pydantic model
        with validators only.
    """
    return _cached_model(recognizer_cls, PredefinedRecognizerConfig)


def custom_config_model() -> Type[CustomRecognizerConfig]:
    """Return the model that validates custom entries.

    A custom entry builds a PatternRecognizer, so its settings are that
    constructor's parameters, as for :func:`derive_config_model`.

    :return: A subclass of CustomRecognizerConfig.
    """
    return _cached_model(PatternRecognizer, CustomRecognizerConfig)


def validate_recognizer_entry(
    model: Type[BaseRecognizerConfig],
    entry: Mapping[str, Any],
    strict: bool,
    reject_set_unknown_keys: bool = False,
) -> BaseRecognizerConfig:
    """Validate a registry entry with the model derived for its recognizer.

    A key that is neither a registry key nor a setting is rejected when the
    registry is strict. Otherwise it's ignored with a warning, or, if the
    recognizer passes such keys to its constructor (``CONFIG_PASS_THROUGH``),
    kept unless it's null. A null setting whose parameter doesn't accept None
    keeps the constructor default, as before; a null one that accepts None is
    passed on as None. An enabled entry has to set the settings, and the
    entity, that the recognizer's own constructor requires. An enabled entry
    with an empty name is reported as a recognizer that can't be told apart
    (see ``recognizer_identity``): a strict registry rejects it, and otherwise
    a warning names the problem. Messages name keys, never their values.

    :param model: The model of the entry's recognizer, from
        :func:`derive_config_model` or :func:`custom_config_model`.
    :param entry: The entry as configured, with its type.
    :param strict: Whether the registry rejects unknown keys, and entries with
        an empty name.
    :param reject_set_unknown_keys: Whether to reject an enabled entry's unknown
        keys that aren't null, unless the recognizer passes them through, as
        its constructor did when they reached it.
    :return: The validated entry.
    :raises ValueError: If a key isn't text, if a strict registry's entry has
        an unknown key or an empty name, or if the entry isn't valid for its
        model.
    """
    _reject_keys_that_are_not_text(entry)
    entry = dict(entry)
    unknown = sorted(set(entry) - set(model.model_fields))
    if unknown and strict:
        raise ValueError(_unknown_keys_message(model, entry, unknown))
    passes_through = model.model_config.get("extra") == "allow"
    if unknown and reject_set_unknown_keys and not passes_through and _enabled(entry):
        set_keys = [key for key in unknown if entry[key] is not None]
        if set_keys:
            raise ValueError(_unknown_keys_message(model, entry, set_keys))
    if unknown and not passes_through:
        message = (
            f"{_unknown_keys_message(model, entry, unknown)} These keys are "
            "ignored. Unknown keys will be rejected in the next major release; "
            "set strict: true in the registry configuration to reject them now."
        )
        warnings.warn(message, DeprecationWarning, stacklevel=2)
        logger.warning(message)
    # A pass-through constructor gets the unknown keys, as before, except null ones.
    for key in unknown:
        if not passes_through or entry[key] is None:
            del entry[key]

    name = entry.get("name")
    if isinstance(name, str) and not name.strip() and _enabled(entry):
        # Imported here: recognizer_identity builds on this module.
        from .recognizer_identity import report_identity_problems

        report_identity_problems(
            [f"An entry of {model.recognizer_class.__name__} has an empty name."],
            strict,
        )

    parameters = model.recognizer_parameters
    for name, parameter in parameters.items():
        if name in entry and entry[name] is None and not _accepts_none(parameter):
            del entry[name]

    return model.model_validate(entry)


def _enabled(entry: Mapping[str, Any]) -> bool:
    """Return whether an entry as configured is enabled, as its model reads it.

    A value the model rejects counts as enabled; the model reports it.
    """
    try:
        return TypeAdapter(bool).validate_python(entry.get("enabled", True))
    except ValidationError:
        return True


def _cached_model(
    recognizer_cls: type, base: Type[BaseRecognizerConfig]
) -> Type[BaseRecognizerConfig]:
    """Return the model for the class and base, deriving it the first time."""
    models = recognizer_cls.__dict__.get(_MODELS_ATTRIBUTE)
    if models is None:
        models = {}
        setattr(recognizer_cls, _MODELS_ATTRIBUTE, models)
    if base not in models:
        models[base] = _derive_model(recognizer_cls, base)
    return models[base]


def _derive_model(
    recognizer_cls: type, base: Type[BaseRecognizerConfig]
) -> Type[BaseRecognizerConfig]:
    """Build the model of a recognizer's entries on a registry-key model."""
    rules = recognizer_cls.CONFIG_MODEL
    if rules is not None and not (
        isinstance(rules, type) and issubclass(rules, BaseModel)
    ):
        raise TypeError(
            f"{recognizer_cls.__name__}.CONFIG_MODEL must be a pydantic model class."
        )
    if rules is not None and rules.model_fields:
        raise TypeError(
            f"{recognizer_cls.__name__}.CONFIG_MODEL declares fields "
            f"{sorted(rules.model_fields)}. It holds validators only: the "
            "settings and their types come from the constructor."
        )

    excluded = set(base.model_fields)
    if base is PredefinedRecognizerConfig:
        excluded |= _CUSTOM_ONLY_KEYS
    parameters = {
        name: parameter
        for name, parameter in constructor_parameters(recognizer_cls).items()
        if name not in excluded
    }
    annotations: Dict[str, Any] = {
        "recognizer_class": ClassVar[type],
        "recognizer_parameters": ClassVar[Mapping[str, inspect.Parameter]],
    }
    namespace: Dict[str, Any] = {
        "__module__": __name__,
        "__doc__": f"Registry entry of {recognizer_cls.__name__}.",
        "recognizer_class": recognizer_cls,
        "recognizer_parameters": types.MappingProxyType(parameters),
        # Keys the constructor takes in **kwargs stay on the entry.
        "model_config": ConfigDict(
            extra="allow" if _passes_unknown_keys(recognizer_cls) else "forbid"
        ),
        # The model is built at run time, so pickle can't find it by name.
        "__reduce__": _reduce_entry,
        "validate_required_settings": model_validator(mode="after")(
            _check_required_settings
        ),
    }
    for name, parameter in parameters.items():
        field_type = _yaml_type(
            parameter.annotation, _takes_chunker(parameter.annotation)
        )
        if parameter.annotation is type(None):
            # A class from an optional dependency that isn't installed is None,
            # so Optional[TheClass] resolves to NoneType.
            field_type = Any
        if name == REMOTE_CODE_OPTION:
            # Only a YAML boolean lets a model repository run code, whatever
            # the annotation (see _model_options).
            field_type = StrictBool
        if _accepts_none(parameter):
            field_type = Optional[field_type]
        annotations[name] = field_type
        namespace[name] = _yaml_default(parameter, field_type)
    if base is PredefinedRecognizerConfig:
        # An entry that selects its class with class_name may leave its name
        # out, and the registry derives one (see recognizer_identity). A name
        # that is set has to be text, as before: the None default only marks
        # an entry without one, and isn't validated. A dump leaves it out (see
        # PredefinedRecognizerConfig), so validating the dump derives it again.
        annotations["name"] = str
        namespace["name"] = Field(
            default=None, description="Instance name for the recognizer"
        )
    namespace["__annotations__"] = annotations

    bases = (base,) if rules is None else (base, rules)
    return types.new_class(
        f"{recognizer_cls.__name__}Config",
        bases,
        exec_body=lambda class_namespace: class_namespace.update(namespace),
    )


def _reduce_entry(entry: BaseRecognizerConfig) -> Tuple[Any, ...]:
    """Pickle an entry of a derived model by its recognizer class.

    A custom entry's model needs no class: it's always PatternRecognizer's.
    """
    model = type(entry)
    recognizer_cls = (
        None if issubclass(model, CustomRecognizerConfig) else model.recognizer_class
    )
    return (_restore_entry, (recognizer_cls, entry.__getstate__()))


def _restore_entry(
    recognizer_cls: Optional[type], state: Dict[str, Any]
) -> BaseRecognizerConfig:
    """Rebuild a pickled entry with the model derived for its recognizer."""
    if recognizer_cls is None:
        model = custom_config_model()
    else:
        model = derive_config_model(recognizer_cls)
    entry = model.__new__(model)
    entry.__setstate__(state)
    return entry


def _check_required_settings(entry: BaseRecognizerConfig) -> BaseRecognizerConfig:
    """Reject an enabled entry that doesn't set what its recognizer requires.

    That's the settings and the entity without a default in the nearest
    constructor. A parent's parameter isn't checked: the constructor that
    passes ``**kwargs`` on to the parent may set it. Other registry keys are
    checked when the recognizer is built: the registry passes the name and
    language, and context can come with each language.
    """
    model = type(entry)
    nearest = next(_constructor_chain(model.recognizer_class), None)
    parameters = {} if nearest is None else nearest[2].parameters
    missing = [
        name
        for name, parameter in parameters.items()
        if (name in model.recognizer_parameters or name in _ENTITY_KEYS)
        and parameter.kind in _KEYWORD_KINDS
        and parameter.default is inspect.Parameter.empty
        and not _sets(entry, name, parameters)
    ]
    if entry.enabled and missing:
        recognizer = model.recognizer_class.__name__
        raise ValueError(
            f"{_entry_subject(model, {'name': entry.name})} doesn't set {missing}, "
            f"which {recognizer} requires."
        )
    return entry


def _sets(
    entry: BaseRecognizerConfig, name: str, parameters: Mapping[str, Any]
) -> bool:
    """Return True if a validated entry sets a required key of a constructor.

    The registry turns a non-empty supported_entities into supported_entity
    only for a constructor that takes the singular key and not the plural one.
    A null that the parameter doesn't accept leaves it unset.
    """
    if name == "supported_entity":
        plural_converts = "supported_entities" not in parameters
        return entry.supported_entity is not None or (
            plural_converts and bool(entry.supported_entities)
        )
    if name == "supported_entities":
        return entry.supported_entities is not None
    return name in entry.model_fields_set and (
        getattr(entry, name) is not None
        or _accepts_none(type(entry).recognizer_parameters[name])
    )


def _constructor_chain(
    recognizer_cls: type,
) -> Iterator[Tuple[type, Any, inspect.Signature]]:
    """Yield each class whose constructor parameters are settings of the class.

    With the class come its ``__init__`` and the signature of ``__init__``.
    """
    for klass in recognizer_cls.__mro__:
        init = klass.__dict__.get("__init__")
        if init is None:
            continue
        try:
            signature = inspect.signature(init)
        except (TypeError, ValueError):
            return
        yield klass, init, signature
        forwards = any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            for parameter in signature.parameters.values()
        )
        if not forwards or klass.__dict__.get("CONFIG_PASS_THROUGH"):
            return


def _passes_unknown_keys(recognizer_cls: type) -> bool:
    """Return True if unknown keys can reach a constructor that takes them."""
    return any(
        klass.__dict__.get("CONFIG_PASS_THROUGH")
        for klass, _, _ in _constructor_chain(recognizer_cls)
    )


def _type_hints(init: Any) -> Dict[str, Any]:
    """Return the annotations of a constructor that can be resolved.

    An annotation can name something that is only imported for type checkers.
    Then the others are resolved one by one, so they keep their types.
    """
    try:
        return typing.get_type_hints(init, include_extras=True)
    except (NameError, TypeError, AttributeError):
        pass
    hints = {}
    for name, annotation in getattr(init, "__annotations__", {}).items():
        # A function with the constructor's globals and this annotation only.
        stub = types.FunctionType(_STUB_CODE, getattr(init, "__globals__", {}))
        stub.__annotations__ = {name: annotation}
        try:
            hints.update(typing.get_type_hints(stub, include_extras=True))
        except (NameError, TypeError, AttributeError):
            continue
    return hints


def _yaml_default(parameter: inspect.Parameter, field_type: Any) -> Any:
    """Return a parameter's default as a value of its field's type.

    For example, regex flags become an int and a tuple becomes a list, as YAML
    would write them. A default that doesn't fit the type is kept as it is. A
    parameter without a default gets None: whether an entry sets it is checked
    separately, so that a disabled entry may leave it out.
    """
    if parameter.default is inspect.Parameter.empty:
        return None
    try:
        return TypeAdapter(field_type).validate_python(parameter.default)
    except ValidationError:
        return parameter.default


def _can_be_a_field(name: str) -> bool:
    """Return False for a name that pydantic reserves on an entry model.

    pydantic keeps names that start with an underscore private, and a field
    can't shadow an attribute of the model, such as model_config.
    """
    return not name.startswith("_") and not hasattr(BaseRecognizerConfig, name)


def _takes_chunker(annotation: Any) -> bool:
    """Return True if the registry builds a text chunker for an annotation.

    It does for a text chunker class, and for a union with one whose other
    alternatives can't be a mapping, such as an optional chunker or a chunker
    or a name: a mapping can then only be the chunker's settings. A container
    of chunkers, or a union with a mapping, takes its YAML value.
    """
    if isinstance(annotation, type):
        return issubclass(annotation, BaseTextChunker)
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is Annotated:
        return _takes_chunker(args[0])
    if origin in (Union, types.UnionType):
        return any(_takes_chunker(arg) for arg in args) and not any(
            _takes_mapping(arg) for arg in args
        )
    return False


def _takes_mapping(annotation: Any) -> bool:
    """Return True if a YAML mapping can be a value of the annotation.

    A text chunker class doesn't count: its settings are what's asked about.
    """
    if isinstance(annotation, type):
        if issubclass(annotation, BaseTextChunker) or issubclass(annotation, Enum):
            return False
        return annotation is dict or annotation not in _SCALARS
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is Annotated:
        return _takes_mapping(args[0])
    if origin in (Union, types.UnionType):
        return any(_takes_mapping(arg) for arg in args)
    if origin is Literal or origin in (*_SEQUENCES, *_SETS, frozenset, tuple):
        return False
    return True


def _accepts_none(parameter: inspect.Parameter) -> bool:
    """Return True if None is a valid value of the parameter.

    It is when the parameter defaults to None, isn't annotated, or has an
    annotation that allows None.
    """
    return parameter.default is None or _annotation_accepts_none(parameter.annotation)


def _annotation_accepts_none(annotation: Any) -> bool:
    """Return True if an annotation allows None, also inside a union."""
    origin = typing.get_origin(annotation)
    if origin is Annotated:
        return _annotation_accepts_none(typing.get_args(annotation)[0])
    if isinstance(annotation, str) or annotation in (
        inspect.Parameter.empty,
        Any,
        None,
        type(None),
    ):
        return True
    if origin is Literal:
        return None in typing.get_args(annotation)
    if origin in (Union, types.UnionType):
        return any(_annotation_accepts_none(arg) for arg in typing.get_args(annotation))
    return False


def _yaml_type(annotation: Any, chunker: bool) -> Any:
    """Return the type that validates a YAML value for a parameter annotation.

    The parts of the annotation that YAML can't express, such as a class built
    in Python, become Any. Where ``chunker`` is True (see _takes_chunker), a
    text chunker is configured with its settings, which the registry turns
    into a chunker; elsewhere, such as inside a container, it's Any.
    ``Annotated`` metadata, such as the strictness of pydantic's StrictBool, is
    kept.
    """
    if (
        annotation is inspect.Parameter.empty
        or annotation is Any
        or isinstance(annotation, str)
    ):
        return Any
    if isinstance(annotation, type):
        if annotation in _SCALARS or issubclass(annotation, Enum):
            return annotation
        if issubclass(annotation, BaseTextChunker) and chunker:
            return TextChunkerConfig
        return Any
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is Annotated:
        return Annotated[(_yaml_type(args[0], chunker), *annotation.__metadata__)]
    if origin is Literal:
        return annotation
    if origin in (Union, types.UnionType):
        return Union[tuple(_yaml_type(arg, chunker) for arg in args)]
    if origin in _SEQUENCES:
        return List[_yaml_type(args[0], False)] if args else list
    if origin is frozenset:
        return FrozenSet[_yaml_type(args[0], False)] if args else frozenset
    if origin in _SETS:
        return Set[_yaml_type(args[0], False)] if args else set
    if origin in _MAPPINGS:
        if len(args) == 2:
            return Dict[_yaml_type(args[0], False), _yaml_type(args[1], False)]
        return dict
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return Tuple[_yaml_type(args[0], False), ...]
        return Tuple[tuple(_yaml_type(arg, False) for arg in args)] if args else tuple
    return Any


def _entry_subject(model: Type[BaseRecognizerConfig], entry: Mapping[Any, Any]) -> str:
    """Name an entry in a message, by its name only if that's text.

    The name isn't validated yet, and a mistaken one may hold anything.
    """
    recognizer = model.recognizer_class.__name__
    name = entry.get("name")
    if isinstance(name, str):
        return f"{recognizer} entry '{name}'"
    return f"A {recognizer} entry"


def _unknown_keys_message(
    model: Type[BaseRecognizerConfig], entry: Mapping[str, Any], unknown: List[Any]
) -> str:
    """Name the unknown keys, likely typos and the accepted keys, not values."""
    accepted = sorted(model.model_fields)
    message = f"{_entry_subject(model, entry)} doesn't take {unknown}."
    for key in unknown:
        match = get_close_matches(str(key), accepted, n=1, cutoff=TYPO_CUTOFF)
        if match:
            message += f" Did you mean '{match[0]}' instead of '{key}'?"
    return f"{message} Accepted keys: {accepted}."
