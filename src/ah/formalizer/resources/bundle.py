from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass

from .loader import ResourceMissing


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ResourceMissing("RESOURCE_MISSING: duplicate field " + key)
        result[key] = value
    return result


@dataclass(frozen=True)
class LexicalEntry:
    surface: str
    status: str
    senses: tuple
    frames: tuple
    templates: tuple


def lexical_entry(release, surface, lemma, pos):
    release.assert_integrity()
    ids = {
        x["sense_id"]
        for x in release.entries("R-S")
        if x["lemma"] == lemma and x["POS"] == pos
    }
    frames = tuple(deepcopy(x) for x in release.entries("R-V") if x["sense_id"] in ids)
    templates = tuple(
        deepcopy(x) for x in release.entries("TemplateMap") if x["sense_id"] in ids
    )
    status = "KNOWN" if ids else "KNOWLEDGE_ABSENT" if lemma else "OOV_KEEP_AS_IS"
    return LexicalEntry(surface, status, tuple(sorted(ids)), frames, templates)


def check_bundle(release):
    kinds = {
        r["role_id"]: set(r.get("allowed_argument_kinds", ()))
        for r in release.entries("RoleRegistry")
    }
    frames = defaultdict(list)
    for frame in release.entries("R-V"):
        roles = set()
        for role in frame["roles"]:
            name = role["role_id"]
            roles.add(name)
            if kinds[name] and not set(role.get("argument_types", ())) <= kinds[name]:
                raise ResourceMissing(
                    "RESOURCE_MISSING: incompatible argument type " + name
                )
        required = {
            r["role_id"]
            for r in frame["roles"]
            if not r.get("optionality") and r.get("cardinality", {}).get("min", 1)
        }
        frames[frame["sense_id"]].append((required, roles))
    for mapping in release.entries("TemplateMap"):
        roles = mapping["roles"]
        if len(set(roles)) != len(roles):
            raise ResourceMissing("RESOURCE_MISSING: repeated template role")
        allowed = frames[mapping["sense_id"]]
        if (allowed or release.manifest["schema_version"] == "v8") and not any(
            required <= set(roles) <= possible for required, possible in allowed
        ):
            raise ResourceMissing("RESOURCE_MISSING: unmapped valency")
    expansions = set()
    additions = defaultdict(set)
    for schema in release.entries("PredicateSchema"):
        for rule in schema.get("value_expansions", ()):
            key = schema["lemma"], rule["rule_id"]
            values = rule["value_ids"]
            if (
                key in expansions
                or len(set(values)) != len(values)
                or set(values).intersection(schema["value_ids"])
            ):
                raise ResourceMissing("RESOURCE_MISSING: repeated value expansion")
            target = schema.get("predicate_id") or (schema["lemma"], schema.get("POS"))
            if additions[target].intersection(values):
                raise ResourceMissing("RESOURCE_MISSING: repeated value expansion")
            additions[target].update(values)
            expansions.add(key)
    senses = {s["sense_id"] for s in release.entries("R-S")}
    for kind in ("EventIdentityRule", "StateTransitionRule", "ReportBridgingRule"):
        seen = set()
        for row in release.resources.get(kind, {}).get("entries", ()):
            field = {
                "EventIdentityRule": "predicate_patterns",
                "ReportBridgingRule": "attitude_triggers",
            }.get(kind, "sense_ids")
            if (
                row["rule_id"] in seen
                or not set(row[field]) <= senses
                or not set(row.get("roles", ())) <= kinds.keys()
            ):
                raise ResourceMissing("RESOURCE_MISSING: invalid " + kind)
            criteria = row.get("identity_conditions", row.get("conditions"))
            allowed = {
                "EventIdentityRule": {
                    "same_source",
                    "same_participants",
                    "same_time",
                    "same_place",
                    "same_predicate",
                },
                "StateTransitionRule": {
                    "same_source",
                    "same_subject",
                    "prior_state",
                    "later_time",
                    "same_interval",
                },
                "ReportBridgingRule": {
                    "same_source",
                    "trusted_source",
                    "verified_source",
                    "explicit_endorsement",
                },
            }[kind]
            if not set(criteria) <= allowed or len(set(criteria)) != len(criteria):
                raise ResourceMissing(
                    "RESOURCE_MISSING: invalid conditions for " + kind
                )
            if (
                kind == "ReportBridgingRule"
                and release.manifest["schema_version"] == "v8"
                and not set(criteria)
                & {"trusted_source", "verified_source", "explicit_endorsement"}
            ):
                raise ResourceMissing(
                    "RESOURCE_MISSING: missing source trust condition"
                )
            licensed = set(row.get("roles", ()))
            for sid in row[field]:
                if licensed and not any(
                    licensed <= possible for _, possible in frames[sid]
                ):
                    raise ResourceMissing(
                        "RESOURCE_MISSING: inapplicable roles for " + kind
                    )
            seen.add(row["rule_id"])
