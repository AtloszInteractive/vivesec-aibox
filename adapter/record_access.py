"""Whether the caller is shut out of the profile's group-bound records (test 7, B4).

A structured source of the domain profile may give each record its own rule
(`acl`: the groups its column value names through `groups` or `pattern`, plus
`always`). The graph shows such a record only to a caller holding one of those
principals. A user created without a group sees none of them and nothing told
them why. This module answers one yes/no question for the UI: does any such
rule exist, and could none of them ever admit this caller? It never names a
record, a source or a group, and changes nothing the caller may see.

`access` is the flattened filter (acl.Access.as_rag()); None means no ACL is
enforced, so nothing is hidden. As in the graph, a group or role counts only
when the directory answered the membership without error.
"""
import re


def _rules(prof):
    for source in (prof or {}).get("structured_sources") or []:
        rule = source.get("acl") if isinstance(source, dict) else None
        if isinstance(rule, dict):
            yield rule


def _admits(rule, principals):
    fixed = [str(p).casefold() for p in rule.get("always") or []]
    groups = rule.get("groups") or {}
    if isinstance(groups, dict):
        for listed in groups.values():
            if isinstance(listed, list):
                fixed.extend(str(p).casefold() for p in listed)
    if principals & set(fixed):
        return True
    pattern = rule.get("pattern")
    if isinstance(pattern, str) and "{value}" in pattern:
        head, _, tail = pattern.casefold().partition("{value}")
        shape = re.compile(re.escape(head) + r".+" + re.escape(tail) + r"\Z")
        return any(shape.match(p) for p in principals)
    return False


def restricted(prof, access):
    """True when the profile has group-bound records and none of its rules can
    admit the caller (typically: a user without any group)."""
    rules = list(_rules(prof))
    if not rules or access is None:
        return False
    if not isinstance(access, dict):
        return True
    known = access.get("membership_known") is True
    principals = {str(p).casefold() for p in access.get("principals") or []
                  if known or str(p).casefold().startswith("user:")}
    return not any(_admits(rule, principals) for rule in rules)
