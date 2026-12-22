"""Tell same-named items apart in every drop-down (version 2.34).

Streamlit works out what you picked in a drop-down from the text of the line, not from its position. Two reports
called "Stock.pbix" in different folders, or dbo.Stock on two servers, read the same, so picking one could quietly
give the other. Here every drop-down with repeated lines gets something added to them: where the item is
("Stock.pbix · reports/north/stock.pbix"), or a number when there's nothing better ("Purchasing (2)").
"""
from __future__ import annotations

import functools
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

WIDGETS = ("selectbox", "multiselect")


def distinct_labels(options: Iterable[Any], format_func: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """`format_func`, or one that gives every option its own text when some read the same."""
    try:
        labels = {o: str(format_func(o)) for o in options}
    except (TypeError, KeyError, ValueError):   # unhashable options, or a label it can't make: leave it to Streamlit
        return format_func
    seen = Counter(labels.values())
    if len(seen) == len(labels):
        return format_func
    taken = {text for text, n in seen.items() if n == 1}
    out = {}
    for o, text in labels.items():
        if seen[text] > 1:
            new, n = text, 1
            if isinstance(o, str) and "://" in o:
                new = f"{text} · {o.split('://', 1)[1]}"
            while new in taken:
                n += 1
                new = f"{text} ({n})"
            text = new
            taken.add(text)
        out[o] = text
    return lambda o: out[o] if o in out else format_func(o)


def _with_distinct_labels(original: Any) -> Any:
    @functools.wraps(original)
    def run(self: DeltaGenerator, label: str, options: Any, *args: Any, **kwargs: Any) -> Any:
        if kwargs.get("format_func") is not None and isinstance(options, (list, tuple)):
            kwargs["format_func"] = distinct_labels(options, kwargs["format_func"])
        return original(self, label, options, *args, **kwargs)
    return run


def install() -> None:
    """Use distinct labels in every drop-down of the app."""
    if getattr(DeltaGenerator, "_pdcat_picklabels", False):
        return
    for name in WIDGETS:
        setattr(DeltaGenerator, name, _with_distinct_labels(getattr(DeltaGenerator, name)))
        main = getattr(st, "_main", None)   # st.selectbox is bound to the main area when Streamlit is imported
        if main is not None:
            setattr(st, name, getattr(main, name))
    DeltaGenerator._pdcat_picklabels = True
