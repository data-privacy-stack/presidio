import logging
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Union

from pandas import DataFrame
from presidio_anonymizer.entities import OperatorConfig
from presidio_anonymizer.operators import OperatorsFactory, OperatorType

from presidio_structured.config import StructuredAnalysis


class DataProcessorBase(ABC):
    """Abstract class to handle logic of operations over text using the operators."""

    def __init__(self) -> None:
        """Initialize DataProcessorBase object."""
        self.logger = logging.getLogger("presidio-structured")

    def operate(
        self,
        data: Any,
        structured_analysis: StructuredAnalysis,
        operators: Dict[str, OperatorConfig],
    ) -> Any:
        """
        Perform operations over the text using the operators, as per the structured analysis.

        :param data: Data to be operated on.
        :param structured_analysis: Analysis schema as per the structured data.
        :param operators: Dictionary containing operator configuration objects.
        :return: Data after being operated upon.
        """  # noqa: E501
        key_to_operator_mapping = self._generate_operator_mapping(
            structured_analysis, operators
        )
        return self._process(data, key_to_operator_mapping)

    @abstractmethod
    def _process(
        self,
        data: Union[Dict, DataFrame],
        key_to_operator_mapping: Dict[str, Callable],
    ) -> Union[Dict, DataFrame]:
        """
        Abstract method for subclasses to provide operation implementation.

        :param data: Data to be operated on.
        :param key_to_operator_mapping: Mapping of keys to operators.
        :return: Operated data.
        """
        pass

    @staticmethod
    def _create_operator_callable(operator, params):
        def operator_callable(text):
            return operator.operate(params=params, text=text)

        return operator_callable

    def _generate_operator_mapping(
        self, config, operators: Dict[str, OperatorConfig]
    ) -> Dict[str, Callable]:
        """
        Generate a mapping of keys to operator callables.

        :param config: Configuration object containing mapping of entity types to keys.
        :param operators: Dictionary containing operator configuration objects.
        :return: Dictionary mapping keys to operator callables.
        """
        key_to_operator_mapping = {}

        operators_factory = OperatorsFactory()
        for key, entity in config.entity_mapping.items():
            self.logger.debug(f"Creating operator for key {key} and entity {entity}")
            operator_config = operators.get(entity, operators.get("DEFAULT", None))
            if operator_config is None:
                raise ValueError(f"Operator for entity {entity} not found")
            # NOTE: hardcoded OperatorType.Anonymize, as this is the only one supported.
            operator = operators_factory.create_operator_class(
                operator_config.operator_name, OperatorType.Anonymize
            )
            operator_callable = self._create_operator_callable(
                operator, operator_config.params
            )
            key_to_operator_mapping[key] = operator_callable

        return key_to_operator_mapping

    def _operate_on_text(
        self,
        text_to_operate_on: str,
        operator_callable: Callable,
    ) -> str:
        """
        Operates on the provided text using the operator callable.

        :param text_to_operate_on: Text to be operated on.
        :param operator_callable: Callable that performs operation on the text.
        :return: Text after operation.
        """
        return operator_callable(text_to_operate_on)


class PandasDataProcessor(DataProcessorBase):
    """Pandas Data Processor."""

    def _process(
        self, data: DataFrame, key_to_operator_mapping: Dict[str, Callable]
    ) -> DataFrame:
        """
        Operates on the given pandas DataFrame based on the provided operators.

        :param data: DataFrame to be operated on.
        :param key_to_operator_mapping: Mapping of keys to operator callables.
        :return: DataFrame after the operation.
        """

        if not isinstance(data, DataFrame):
            raise ValueError("Data must be a pandas DataFrame")

        for key, operator_callable in key_to_operator_mapping.items():
            self.logger.debug(f"Operating on column {key}")
            for index, text_to_operate_on in data[key].items():
                operated_text = self._operate_on_text(
                    text_to_operate_on, operator_callable
                )
                data.at[index, key] = operated_text
        return data


class JsonDataProcessor(DataProcessorBase):
    """JSON Data Processor, Supports arbitrary nesting of dictionaries and lists."""

    def _operate_on_path(
        self, node: Any, path: List[str], operator_callable: Callable
    ) -> Any:
        """
        Apply the operator to every value found at the given path.

        Lists along the path are traversed element by element, so each element
        is operated on once and keeps its own value.

        :param node: Nested data (JSON-like) to descend into.
        :param path: List of keys/indexes still to follow.
        :param operator_callable: Callable that performs operation on the text.
        :return: The node after the operation.
        """
        if not path:
            if isinstance(node, list):
                return [
                    self._operate_on_path(item, path, operator_callable)
                    for item in node
                ]
            return self._operate_on_text(node, operator_callable) if node else node

        key = path[0]
        if isinstance(node, dict):
            if key in node:
                node[key] = self._operate_on_path(
                    node[key], path[1:], operator_callable
                )
        elif isinstance(node, list):
            if key.isdigit():
                idx = int(key)
                if idx < len(node):
                    node[idx] = self._operate_on_path(
                        node[idx], path[1:], operator_callable
                    )
                else:
                    self.logger.warning(
                        f"Index {idx} is out of range for a list of {len(node)} "
                        f"items, the value was not anonymized"
                    )
            else:
                for i, item in enumerate(node):
                    node[i] = self._operate_on_path(item, path, operator_callable)
        return node

    def _process(
        self,
        data: Union[Dict, List],
        key_to_operator_mapping: Dict[str, Callable],
    ) -> Union[Dict, List]:
        """
        Operates on the given JSON-like data based on the provided configuration.

        :param data: JSON-like data to be operated on.
        :param key_to_operator_mapping: maps keys to Callable operators.
        :return: JSON-like data after the operation.
        """

        if not isinstance(data, (dict, list)):
            raise ValueError("Data must be a JSON-like object")

        for key, operator_callable in key_to_operator_mapping.items():
            self.logger.debug(f"Operating on key {key}")
            self._operate_on_path(data, key.split("."), operator_callable)
        return data
