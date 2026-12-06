"""Conservative transformations, independent of database configuration."""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import unescape
import hashlib
import json
import re
import unicodedata


def record_hash(record):
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def clean_text(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def normalized_name(value):
    """Full-name equality only; do not remove company suffixes or invent aliases."""
    value = unescape(unicodedata.normalize("NFKC", clean_text(value) or "")).casefold()
    return re.sub(r"[\W_]+", " ", value).strip()


def medical_device_flag(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        value = value.strip().lower()
        if value in ("true", "1", "yes"):
            return True
        if value in ("false", "0", "no"):
            return False
    return None


def parse_licence(value):
    text = clean_text(value)
    if text is None:
        return None
    # MDALL uses a positive PostgreSQL INTEGER. Never extract digits from prose
    # or silently choose a number from a list of licences.
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", text):
        raise ValueError("Expected one positive licence number")
    number = int(text)
    if not 0 < number <= 2147483647:
        raise ValueError("Licence number outside MDALL identifier range")
    return number


def parse_source_date(value):
    text = clean_text(value)
    if text is None:
        return None
    microsoft = re.fullmatch(r"/Date\((-?\d+)([+-]\d{4})?\)/", text)
    if microsoft:
        # The milliseconds specify a UTC instant. Keep the source's displayed
        # calendar date using its explicit offset, never the machine's timezone.
        offset = microsoft.group(2)
        zone = timezone.utc
        if offset:
            hours, minutes = int(offset[1:3]), int(offset[3:5])
            if hours > 23 or minutes > 59:
                raise ValueError("Invalid source offset")
            delta = timedelta(hours=hours, minutes=minutes)
            zone = timezone(delta if offset[0] == "+" else -delta)
        instant = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=int(microsoft.group(1)))
        return instant.astimezone(zone).date()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ].+)?", text):
        raise ValueError("Expected an ISO date or datetime")
    if len(text) == 10:
        return date.fromisoformat(text)
    return datetime.fromisoformat(text.replace("Z", "+00:00")).date()


def parse_source_timestamp(value):
    text = clean_text(value)
    if text is None:
        return None
    timestamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    # A date or timestamp without an offset does not establish a UTC instant.
    # Keep it in raw and leave source_updated_at unknown.
    return timestamp.astimezone(timezone.utc) if timestamp.tzinfo else None


def normalize_record(record):
    issues = {}

    def parse(field, parser):
        try:
            return parser(record.get(field))
        except (ValueError, TypeError, OverflowError):
            issues[field] = "invalid_source_value"
            return None

    licence_no = parse("licence_num", parse_licence)
    filed = parse("date_filed", parse_source_date)
    decision_date = parse("date_decision", parse_source_date)
    source_updated = parse("modified_date", parse_source_timestamp)
    if filed and decision_date and decision_date < filed:
        issues["date_order"] = "decision_precedes_filing"
    device_class_text = clean_text(record.get("device_class"))
    if device_class_text:
        device_class_text = re.sub(r"^CLASSE?\s+", "", device_class_text.upper())
    device_class = {"2": 2, "3": 3, "4": 4, "II": 2, "III": 3, "IV": 4}.get(
        device_class_text.upper() if device_class_text else None
    )
    if device_class_text and device_class is None:
        issues["device_class"] = "invalid_source_value"
    return {
        "link_id": record["link_id"].strip(),
        "licence_num": clean_text(record.get("licence_num")),
        "licence_no": licence_no,
        "device_name": clean_text(record.get("drug_name")),
        "manufacturer": clean_text(record.get("manufacturer")),
        "device_class": device_class,
        "date_filed": filed,
        "date_decision": decision_date,
        "application_number": clean_text(record.get("application_number")),
        "application_type": clean_text(record.get("application_type")),
        "type_submission": clean_text(record.get("type_submission")),
        "control_number": clean_text(record.get("control_number")),
        "decision": clean_text(record.get("decision")),
        "decision_descr": clean_text(record.get("decision_descr")),
        "reason_decision": clean_text(record.get("reason_decision")),
        "source_updated_at": source_updated,
        "validation_issues": issues,
        "record_hash": record_hash(record),
    }


def validate_detail(bulk, detail):
    """Validate two observations of the same decision before using detail fields."""
    issues = {}
    if not isinstance(detail, dict):
        return {"response": "expected_object"}
    if clean_text(detail.get("link_id")) != bulk["link_id"].strip():
        issues["link_id"] = "different_or_missing_decision_id"
    if medical_device_flag(detail.get("is_md")) is not True:
        issues["is_md"] = "not_explicitly_a_medical_device"
    for field in ("drug_name", "manufacturer"):
        original = normalized_name(bulk.get(field))
        returned = normalized_name(detail.get(field))
        if not original or not returned or original != returned:
            issues[field] = "different_or_missing_identity"

    def application(value):
        value = clean_text(value)
        if value and re.fullmatch(r"[0-9]+", value):
            return str(int(value))
        return value

    detail_application = application(detail.get("application_number"))
    for field in ("application_number", "control_number"):
        expected = application(bulk.get(field))
        if expected and expected != detail_application:
            issues[field] = "different_or_missing_application_number"
    for field in ("date_decision", "licence_num"):
        left = bulk.get(field)
        right = detail.get("licence_num_issued" if field == "licence_num" else field)
        if clean_text(left) and clean_text(right):
            parser = parse_licence if field == "licence_num" else parse_source_date
            try:
                if parser(left) != parser(right):
                    issues[field] = "bulk_detail_disagreement"
            except (ValueError, TypeError, OverflowError):
                issues[field] = "identity_value_needs_review"
    return issues


def normalize_with_detail(bulk, result):
    """Keep bulk identity/outcome and enrich only from a validated detail response."""
    merged = dict(bulk)
    sources = {}
    issues = {}
    status = "not_requested"
    if result is not None:
        status = "unavailable"
        if result.fetch_status == "fetched":
            issues = validate_detail(bulk, result.payload)
            status = "needs_review" if issues else "accepted"
            if not issues:
                for target, origin in (
                    ("licence_num", "licence_num_issued"), ("date_filed", "date_filed"),
                    ("date_decision", "date_decision"), ("device_class", "device_class"),
                    ("application_number", "application_number"),
                    ("type_submission", "type_application"),
                ):
                    if clean_text(result.payload.get(origin)):
                        merged[target] = result.payload[origin]
                        sources[target] = "rds_detail"
    normalized = normalize_record(merged)
    normalized.update(detail_status=status, field_sources=sources)
    if result is not None:
        normalized["record_hash"] = record_hash({
            "bulk": record_hash(bulk), "detail": record_hash(result.payload),
            "detail_status": status,
        })
    return normalized, issues


def group_records(records):
    """Collapse identical duplicates; quarantine every variant of conflicting IDs."""
    groups = defaultdict(dict)
    for record in records:
        groups[record["link_id"].strip()][record_hash(record)] = record
    unique = [next(iter(versions.values())) for versions in groups.values() if len(versions) == 1]
    conflicts = sorted(key for key, versions in groups.items() if len(versions) > 1)
    duplicate_count = len(records) - sum(len(versions) for versions in groups.values())
    return unique, conflicts, duplicate_count
