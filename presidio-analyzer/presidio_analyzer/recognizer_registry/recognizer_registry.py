import copy
import io
import logging
import warnings
from collections.abc import Collection, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import (
    Any,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Type,
    Union,
)

import regex as re
import yaml

from presidio_analyzer import EntityRecognizer, PatternRecognizer
from presidio_analyzer.file_utils import read_utf8_file
from presidio_analyzer.nlp_engine import (
    NlpEngine,
    NoOpNlpEngine,
    SpacyNlpEngine,
    StanzaNlpEngine,
    TransformersNlpEngine,
)
from presidio_analyzer.predefined_recognizers import (
    SpacyRecognizer,
    StanzaRecognizer,
    TransformersRecognizer,
)
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    PredefinedRecognizerNotFoundError,
    RecognizerConfigurationLoader,
    RecognizerListLoader,
)

logger = logging.getLogger("presidio-analyzer")


class _AddingBatch:
    """Recognizers that a registry checked together and is adding one by one.

    :param registry_id: The registry's ``id``.
    :param members: The ``id`` of each recognizer of the batch not added yet.
    :param skip_check: Whether those skip the check as they're added.
    :param strict: How strict their check is.
    """

    __slots__ = ("registry_id", "members", "skip_check", "strict", "active")

    def __init__(
        self, registry_id: int, members: Set[int], skip_check: bool, strict: bool
    ):
        self.registry_id = registry_id
        self.members = members
        self.skip_check = skip_check
        self.strict = strict
        # Cleared when the batch ends, also for a task that copied the context.
        self.active = True


# The batch being added to a registry in this thread or task, if any.
_ADDING_BATCH: ContextVar[Optional[_AddingBatch]] = ContextVar(
    "presidio_adding_batch", default=None
)


class RecognizerRegistry:
    """
    Detect, register and hold all recognizers to be used by the analyzer.

    A registry built from a configuration (for example by
    ``RecognizerRegistryProvider``), or that recognizers were added to from one
    (``add_recognizers_from_yaml``, ``add_pattern_recognizer_from_dict``), has
    ``loaded_from_configuration`` set to True. ``AnalyzerEngine`` then treats an
    empty registry as a configuration error instead of loading the predefined
    recognizers into it.

    If that configuration lists an NLP recognizer only by name
    (``- SpacyRecognizer``) and was loaded without an NLP engine,
    ``nlp_recognizer_from_engine`` maps each of its languages to the class names
    the configuration disables for that language. ``AnalyzerEngine`` then adds
    its NLP engine's recognizer for each of these languages that the engine
    supports and that has no NLP recognizer, unless the recognizer's class is
    disabled there. It adds them to its own copy of the registry, so this
    registry is not changed.

    The recognizers a registry is created with are checked, and so is each one
    added later, against the ones it holds: a deprecation warning names two
    recognizers that share a name in one language, or that run the same model
    in one language without a name of their own each (see
    ``recognizer_identity``). ``strict``, which a registry loaded from a
    configuration takes from the configuration's ``strict`` key, makes such an
    addition raise a ValueError instead.

    :param recognizers: An optional list of recognizers,
    that will be available instead of the predefined recognizers
    :param global_regex_flags: regex flags to be used in regex matching,
    including deny-lists
    :param supported_languages: List of languages supported by this registry.
    Defaults to ``["en"]``; an empty list is kept as is.

    """

    #: Set on the class so subclasses that override __init__ still have them.
    loaded_from_configuration: bool = False
    nlp_recognizer_from_engine: Optional[Dict[str, List[str]]] = None
    strict: bool = False

    def __init__(
        self,
        recognizers: Optional[Iterable[EntityRecognizer]] = None,
        global_regex_flags: Optional[int] = re.DOTALL | re.MULTILINE | re.IGNORECASE,
        supported_languages: Optional[List[str]] = None,
    ):
        if recognizers is not None and not isinstance(recognizers, Collection):
            # Read once below, so keep what a one-shot iterable holds.
            recognizers = list(recognizers)
        if recognizers:
            self.recognizers = recognizers
        else:
            self.recognizers = []
        self.global_regex_flags = global_regex_flags
        self.supported_languages = (
            supported_languages if supported_languages is not None else ["en"]
        )
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation.recognizer_identity import (
            check_recognizer_identities,
        )

        check_recognizer_identities(list(self.recognizers), strict=self.strict)

    def validate_nlp_engine_compatibility(
        self, nlp_engine: Optional[NlpEngine]
    ) -> None:
        """Validate that registered recognizers can use the selected NLP engine."""
        self._check_nlp_engine_compatibility(self.recognizers, nlp_engine)

    @staticmethod
    def _check_nlp_engine_compatibility(
        recognizers: List[EntityRecognizer], nlp_engine: Optional[NlpEngine]
    ) -> None:
        """Raise if the recognizers need an NLP engine and it's a no-op one."""
        if not isinstance(nlp_engine, NoOpNlpEngine):
            return

        nlp_recognizers = [
            rec for rec in recognizers if isinstance(rec, SpacyRecognizer)
        ]
        if nlp_recognizers:
            names = sorted({rec.__class__.__name__ for rec in nlp_recognizers})
            raise ValueError(
                "NoOpNlpEngine cannot be used with NLP engine recognizers. "
                f"Remove or disable these recognizers: {names}."
            )

    def _create_nlp_recognizer(
        self,
        nlp_engine: Optional[NlpEngine] = None,
        supported_language: Optional[str] = None,
    ) -> SpacyRecognizer:
        nlp_recognizer = self.get_nlp_recognizer(nlp_engine)

        if nlp_engine:
            return nlp_recognizer(
                supported_language=supported_language,
                supported_entities=nlp_engine.get_supported_entities(),
            )

        return nlp_recognizer(supported_language=supported_language)

    def add_nlp_recognizer(self, nlp_engine: NlpEngine) -> None:
        """
        Adding NLP recognizer in accordance with the nlp engine.

        :param nlp_engine: The NLP engine.
        :return: None
        """

        if isinstance(nlp_engine, NoOpNlpEngine):
            self.validate_nlp_engine_compatibility(nlp_engine)
            logger.info("Skipping NLP recognizer registration for no-op NLP engine.")
            return

        self._add_checked(self._nlp_recognizers(nlp_engine))

    def _nlp_recognizers(
        self, nlp_engine: Optional[NlpEngine]
    ) -> List[SpacyRecognizer]:
        """Return the NLP recognizers that add_nlp_recognizer adds for an engine."""
        if isinstance(nlp_engine, NoOpNlpEngine):
            return []
        if not nlp_engine:
            supported_languages = self.supported_languages
        else:
            supported_languages = nlp_engine.get_supported_languages()
        return [
            self._create_nlp_recognizer(
                nlp_engine=nlp_engine, supported_language=supported_language
            )
            for supported_language in supported_languages
        ]

    def load_predefined_recognizers(
        self,
        languages: Optional[List[str]] = None,
        nlp_engine: NlpEngine = None,
        countries: Optional[List[str]] = None,
    ) -> None:
        """
        Load the existing recognizers into memory.

        :param languages: List of languages for which to load recognizers
        :param nlp_engine: The NLP engine to use.
        :param countries: Optional list of country codes (case-insensitive,
            ISO 3166-1 alpha-2 — e.g. ``["us", "uk"]``).
            When provided, the loaded recognizers are limited per the
            ``country_code`` attribute on each recognizer:

            - recognizers with ``country_code is None`` (locale-agnostic
              built-ins, NER, NLP engine, third-party recognizers, and any
              custom recognizer that hasn't opted into the country tag) are
              **always loaded**;
            - recognizers with ``country_code`` set are loaded only when
              their code is in ``countries``.

            Passing an empty list (``countries=[]``) keeps only
            locale-agnostic recognizers. Passing ``None`` (the default)
            preserves the previous behavior of loading every predefined
            recognizer.
        :return: None
        :raises ValueError: If the registry is ``strict`` and a recognizer
            can't be told apart from another, or if the NLP engine can't be
            used with the recognizers. The predefined recognizers and the NLP
            recognizers :meth:`add_nlp_recognizer` adds are built and checked
            together before any is added, so the registry is then left
            unchanged. A subclass's own :meth:`add_nlp_recognizer`, or its own
            :meth:`validate_nlp_engine_compatibility` for a no-op engine, is
            called after the predefined recognizers are added, so they stay if
            it raises.
        """

        registry_configuration = {"global_regex_flags": self.global_regex_flags}
        if languages is not None:
            registry_configuration["supported_languages"] = languages
        if countries is not None:
            # Threaded through the configuration the same way as
            # ``supported_languages`` so the filter is applied inside
            # ``RecognizerListLoader.get(...)`` and behaves uniformly
            # whether driven from Python or from a YAML config file.
            registry_configuration["supported_countries"] = countries

        configuration = RecognizerConfigurationLoader.get(
            registry_configuration=registry_configuration
        )
        recognizers = list(RecognizerListLoader.get(**configuration))

        # A subclass's own NLP step runs after the predefined recognizers are
        # added; its own engine check runs only for a no-op engine.
        registry_cls = type(self)
        own_add_nlp = (
            registry_cls.add_nlp_recognizer is RecognizerRegistry.add_nlp_recognizer
        )
        own_engine_check = (
            registry_cls.validate_nlp_engine_compatibility
            is RecognizerRegistry.validate_nlp_engine_compatibility
        )
        own_nlp_step = own_add_nlp and (
            own_engine_check or not isinstance(nlp_engine, NoOpNlpEngine)
        )
        if own_nlp_step:
            if isinstance(nlp_engine, NoOpNlpEngine):
                self._check_nlp_engine_compatibility(
                    self.recognizers + recognizers, nlp_engine
                )
            recognizers += self._nlp_recognizers(nlp_engine)
        with self._checked_together(recognizers, self.strict):
            self._add_checked(recognizers)
        if not own_nlp_step:
            self.add_nlp_recognizer(nlp_engine=nlp_engine)
        elif isinstance(nlp_engine, NoOpNlpEngine):
            logger.info("Skipping NLP recognizer registration for no-op NLP engine.")

    @staticmethod
    def get_nlp_recognizer(
        nlp_engine: NlpEngine,
    ) -> Type[SpacyRecognizer]:
        """Return the recognizer leveraging the selected NLP Engine."""

        if isinstance(nlp_engine, StanzaNlpEngine):
            return StanzaRecognizer
        if isinstance(nlp_engine, TransformersNlpEngine):
            return TransformersRecognizer
        if isinstance(nlp_engine, NoOpNlpEngine):
            raise ValueError("NoOpNlpEngine does not have an NLP recognizer")
        if not nlp_engine or isinstance(nlp_engine, SpacyNlpEngine):
            return SpacyRecognizer
        else:
            logger.warning(
                "nlp engine should be either SpacyNlpEngine,"
                "StanzaNlpEngine or TransformersNlpEngine"
            )
            # Returning default
            return SpacyRecognizer

    def get_recognizers(
        self,
        language: str,
        entities: Optional[List[str]] = None,
        all_fields: bool = False,
        ad_hoc_recognizers: Optional[Sequence[EntityRecognizer]] = None,
    ) -> List[EntityRecognizer]:
        """
        Return a list of recognizers which supports the specified name and language.

        :param entities: the requested entities
        :param language: the requested language
        :param all_fields: a flag to return all fields of a requested language.
        :param ad_hoc_recognizers: Additional recognizers provided by the user
        as part of the request
        :return: A list of the recognizers which supports the supplied entities
        and language
        :raises ValueError: if language is None, entities is None when all_fields
        is False, or if no recognizers match the request at all.

        Partly unsupported requests log a warning and return the matching
        recognizers. This warn-and-ignore behavior
        is deprecated and will raise an error in a future version. Use
        AnalyzerEngine.get_supported_entities(language) to find supported entities,
        or provide matching ad-hoc recognizers.
        """
        if language is None:
            raise ValueError("No language provided")

        if entities is None and all_fields is False:
            raise ValueError("No entities provided")

        all_possible_recognizers = copy.copy(self.recognizers)
        if ad_hoc_recognizers:
            all_possible_recognizers.extend(ad_hoc_recognizers)

        # filter out unwanted recognizers
        to_return = set()
        if all_fields:
            to_return = [
                rec
                for rec in all_possible_recognizers
                if language == rec.supported_language
            ]
        else:
            for entity in entities:
                subset = [
                    rec
                    for rec in all_possible_recognizers
                    if entity in rec.supported_entities
                    and language == rec.supported_language
                ]

                if not subset:
                    logger.warning(
                        "Entity %s doesn't have the corresponding"
                        " recognizer in language : %s. Ignoring unsupported entities"
                        " is deprecated and will raise an error in a future version."
                        " Use AnalyzerEngine.get_supported_entities(language) to find"
                        " supported entities, or add a matching recognizer.",
                        entity,
                        language,
                    )
                else:
                    to_return.update(set(subset))

        logger.debug(
            "Returning a total of %s recognizers",
            str(len(to_return)),
        )

        if not to_return:
            raise ValueError("No matching recognizers were found to serve the request.")

        return list(to_return)

    def get_country_codes(self) -> List[str]:
        """Return the set of country codes currently represented in the registry.

        Aggregates the resolved country tag (via
        :meth:`EntityRecognizer.country_code`) across all loaded
        recognizers — including both class-level ``COUNTRY_CODE`` and
        per-instance ``country_code=`` constructor kwargs — and excludes
        generic / locale-agnostic ones. Useful for debugging country-
        filter behavior:

        >>> registry = RecognizerRegistry()
        >>> registry.load_predefined_recognizers()
        >>> sorted(registry.get_country_codes())  # doctest: +SKIP
        ['au', 'ca', 'de', 'es', 'fi', 'in', 'it', 'kr', 'ng', 'pl', 'se',
         'sg', 'th', 'tr', 'uk', 'us']

        :return: A sorted list of unique country codes (lowercased) seen on
            the loaded recognizers.
        """
        codes = set()
        for rec in self.recognizers:
            try:
                code = rec.country_code()
            except Exception:  # pragma: no cover — defensive
                code = None
            if isinstance(code, str) and code:
                codes.add(code.lower())
        return sorted(codes)

    def add_recognizer(self, recognizer: EntityRecognizer) -> None:
        """
        Add a new recognizer to the list of recognizers.

        The recognizer is checked against the ones the registry holds (see the
        class description). A custom ``PatternRecognizer`` added without a name
        keeps its default name and isn't checked for a shared name, as before.

        :param recognizer: Recognizer to add
        :raises ValueError: If the registry is ``strict`` and the recognizer
            can't be told apart from one it holds.
        """
        if not isinstance(recognizer, EntityRecognizer):
            raise ValueError("Input is not of type EntityRecognizer")

        self._add_checked([recognizer])

    def _add_checked(self, recognizers: List[EntityRecognizer]) -> None:
        """Add recognizers after checking that they can be told apart.

        Recognizers that were checked together (see ``_checked_together``)
        aren't checked again.
        """
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation.recognizer_identity import (
            check_recognizer_identities,
        )

        batch = _ADDING_BATCH.get()
        if batch is None or not batch.active or batch.registry_id != id(self):
            batch = None
        members, others = [], []
        for recognizer in recognizers:
            if batch is not None and id(recognizer) in batch.members:
                batch.members.discard(id(recognizer))
                members.append(recognizer)
            else:
                others.append(recognizer)
        if members and not batch.skip_check:
            check_recognizer_identities(
                members, existing=self.recognizers, strict=batch.strict
            )
        if others:
            check_recognizer_identities(
                others, existing=self.recognizers, strict=self.strict
            )
        self.recognizers.extend(recognizers)

    def remove_recognizer(
        self, recognizer_name: str, language: Optional[str] = None
    ) -> None:
        """
        Remove a recognizer based on its name.

        :param recognizer_name: Name of recognizer to remove
        :param language: The supported language of the recognizer to be removed,
        in case multiple recognizers with the same name are present,
        and only one should be removed.
        """

        if not language:
            new_recognizers = [
                rec for rec in self.recognizers if rec.name != recognizer_name
            ]

            logger.info(
                "Removed %s recognizers which had the name %s",
                str(len(self.recognizers) - len(new_recognizers)),
                recognizer_name,
            )

        else:
            new_recognizers = [
                rec
                for rec in self.recognizers
                if rec.name != recognizer_name or rec.supported_language != language
            ]

            logger.info(
                "Removed %s recognizers which had the name %s and language %s",
                str(len(self.recognizers) - len(new_recognizers)),
                recognizer_name,
                language,
            )

        self.recognizers = new_recognizers

    def add_pattern_recognizer_from_dict(self, recognizer_dict: Dict) -> None:
        """
        Load a pattern recognizer from a Dict into the recognizer registry.

        The dictionary is a custom recognizer entry, as in a configuration file,
        and it's added the way :meth:`add_recognizers_from_yaml` adds a file's
        entries. It can't set ``type`` to anything but ``"custom"``: add other
        recognizers with :meth:`add_recognizer`, or from a trusted configuration
        file.

        :param recognizer_dict: Dict holding a serialization of an PatternRecognizer
        :raises TypeError: If ``recognizer_dict`` isn't a dictionary.
        :raises ValueError: If the dictionary isn't a valid custom recognizer
            entry, or if the registry is ``strict`` and the recognizer can't be
            told apart from one it holds. The registry is then left unchanged.

        :example:
        >>> registry = RecognizerRegistry()
        >>> recognizer = { "name": "Titles Recognizer", "supported_language": "en","supported_entity": "TITLE", "deny_list": ["Mr.","Mrs."]}
        >>> registry.add_pattern_recognizer_from_dict(recognizer)
        """  # noqa: E501
        if not isinstance(recognizer_dict, Mapping):
            raise TypeError(
                "add_pattern_recognizer_from_dict takes a dictionary, got "
                f"{type(recognizer_dict).__name__}."
            )
        # Only pattern recognizers: other recognizers can load models, read
        # files or call services, which a dictionary of patterns mustn't do.
        if recognizer_dict.get("type", "custom") != "custom":
            raise ValueError(
                "add_pattern_recognizer_from_dict adds a pattern recognizer, so its "
                "dictionary can't set 'type' to anything but 'custom'. Add other "
                "recognizers with add_recognizer, or from a trusted configuration "
                "file with add_recognizers_from_yaml."
            )
        self._add_from_configuration(
            {"recognizers": [{**recognizer_dict, "type": "custom"}]}
        )

    def add_recognizers_from_yaml(self, yml_path: Union[str, Path]) -> None:
        r"""
        Read YAML file and load recognizers into the recognizer registry.

        The file is a registry configuration, as ``RecognizerRegistryProvider``
        reads, and its recognizers are built the same way. It can configure any
        recognizer, including ones that load models, read files or send text to
        a service, so add only a trusted file, as for the provider. Its
        recognizers are added to the registry's recognizers:

        - Languages: an entry without languages of its own is built for the
          file's ``supported_languages``, or the registry's when the file sets
          none. A recognizer is added only in a language of the registry, and
          of the file when it lists its languages; the others are skipped with
          a log warning.
        - The file's ``supported_countries`` and ``global_regex_flags`` apply to
          its recognizers, as with ``RecognizerRegistryProvider``: a pattern
          recognizer that sets no flags of its own gets the file's, or
          ``DOTALL | MULTILINE | IGNORECASE`` when the file sets none, as
          before. The registry's own flags apply to the recognizers that
          :meth:`load_predefined_recognizers` loads.
        - With ``strict: true`` in the file, or a ``strict`` registry,
          recognizers that can't be told apart from each other or from the ones
          the registry holds are rejected. A key in an entry that is neither a
          registry key nor a setting of its recognizer is rejected either way.
          Other top-level keys are ignored with a deprecation warning, and
          rejected with ``strict``.
        - A custom entry may leave out its name: the recognizer then has
          ``PatternRecognizer``'s default name and isn't checked for a shared
          name, as before. It may also give its entity as
          ``supported_entities``; more than one there is deprecated, since only
          the first is detected, and rejected with ``strict``.

        The whole file is validated and its recognizers built before any is
        added, so a file that fails leaves the registry unchanged. Each
        recognizer is then added with :meth:`add_recognizer`. Only an error
        raised while they're added leaves the ones added before it: one that a
        subclass's own :meth:`add_recognizer` raises, or, under ``strict``, a
        recognizer added meanwhile by other code, such as another thread; a
        registry isn't made to be changed while it's being changed. The
        registry is marked as loaded from a configuration
        (``loaded_from_configuration``), so that ``AnalyzerEngine`` raises an
        error if it holds no recognizers, for example when the file's
        recognizers are all in languages the registry doesn't support, instead
        of loading the predefined recognizers into it.

        See example yaml file here:
        https://github.com/data-privacy-stack/presidio/blob/main/presidio-analyzer/presidio_analyzer/conf/example_recognizers.yaml

        :param yml_path: Path of the YAML file.
        :raises ValueError: If the configuration isn't valid, or if recognizers
            can't be told apart under ``strict``.

        :example:
        >>> yaml_file = "recognizers.yaml"
        >>> registry = RecognizerRegistry(supported_languages=["en", "de"])
        >>> registry.add_recognizers_from_yaml(yaml_file)

        """

        try:
            # Parsed from a stream, as before, so that a syntax error gives the
            # line without quoting it: the file may hold keys.
            stream = io.StringIO(read_utf8_file(yml_path))
            stream.name = str(yml_path)
            configuration = yaml.safe_load(stream)
        except OSError as io_error:
            print(f"Error reading file {yml_path}")
            raise io_error
        except yaml.YAMLError as yaml_error:
            print(f"Failed to parse file {yml_path}")
            raise yaml_error
        if not isinstance(configuration, dict):
            raise TypeError(
                f"The recognizer configuration in {yml_path} should be a mapping "
                f"with a 'recognizers' list, got {type(configuration).__name__}."
            )
        self._add_from_configuration(configuration)

    def _add_from_configuration(self, configuration: Dict[str, Any]) -> None:
        """Add the recognizers of a registry configuration to the registry.

        See :meth:`add_recognizers_from_yaml`. An empty ``recognizers`` list
        adds nothing, as before.
        """
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation import ConfigurationValidator
        from presidio_analyzer.input_validation.yaml_recognizer_models import (
            RecognizerRegistryConfig,
        )

        from .recognizer_factory import RecognizerFactory

        entries = configuration["recognizers"]
        if not isinstance(entries, list):
            raise TypeError(
                "The configuration's 'recognizers' should be a list of recognizer "
                f"entries, got {type(entries).__name__}."
            )
        if not entries:
            return
        known = RecognizerRegistryConfig.model_fields
        # A strict registry is strict about what's added to it.
        validated = ConfigurationValidator._validate_registry(
            {key: value for key, value in configuration.items() if key in known},
            additions=True,
            strict_registry=self.strict,
        )
        strict = validated["strict"] or self.strict
        self.__report_unused_keys(
            sorted((key for key in configuration if key not in known), key=str),
            strict,
        )
        for entry in validated["recognizers"]:
            if isinstance(entry, str) and self.__names_nlp_recognizer(entry):
                raise ValueError(
                    f"The configuration lists '{entry}' by its class name alone, "
                    "which stands for the NLP engine's own recognizer: adding "
                    "recognizers can't build it without the engine. Add it with "
                    "add_nlp_recognizer(nlp_engine), or create the registry with "
                    "RecognizerRegistryProvider and its nlp_engine."
                )

        file_languages = validated["supported_languages"]
        languages = (
            list(self.supported_languages) if file_languages is None else file_languages
        )
        specs = RecognizerFactory.create_specs(
            validated["recognizers"],
            languages,
            validated["global_regex_flags"],
            supported_countries=validated["supported_countries"],
            strict=strict,
        )
        # Kept in the file's languages, as RecognizerRegistryProvider keeps
        # them, and the registry holds only its own.
        recognizers = RecognizerFactory.build_all(
            specs,
            supported_countries=validated["supported_countries"],
            supported_languages=languages,
            registry_languages=self.supported_languages,
        )
        # Checked together, before any is added, so that a rejected recognizer
        # leaves the registry unchanged.
        with self._checked_together(recognizers, strict):
            for recognizer in recognizers:
                self.add_recognizer(recognizer)
        self.loaded_from_configuration = True

    @contextmanager
    def _checked_together(
        self, recognizers: List[EntityRecognizer], strict: bool
    ) -> Iterator[None]:
        """Check recognizers together before they're added one by one.

        Under ``strict``, the check raises before any is added, and each is
        checked again as it's added, so none that changed meanwhile gets in.
        Otherwise, with the registry's own :meth:`add_recognizer`, the check
        warns, once, and they aren't checked again; a subclass's own
        :meth:`add_recognizer` may change them, so each is then checked as
        it's added instead, as before. Any other recognizer added meanwhile is
        checked as usual.
        """
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation.recognizer_identity import (
            check_recognizer_identities,
        )

        own_add = type(self).add_recognizer is RecognizerRegistry.add_recognizer
        if own_add or strict:
            check_recognizer_identities(
                recognizers, existing=self.recognizers, strict=strict
            )
        # Kept per thread and task, and restored afterwards, for recognizers
        # added while others are added.
        batch = _AddingBatch(
            id(self),
            {id(recognizer) for recognizer in recognizers},
            skip_check=own_add and not strict,
            strict=strict,
        )
        token = _ADDING_BATCH.set(batch)
        try:
            yield
        finally:
            batch.active = False
            _ADDING_BATCH.reset(token)

    @staticmethod
    def __report_unused_keys(keys: List[Any], strict: bool) -> None:
        """Warn about top-level configuration keys that adding doesn't use.

        :raises ValueError: If ``strict`` is True and there are such keys.
        """
        if not keys:
            return
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation.yaml_recognizer_models import (
            RecognizerRegistryConfig,
        )

        message = (
            f"The recognizer configuration has keys that adding its recognizers "
            f"to a registry doesn't use: {keys}. Accepted keys: "
            f"{sorted(RecognizerRegistryConfig.model_fields)}."
        )
        if strict:
            raise ValueError(message)
        message += (
            " These keys are ignored. They will be rejected in the next major "
            "release; set strict: true in the configuration to reject them now."
        )
        warnings.warn(message, DeprecationWarning, stacklevel=4)
        logger.warning(message)

    @staticmethod
    def __names_nlp_recognizer(class_name: str) -> bool:
        """Return True if a recognizer entry's class name is an NLP recognizer's."""
        try:
            recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(
                class_name
            )
        except PredefinedRecognizerNotFoundError:
            return False
        return issubclass(recognizer_cls, SpacyRecognizer)

    def __instantiate_recognizer(
        self, recognizer_class: Type[EntityRecognizer], supported_language: str
    ):
        """
        Instantiate a recognizer class given type and input.

        :param recognizer_class: Class object of the recognizer
        :param supported_language: Language this recognizer should support
        """

        inst = recognizer_class(supported_language=supported_language)
        if isinstance(inst, PatternRecognizer):
            inst.global_regex_flags = self.global_regex_flags
        return inst

    def _get_supported_languages(self) -> List[str]:
        languages = []
        for rec in self.recognizers:
            languages.append(rec.supported_language)

        return list(set(languages))

    def get_supported_entities(
        self, languages: Optional[List[str]] = None
    ) -> List[str]:
        """
        Return the supported entities by the set of recognizers loaded.

        :param languages: The languages to get the supported entities for.
        If languages=None, returns all entities for all languages.
        """
        if not languages:
            languages = self._get_supported_languages()

        supported_entities = []
        for language in languages:
            recognizers = self.get_recognizers(language=language, all_fields=True)

            for recognizer in recognizers:
                supported_entities.extend(recognizer.get_supported_entities())

        return list(set(supported_entities))
