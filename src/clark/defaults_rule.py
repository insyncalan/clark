"""The defaults rule (row 1735, from row 1299 AP18; a server rule, no layout). One default for each setting, no override table:

- a project's own value wins over the default;
- a project value equal to the default counts as following it (it is not an override);
- Reset on a project writes the default value back to the project (the value stays on the project; nothing is removed).

The settings it covers are the project's Brand (projects.brand, default install_defaults.brand) and Not reviewed after (days)
(projects.review_after_days, default install_defaults.review_days). Pure functions plus the one writer for Reset.
"""
from clark import store as clark_store

FIELDS = {"brand": "default_brand", "review_after_days": "default_review_days"}      # project field -> the store read that gives its default


def follows(value, default):
    """True when a project's value is the default's: it follows it, so it is not an override."""
    return value == default


def value(own, default):
    """The value a project uses: its own when it has one (a project value wins), else the default."""
    return default if own is None else own


def reset_value(default):
    """What Reset writes on a project: the default value itself."""
    return default


def reset(store, project, field):
    """Reset `field` of `project` to the default: one step that writes the default value back. Returns the value written.
    Raises ValueError for a field the rule does not cover."""
    if field not in FIELDS:
        raise ValueError(f"{field!r} has no default")
    default = reset_value(getattr(store, FIELDS[field])())
    with store.step("dashboard", "you", place="menu") as st:
        st.update("projects", project, {field: default})
    return default
