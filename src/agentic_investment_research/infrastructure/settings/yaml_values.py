"""Safe YAML parsing with exact numbers."""

import re
from decimal import Decimal

import yaml

_TAG = "tag:yaml.org,2002:"
_PLAIN_NUMBER = re.compile(r"[-+]?(0|[1-9][0-9]*)([.][0-9]+)?")

# Stands for nothing, or only a comment, where a value belongs. Not a written null.
EMPTY = object()


class YamlError(Exception):
    """The text cannot be used. The message gives the line but never quotes it."""

    def __init__(self, line: int, reason: str = "not valid YAML") -> None:
        super().__init__(f"line {line}: {reason}")
        self.reason = reason


class _Loader(yaml.SafeLoader):
    """Accepts null, booleans, plain numbers, text, lists, and maps with text keys."""

    def fetch_tag(self) -> None:
        raise YamlError(self.get_mark().line + 1, "tags are not supported")


def _number(loader: _Loader, node: yaml.ScalarNode) -> int | Decimal:
    # PyYAML would read 0.07 as a float, 050 as 40 and 1:30 as 90
    number = _PLAIN_NUMBER.fullmatch(node.value)
    try:
        if number:
            return Decimal(node.value) if number[2] else int(node.value)
    except ValueError:  # Python refuses whole numbers with thousands of digits
        pass
    raise YamlError(
        node.start_mark.line + 1,
        "numbers must be written plainly, such as 50 or 0.07; text needs quotes",
    )


def _null(loader: _Loader, node: yaml.ScalarNode) -> object:
    return None if node.value else EMPTY


def _list(loader: _Loader, node: yaml.SequenceNode) -> list[object]:
    return loader.construct_sequence(node, deep=True)


def _map(loader: _Loader, node: yaml.MappingNode) -> dict[str, object]:
    result: dict[str, object] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str):
            raise YamlError(key_node.start_mark.line + 1, "keys must be text")
        if key in result:
            raise YamlError(key_node.start_mark.line + 1, "the same key appears twice")
        result[key] = loader.construct_object(value_node, deep=True)
    return result


_Loader.yaml_constructors = {
    f"{_TAG}null": _null,
    f"{_TAG}bool": yaml.SafeLoader.construct_yaml_bool,
    f"{_TAG}int": _number,
    f"{_TAG}float": _number,
    f"{_TAG}seq": _list,
    f"{_TAG}map": _map,
    None: yaml.SafeLoader.construct_yaml_str,  # includes dates: no setting is one
}


def parse_yaml(text: str) -> object:
    """Return the value, or `EMPTY` if there is none. Raise `YamlError` if it is invalid."""
    # `from None`: PyYAML's own errors quote the text
    try:
        loader = _Loader(text)
    except yaml.reader.ReaderError as error:
        line = text.count("\n", 0, error.position) + 1
        raise YamlError(line) from None
    try:
        node = loader.get_single_node()
        result: object = EMPTY if node is None else loader.construct_document(node)
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or loader.get_mark()
        raise YamlError(mark.line + 1) from None
    # Such as "\UFFFFFFFF", or thousands of nested lists
    except (ValueError, RecursionError):
        raise YamlError(loader.get_mark().line + 1) from None
    return result
