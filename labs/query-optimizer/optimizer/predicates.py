"""Conservative stdlib-only qualifier analysis; not a SQL parser."""

import re

from optimizer.model import PhysicalTableScan, TableScan


def referenced_tables(condition):
    text = re.sub(r"'(?:''|[^'])*'", "", condition)
    pairs = re.findall(r"\b([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)\b", text)
    rest = re.sub(r"\b[A-Za-z_]\w*\s*\.\s*[A-Za-z_]\w*\b", "", text)
    rest = re.sub(r"\b(?:AND|OR|NOT|NULL|IS|LIKE|TRUE|FALSE|BETWEEN|IN)\b", "", rest, flags=re.I)
    if re.search(r"[A-Za-z_\x22\x60]|;", rest):
        return None
    return {a.lower() for a, _ in pairs}


def relation_names(rel):
    if isinstance(rel, (TableScan, PhysicalTableScan)):
        return {getattr(rel, "alias", rel.table).lower()}
    return set().union(*(relation_names(child) for child in rel.inputs))


def is_equi_join(condition, left, right):
    """Recognize conjunctions of cross-input column equalities only."""
    parts = re.split(r"\bAND\b", condition, flags=re.I)
    left_names, right_names = relation_names(left), relation_names(right)
    pattern = r"\s*([A-Za-z_]\w*)\.[A-Za-z_]\w*\s*=\s*([A-Za-z_]\w*)\.[A-Za-z_]\w*\s*"
    for part in parts:
        match = re.fullmatch(pattern, part.strip().strip("()"))
        if not match:
            return False
        a, b = (name.lower() for name in match.groups())
        if not ((a in left_names and b in right_names) or (b in left_names and a in right_names)):
            return False
    return bool(parts)
