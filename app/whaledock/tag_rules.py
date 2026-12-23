"""Pure include/exclude tag edits used by the detail drawer and rules page."""

from __future__ import annotations

from .config import Config, normalize_tag


def apply_tag_choice(config: Config, tag: str, choice: str) -> tuple[Config, str]:
    """Return a new config and a human-readable action summary.

    Choices: ``toggle_include``, ``toggle_exclude``, ``only``.
    """
    name = normalize_tag(tag)
    if not name:
        raise ValueError("empty tag")
    cfg = config.copy()
    inc = [normalize_tag(t) for t in cfg.include_tags]
    exc = [normalize_tag(t) for t in cfg.exclude_tags]
    included = name in inc
    excluded = name in exc

    if choice == "toggle_include":
        if included:
            inc = [t for t in inc if t != name]
            message = f"已把「{name}」移出抓取标签。"
        else:
            inc = [t for t in inc if t != name] + [name]
            exc = [t for t in exc if t != name]
            message = f"已把「{name}」加入抓取标签。"
    elif choice == "toggle_exclude":
        if excluded:
            exc = [t for t in exc if t != name]
            message = f"已取消排除「{name}」。"
        else:
            exc = [t for t in exc if t != name] + [name]
            inc = [t for t in inc if t != name]
            message = f"已排除标签「{name}」。"
    elif choice == "only":
        inc = [name]
        exc = [t for t in exc if t != name]
        message = f"现在只按「{name}」匹配（任一标签模式）。"
    else:
        raise ValueError(f"unknown tag choice: {choice}")

    cfg.include_tags = inc
    cfg.exclude_tags = exc
    if choice == "only":
        cfg.tag_match = "any"
    cfg.normalize()
    return cfg, message

