"""Explicit app data boundary. Credentials and integration settings never enter prompts."""
import hashlib
import json
from src.services.entity_resolution import text_variants


COLLECTIONS = ("teachers", "subjects", "sections", "rooms", "teaching_requirements", "constraints", "external_schools", "external_teaching", "teacher_workload_targets", "teacher_travel")
COLLECTION_ALIASES = {"assignments": "teaching_requirements", "assignment": "teaching_requirements",
    "curriculum": "teaching_requirements", "classes": "sections", "class": "sections",
    "teacher": "teachers", "subject": "subjects", "section": "sections", "room": "rooms",
    "constraint": "constraints", "rules": "constraints", "schedule": "base_schedule",
    "settings": "assistant_settings", "duty_exclusions": "duty_excluded_teacher_ids"}
PUBLIC_SETTING_FIELDS = ("provider", "codex_require_auth0", "codex_admin_write", "codex_allow_network", "telegram_relay_enabled")


def school_context(data) -> dict:
    raw = data.model_dump(mode="json")
    keys = (*COLLECTIONS, "school_name", "school_type", "schedule_frame", "solver_rules",
            "director_teacher_id", "deputy_teacher_id", "base_schedule", "emergency_plans", "duty_posts", "duty_assignments", "duty_excluded_teacher_ids")
    context = {key: raw[key] for key in keys if key in raw}
    from src.services.automatic_workload_balance import automatic_balance_profiles
    context["automatic_workload_balance"] = automatic_balance_profiles(data)
    settings = raw.get("assistant_settings", {})
    if settings:
        context["assistant_settings"] = {key: settings[key] for key in PUBLIC_SETTING_FIELDS if key in settings}
    return context


def revision(data) -> str:
    serialized = json.dumps(school_context(data), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(serialized.encode()).hexdigest()


def inspect_school(data, payload: dict) -> dict:
    """Return complete typed rows in bounded pages, including stable IDs and relationships."""
    context = school_context(data)
    requested = str(payload.get("collection") or "summary").strip().lower()
    collection = COLLECTION_ALIASES.get(requested, requested)
    if collection == "summary":
        return {"status": "ok", "saved": False, "revision": revision(data),
                "school_name": data.school_name, "schedule_frame": context["schedule_frame"],
                "director_teacher_id": data.director_teacher_id, "deputy_teacher_id": data.deputy_teacher_id,
                "counts": {key: len(context.get(key, [])) for key in COLLECTIONS}}
    if collection not in context:
        return {"status": "error", "saved": False, "errors": ["Η συλλογή δεδομένων δεν υποστηρίζεται."],
                "supported_collections": sorted(context), "collection_aliases": COLLECTION_ALIASES,
                "retryable_read_error": True}
    rows = context.get(collection, [])
    if isinstance(rows, dict):
        rows = rows.get("scheduled_assignments", [rows])
    rows = rows or []
    if not isinstance(rows, list):
        rows = [{collection: rows}]
    query = str(payload.get("query") or "").casefold()
    if query:
        variants = text_variants(query)
        rows = [row for row in rows if any(q in r for q in variants
                for r in text_variants(json.dumps(row, ensure_ascii=False)))]
    offset = max(0, int(payload.get("offset", 0)))
    limit = min(100, max(1, int(payload.get("limit", 50))))
    end = min(len(rows), offset + limit)
    return {"status": "ok", "saved": False, "revision": revision(data), "collection": collection,
            "rows": rows[offset:end], "total": len(rows), "next_offset": end if end < len(rows) else None}


def context_prompt(data, budget: int = 60000, *, local_desktop_owner=None) -> str:
    context = school_context(data)
    permissions = {}
    if local_desktop_owner is not None:
        local_owner = local_desktop_owner is True
        permissions = {"request_permissions": {
            "origin": "app" if local_owner else "remote_or_legacy",
            "local_desktop_owner": local_owner,
            "app_write_allowed": local_owner or data.assistant_settings.codex_admin_write,
            "auth0_login_required": False,
            "model_shell_write_allowed": False,
            "network_access": data.assistant_settings.codex_allow_network,
        }}
        if local_owner:
            # These persisted flags govern legacy/remote callers, not native local
            # ownership. Keep the real data unchanged and expose effective rights.
            context.get("assistant_settings", {}).pop("codex_admin_write", None)
            context.get("assistant_settings", {}).pop("codex_require_auth0", None)
    counts = {key: len(context.get(key, [])) for key in COLLECTIONS}
    # Bound individual collections explicitly; never cut a JSON object in the middle.
    clipped = []
    for key in (*COLLECTIONS, "base_schedule"):
        value = context.get(key)
        if isinstance(value, list) and len(value) > 100:
            context[key] = value[:100]
            clipped.append(key)
        if key == "base_schedule" and value:
            context[key] = {"scheduled_assignments": value.get("scheduled_assignments", [])[:30]}
            if len(value.get("scheduled_assignments", [])) > 30:
                clipped.append(key)
    while len(json.dumps(context, ensure_ascii=False)) > budget:
        candidates = [(key, value) for key, value in context.items() if isinstance(value, list) and value]
        if not candidates:
            context.pop("base_schedule", None)
            break
        key, values = max(candidates, key=lambda pair: len(json.dumps(pair[1], ensure_ascii=False)))
        context[key] = values[:len(values) // 2]
        clipped.append(key)
    return json.dumps({**permissions, "revision": revision(data), "counts": counts, "data": context,
                       "incomplete_collections": sorted(set(clipped)),
                       "more_data_tool": "inspect-school"}, ensure_ascii=False)


def model_safe_receipt(receipt, data=None):
    """Copy a tool receipt for the model; retain the original for the native UI.

    Workflow tokens such as photo/import preview handles remain usable. Private
    integration settings and credential keys are excluded at every nesting level.
    Known credential values are also removed from diagnostic message strings.
    """
    import re
    private = {"password", "application_password", "api_key", "client_secret", "secret",
               "access_token", "refresh_token", "id_token", "bot_token", "telegram_bot_token",
               "authorization", "cookie", "set_cookie", "private_key", "telegram_chat_id"}
    def secret_key(key):
        key = str(key).casefold().replace("-", "_")
        return key in private or key.endswith(("_password", "_secret", "_api_key", "_access_token", "_refresh_token", "_bot_token"))
    secrets = set()
    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if secret_key(key) and isinstance(item, str) and item.strip():
                    secrets.add(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value: collect(item)
    if data is not None:
        collect(data.model_dump(mode="json"))
    collect(receipt)
    def scrub(value):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if secret_key(key) or key == "wordpress_publish":
                    continue
                if key == "assistant_settings":
                    if isinstance(item, dict):
                        result[key] = {field: scrub(item[field]) for field in PUBLIC_SETTING_FIELDS if field in item}
                    continue
                result[key] = scrub(item)
            return result
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, str):
            for secret in sorted(secrets, key=len, reverse=True):
                value = value.replace(secret, "[απόρρητο]") if len(secret) >= 4 else re.sub(r"(?<!\w)" + re.escape(secret) + r"(?!\w)", "[απόρρητο]", value)
        return value
    return scrub(receipt)
