"""Allowed cross-part compositions for bounded detail search."""


def _named(row, field, seen):
    if not isinstance(row, dict) or row.keys() != {'id', field}:
        raise ValueError(f'A composition record needs id and {field}')
    name = row['id']
    if not isinstance(name, str) or not name.strip() or len(name) > 64 or name in seen:
        raise ValueError('Composition and profile IDs must be nonempty and unique')
    seen.add(name)
    return name, row[field]


def compile_compositions(raw, nodes, domains, matching):
    """Resolve profile choices onto matched search units without changing their domains."""
    if not isinstance(raw, list) or len(raw) > 24:
        raise ValueError('compositions must contain at most 24 constraints')
    if not raw:
        return {}, []
    declared = {node['id']: {row['id'] for row in node['variants']} for node in nodes}
    available = {part: {option['id'] for option in options} for part, options in domains.items()}
    rules, issues, ids = {}, [], set()
    for record in raw:
        name, profiles = _named(record, 'profiles', ids)
        if not isinstance(profiles, list) or not 1 <= len(profiles) <= 32:
            raise ValueError('A composition needs 1 to 32 profiles')
        shared_parts, profile_ids = None, set()
        feasible = {}
        for profile in profiles:
            profile_id, options = _named(profile, 'options', profile_ids)
            if not isinstance(options, dict) or len(options) < 2 or options.keys() - declared.keys():
                raise ValueError('Every composition profile needs at least two declared nodes')
            if shared_parts is None:
                shared_parts = options.keys()
            if options.keys() != shared_parts:
                raise ValueError('Profiles within a composition must cover the same nodes')
            resolved = {}
            for part, choices in options.items():
                if not isinstance(choices, list) or not choices or any(not isinstance(value, str) for value in choices):
                    raise ValueError('Composition variant choices must be nonempty arrays of declared IDs')
                requested = set(choices)
                if len(requested) != len(choices) or requested - declared[part]:
                    raise ValueError('Composition references an unknown or repeated variant')
                leader = matching.get(part, part)
                resolved[leader] = (resolved.get(leader, available[leader]) & requested)
            if all(resolved.values()):
                feasible[profile_id] = resolved
        if not feasible:
            issues.append(dict(code='NO_COMPOSITION_PROFILE', composition=name, parts=sorted(shared_parts)))
        rules[name] = feasible
    return rules, issues


def narrow_compositions(rules, part, option):
    """Keep rows that still admit this assignment and identify the first failed rule."""
    narrowed = {}
    for name, profiles in rules.items():
        if part in next(iter(profiles.values())):
            profiles = {key: choices for key, choices in profiles.items() if option in choices[part]}
            if not profiles:
                return {}, name
        narrowed[name] = profiles
    return narrowed, None
