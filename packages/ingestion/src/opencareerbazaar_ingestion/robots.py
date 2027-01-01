"""robots.txt matching per RFC 9309.

``urllib.robotparser`` treats ``*`` and ``$`` in a path as ordinary characters
and applies the first matching rule instead of the most specific one, so it
silently allows URLs that a site disallows with a wildcard.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit


@dataclass(frozen=True, slots=True)
class _Rule:
    allow: bool
    path: str

    def matches(self, target: str) -> bool:
        pattern = ".*".join(re.escape(part) for part in self.path.removesuffix("$").split("*"))
        end = "$" if self.path.endswith("$") else ""
        return re.match(pattern + end, target) is not None


def _quote(value: str) -> str:
    return quote(value, safe="/%?=&*$:@!+,;~'()[]")


class RobotsRules:
    """The rules of one robots.txt file, grouped by user agent."""

    def __init__(self, text: str) -> None:
        self._groups: dict[str, list[_Rule]] = {}
        agents: list[str] = []
        in_rules = False
        for line in text.splitlines():
            key, separator, value = line.split("#", 1)[0].partition(":")
            if not separator:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                self._groups.setdefault(value.lower(), [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:
                    rule = _Rule(allow=key == "allow", path=_quote(value))
                    for agent in agents:
                        self._groups[agent].append(rule)

    def can_fetch(self, user_agent: str, url: str) -> bool:
        """Apply the longest matching rule; an ``Allow`` wins a tie."""
        parts = urlsplit(url)
        target = _quote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        matching = [rule for rule in self._rules_for(user_agent) if rule.matches(target)]
        if not matching:
            return True
        return max(matching, key=lambda rule: (len(rule.path), rule.allow)).allow

    def _rules_for(self, user_agent: str) -> list[_Rule]:
        product = user_agent.split("/", 1)[0].strip().lower()
        return self._groups.get(product, self._groups.get("*", []))
