"""Minimal ui.settings shim matching exteraGram's settings DSL."""
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional


@dataclass
class Header:
    text: str
    type: str = field(default="header", init=False)


@dataclass
class Divider:
    text: Optional[str] = None
    type: str = field(default="divider", init=False)


@dataclass
class Switch:
    key: str
    text: str
    default: bool = False
    subtext: Optional[str] = None
    icon: Optional[str] = None
    on_change: Optional[Callable[[bool], Any]] = field(default=None, compare=False, repr=False)
    on_long_click: Optional[Callable[[Any], Any]] = field(default=None, compare=False, repr=False)
    link_alias: Optional[str] = None
    type: str = field(default="switch", init=False)


@dataclass
class Selector:
    key: str
    text: str
    default: int = 0
    items: List[str] = field(default_factory=list)
    subtext: Optional[str] = None
    icon: Optional[str] = None
    on_change: Optional[Callable[[int], Any]] = field(default=None, compare=False, repr=False)
    on_long_click: Optional[Callable[[Any], Any]] = field(default=None, compare=False, repr=False)
    link_alias: Optional[str] = None
    type: str = field(default="selector", init=False)


@dataclass
class Text:
    text: str
    subtext: Optional[str] = None
    icon: Optional[str] = None
    accent: bool = False
    red: bool = False
    on_click: Optional[Callable[[Any], Any]] = field(default=None, compare=False, repr=False)
    on_long_click: Optional[Callable[[Any], Any]] = field(default=None, compare=False, repr=False)
    create_sub_fragment: Optional[Callable[[], List[Any]]] = field(default=None, compare=False, repr=False)
    link_alias: Optional[str] = None
    type: str = field(default="text", init=False)


@dataclass
class Input:
    key: str
    text: str
    default: str = ""
    subtext: Optional[str] = None
    icon: Optional[str] = None
    on_change: Optional[Callable[[str], Any]] = field(default=None, compare=False, repr=False)
    on_long_click: Optional[Callable[[Any], Any]] = field(default=None, compare=False, repr=False)
    link_alias: Optional[str] = None
    type: str = field(default="input", init=False)


@dataclass
class EditText:
    key: str
    hint: str = ""
    default: str = ""
    multiline: bool = False
    max_length: Optional[int] = None
    mask: Optional[str] = None
    on_change: Optional[Callable[[str], Any]] = field(default=None, compare=False, repr=False)
    type: str = field(default="edit_text", init=False)
