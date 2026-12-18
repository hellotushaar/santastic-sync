"""
Secret Santa, Sorted — AWS Lambda Handler v4.0
Aligned 100% with DATA_MODEL.md (Multi-Table DynamoDB) & secret_santa_algo.py (v4.0)

Runtime: Python 3.14 / 3.15 (Standard Library + AWS Lambda preinstalled boto3)

Architecture & Privacy Guardrails:
  1. Multi-Table DynamoDB Design (10 tables, configurable via env vars):
       Users, Events, EventParticipants, PriorYearParticipantEmails, Wishlists,
       AssignmentVersions, Assignments (restricted IAM), RecoveryCases,
       Invitations (token_hash only), Notifications (zero-secret notices).
     Supports AWS DynamoDB, DynamoDB Local (DYNAMODB_ENDPOINT=http://localhost:8000),
     and stateless local-preview execution when USE_DYNAMODB is disabled.
  2. Stable Identity: Uses Cognito `sub` (`user_id`) as the primary account key —
     never mutable email addresses. Organizer-only actions verify
     `event.organizer_user_id == auth_user_id`.
  3. Zero-Log Privacy: NEVER prints or logs assignment pairings, recipient IDs,
     raw invite tokens, or private previous-year recipient emails.
  4. Two-Phase Immutable Draw Publish:
       Phase 1: Write `AssignmentVersion` (status="candidate") + batch-write
                `Assignments` (with 1-year TTL) + write zero-secret `Notifications`.
       Phase 2: Atomic `TransactWriteItems` flips `AssignmentVersion` to
                "published" (superseding any prior version) and updates
                `Events.current_assignment_version` with optimistic locking
                (returns HTTP 409 Conflict on concurrent writes).
  5. Dropout Recovery (`RecoveryCase`): Records `running` -> `succeeded` or
     `infeasible`, marks withdrawn participant as `withdrawn`, publishes a new
     immutable `AssignmentVersion`, and notifies ONLY affected givers without
     leaking secret pairings to anyone (including the organizer).
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import uuid

from secret_santa_algo import (
    ELIGIBLE_DRAW_STATUSES,
    INVITATION_STATUS_ACTIVE,
    INVITATION_STATUS_EXPIRED,
    INVITATION_STATUS_USED,
    InfeasibleDrawError,
    InfeasibleRecoveryError,
    PARTICIPANT_STATUS_CONFIRMED,
    PARTICIPANT_STATUS_JOINED,
    PARTICIPANT_STATUS_WITHDRAWN,
    VALID_PARTICIPANT_STATUSES,
    build_allowed_graph,
    compute_normalized_city_country_key,
    create_invitation_record,
    filter_wishlist_by_budget,
    generate_assignments,
    handle_dropout,
    hash_invite_token,
    normalize_email,
    validate_previous_year_recipient_email,
    verify_invitation_token,
)

# ---------------------------------------------------------------------------
# Environment Configuration
# ---------------------------------------------------------------------------

ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")
ENVIRONMENT = os.environ.get("ENVIRONMENT", "development").strip().lower()
REQUIRE_AUTH = os.environ.get("REQUIRE_AUTH", "").strip().lower() in {"1", "true", "yes"} or (
    ENVIRONMENT in {"prod", "production"}
)
DYNAMODB_ENDPOINT = os.environ.get("DYNAMODB_ENDPOINT", "").strip() or None
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1").strip()
USE_DYNAMODB = (
    os.environ.get("USE_DYNAMODB", "").strip().lower() in {"1", "true", "yes"}
    or bool(DYNAMODB_ENDPOINT)
    or bool(os.environ.get("EVENTS_TABLE", "").strip())
)

TABLE_NAMES: Dict[str, str] = {
    "users": os.environ.get("USERS_TABLE", "Users"),
    "events": os.environ.get("EVENTS_TABLE", "Events"),
    "participants": os.environ.get("PARTICIPANTS_TABLE", "EventParticipants"),
    "prior_year_emails": os.environ.get("PRIOR_YEAR_EMAILS_TABLE", "PriorYearParticipantEmails"),
    "wishlists": os.environ.get("WISHLISTS_TABLE", "Wishlists"),
    "assignment_versions": os.environ.get("ASSIGNMENT_VERSIONS_TABLE", "AssignmentVersions"),
    "assignments": os.environ.get("ASSIGNMENTS_TABLE", "Assignments"),
    "recovery_cases": os.environ.get("RECOVERY_CASES_TABLE", "RecoveryCases"),
    "invitations": os.environ.get("INVITATIONS_TABLE", "Invitations"),
    "notifications": os.environ.get("NOTIFICATIONS_TABLE", "Notifications"),
}

ONE_YEAR_SECONDS = 365 * 24 * 60 * 60


class ConflictError(Exception):
    """Raised on optimistic-lock or single-use invitation race conditions (HTTP 409)."""


class AuthorizationError(Exception):
    """Raised when an authenticated caller lacks permission for an action (HTTP 403)."""


class AuthenticationError(Exception):
    """Raised when caller identity cannot be established (HTTP 401)."""


class NotFoundError(Exception):
    """Raised when a requested resource does not exist (HTTP 404)."""


# ---------------------------------------------------------------------------
# Serialization, Validation & Safe Logging Helpers
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_year_ttl_epoch() -> int:
    return int((datetime.now(timezone.utc) + timedelta(seconds=ONE_YEAR_SECONDS)).timestamp())


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj) if obj % 1 else int(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _to_decimal_tree(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_decimal_tree(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_decimal_tree(v) for v in value]
    return value


def _parse_budget_decimal(value: Any, field_name: str = "budget_amount") -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError(f"Invalid {field_name}: value is required.")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}: '{value}' is not a valid number.") from exc
    if not dec.is_finite() or dec < 0:
        raise ValueError(f"Invalid {field_name}: must be a finite number >= 0.")
    return dec


def _parse_currency_code(code: Any) -> str:
    cleaned = str(code or "").strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError(
            f"Invalid ISO currency code: '{code}'. Expected a 3-letter code like 'INR' or 'USD'."
        )
    return cleaned


def _response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
            "Access-Control-Allow-Headers": "Content-Type,Authorization",
            "Access-Control-Allow-Methods": "OPTIONS,POST,GET",
        },
        "body": json.dumps(body, default=_json_default),
    }


def _safe_log(
    event_id: str,
    action: str,
    status: str,
    duration_ms: float,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Zero-Log Privacy logger: logs operational metadata ONLY.
    Strips any keys that could contain secret pairings, raw tokens, or private emails.
    """
    forbidden_keys = {
        "assignments",
        "affected_givers",
        "recipient_user_id",
        "raw_token",
        "token",
        "previous_year_recipient_email",
        "previous_year_recipient_email_normalized",
    }
    payload: Dict[str, Any] = {
        "event_id": event_id,
        "action": action,
        "status": status,
        "duration_ms": round(duration_ms, 2),
    }
    if extra:
        for k, v in extra.items():
            if k not in forbidden_keys:
                payload[k] = v
    print(json.dumps(payload, default=_json_default))


def _parse_body(event: Dict[str, Any]) -> Dict[str, Any]:
    raw = event.get("body")
    if raw is None:
        return event if isinstance(event, dict) else {}
    if isinstance(raw, str):
        return json.loads(raw) if raw.strip() else {}
    return raw


def _get_authenticated_user(event: Dict[str, Any], body: Dict[str, Any]) -> str:
    """
    Resolves the caller's immutable `user_id` (Cognito `sub`).
    Never uses email as primary identity.
    Falls back to body `user_id` / `giver_id` ONLY when `REQUIRE_AUTH` is False
    (local preview / unit testing).
    """
    request_ctx = event.get("requestContext") or {}
    authorizer = request_ctx.get("authorizer") or {}
    claims = (authorizer.get("jwt") or {}).get("claims") or authorizer.get("claims") or {}
    if claims:
        sub = str(claims.get("sub") or "").strip()
        if sub:
            return sub

    if REQUIRE_AUTH:
        raise AuthenticationError("Missing or invalid Cognito JWT 'sub' claim.")

    fallback = str(body.get("user_id") or body.get("giver_id") or "").strip()
    return fallback


def _require_auth_user(event: Dict[str, Any], body: Dict[str, Any]) -> str:
    uid = _get_authenticated_user(event, body)
    if not uid:
        raise AuthenticationError("Missing authenticated user identity.")
    return uid


def _is_conditional_check_error(exc: Exception) -> bool:
    resp = getattr(exc, "response", None)
    if not isinstance(resp, dict):
        return False
    code = (resp.get("Error") or {}).get("Code", "")
    return code in {"ConditionalCheckFailedException", "TransactionCanceledException"}


def _assignment_partition_key(event_id: str, version: int) -> str:
    return f"{event_id}#v{version}"


def _extract_custom_exclusion_tuples(
    raw_exclusions: Sequence[Any],
) -> Tuple[List[Tuple[str, str]], List[Dict[str, Any]]]:
    """
    Accepts either `[user_a_id, user_b_id]` pairs or structured EventExclusion dicts:
      {"exclusion_id": ..., "user_a_id": ..., "user_b_id": ..., "bidirectional": True}
    Returns `(pair_tuples, normalized_records)`.
    """
    tuples: List[Tuple[str, str]] = []
    records: List[Dict[str, Any]] = []
    for item in raw_exclusions:
        if isinstance(item, dict):
            a = str(item.get("user_a_id", "")).strip()
            b = str(item.get("user_b_id", "")).strip()
            bidir = bool(item.get("bidirectional", True))
            eid = str(item.get("exclusion_id") or uuid.uuid4())
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            a = str(item[0]).strip()
            b = str(item[1]).strip()
            bidir = True
            eid = str(uuid.uuid4())
        else:
            raise ValueError("Each custom exclusion must specify two participant user_ids.")

        if not a or not b or a == b:
            raise ValueError("Custom exclusions require two distinct non-empty user_ids.")
        tuples.append((a, b))
        records.append(
            {
                "exclusion_id": eid,
                "user_a_id": a,
                "user_b_id": b,
                "bidirectional": bidir,
            }
        )
    return tuples, records


def _sanitize_wishlist_items(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Validates DATA_MODEL.md Wishlist items (`text`/`title`, `price`, `priority`,
    optional `link`, optional `image_ref`) before persistence.
    """
    sanitized: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Each wishlist item must be an object.")
        text = str(item.get("text") or item.get("title") or "").strip()
        if not text:
            raise ValueError("Each wishlist item must include non-empty 'text' or 'title'.")
        price = _parse_budget_decimal(item.get("price"), "price")
        raw_prio = item.get("priority")
        if raw_prio is None or raw_prio == "":
            priority = 999
        else:
            if isinstance(raw_prio, bool):
                raise ValueError("Wishlist item priority cannot be boolean.")
            priority = int(raw_prio)
            if priority < 1:
                raise ValueError("Wishlist item priority must be >= 1.")

        entry: Dict[str, Any] = {
            "item_id": str(item.get("item_id") or item.get("id") or uuid.uuid4()),
            "text": text,
            "title": text,
            "price": price,
            "priority": priority,
            "link": str(item["link"]).strip() if item.get("link") else None,
            "image_ref": str(item["image_ref"]).strip() if item.get("image_ref") else None,
        }
        sanitized.append(entry)
    return sanitized


def _safe_participant_roster(participants: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    DATA_MODEL.md privacy table:
    Participant roster visible to event members exposes display names & status ONLY.
    Never exposes email, previous_year_recipient_email_normalized, or raw secrets.
    """
    roster: List[Dict[str, Any]] = []
    for p in participants:
        roster.append(
            {
                "user_id": p.get("user_id") or p.get("id"),
                "display_name": p.get("display_name_snapshot") or p.get("display_name") or p.get("name") or "",
                "participant_status": p.get("participant_status", PARTICIPANT_STATUS_CONFIRMED),
            }
        )
    return roster


# ---------------------------------------------------------------------------
# Multi-Table DynamoDB Repository (DATA_MODEL.md 10-Table Schema)
# ---------------------------------------------------------------------------

class MultiTableRepository:
    """
    Encapsulates all DynamoDB operations across the 10 DATA_MODEL.md tables.
    Works identically against AWS DynamoDB and DynamoDB Local.
    """

    def __init__(
        self,
        dynamodb_resource: Any = None,
        dynamodb_client: Any = None,
        table_names: Optional[Dict[str, str]] = None,
    ) -> None:
        self.table_names = dict(table_names or TABLE_NAMES)
        if dynamodb_resource is None or dynamodb_client is None:
            import boto3

            kwargs: Dict[str, Any] = {"region_name": AWS_REGION}
            if DYNAMODB_ENDPOINT:
                kwargs["endpoint_url"] = DYNAMODB_ENDPOINT
                kwargs.setdefault("aws_access_key_id", os.environ.get("AWS_ACCESS_KEY_ID", "fakeLocalKey"))
                kwargs.setdefault(
                    "aws_secret_access_key", os.environ.get("AWS_SECRET_ACCESS_KEY", "fakeLocalSecret")
                )
            self.resource = dynamodb_resource or boto3.resource("dynamodb", **kwargs)
            self.client = dynamodb_client or boto3.client("dynamodb", **kwargs)
        else:
            self.resource = dynamodb_resource
            self.client = dynamodb_client

    def _table(self, key: str) -> Any:
        return self.resource.Table(self.table_names[key])

    # --- Users ---
    def upsert_user(self, user_item: Dict[str, Any]) -> None:
        self._table("users").put_item(Item=_to_decimal_tree(user_item))

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self._table("users").get_item(Key={"user_id": user_id}).get("Item")

    # --- Events ---
    def create_event(self, event_item: Dict[str, Any]) -> None:
        try:
            self._table("events").put_item(
                Item=_to_decimal_tree(event_item),
                ConditionExpression="attribute_not_exists(event_id)",
            )
        except Exception as exc:
            if _is_conditional_check_error(exc):
                raise ConflictError(f"Event '{event_item['event_id']}' already exists.") from exc
            raise

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        return self._table("events").get_item(Key={"event_id": event_id}).get("Item")

    def update_event_exclusions(self, event_id: str, exclusions: List[Dict[str, Any]]) -> None:
        self._table("events").update_item(
            Key={"event_id": event_id},
            UpdateExpression="SET custom_exclusions = :ex, updated_at = :ts",
            ExpressionAttributeValues={
                ":ex": _to_decimal_tree(exclusions),
                ":ts": _utc_now_iso(),
            },
        )

    # --- EventParticipants ---
    def put_participant(self, participant_item: Dict[str, Any]) -> None:
        self._table("participants").put_item(Item=_to_decimal_tree(participant_item))

    def get_participant(self, event_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        return (
            self._table("participants")
            .get_item(Key={"event_id": event_id, "user_id": user_id})
            .get("Item")
        )

    def list_participants(self, event_id: str) -> List[Dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        items: List[Dict[str, Any]] = []
        kwargs: Dict[str, Any] = {"KeyConditionExpression": Key("event_id").eq(event_id)}
        while True:
            resp = self._table("participants").query(**kwargs)
            items.extend(resp.get("Items", []))
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return items

    def update_participant_status(self, event_id: str, user_id: str, status: str) -> None:
        self._table("participants").update_item(
            Key={"event_id": event_id, "user_id": user_id},
            UpdateExpression="SET participant_status = :s, updated_at = :ts",
            ConditionExpression="attribute_exists(event_id) AND attribute_exists(user_id)",
            ExpressionAttributeValues={":s": status, ":ts": _utc_now_iso()},
        )

    # --- PriorYearParticipantEmails ---
    def prior_year_email_exists(self, exchange_year: str, email_normalized: str) -> bool:
        item = (
            self._table("prior_year_emails")
            .get_item(Key={"exchange_year": exchange_year, "email_normalized": email_normalized})
            .get("Item")
        )
        return item is not None

    def list_prior_year_emails(self, exchange_year: str) -> List[str]:
        from boto3.dynamodb.conditions import Key

        emails: List[str] = []
        kwargs: Dict[str, Any] = {"KeyConditionExpression": Key("exchange_year").eq(exchange_year)}
        while True:
            resp = self._table("prior_year_emails").query(**kwargs)
            for row in resp.get("Items", []):
                if row.get("email_normalized"):
                    emails.append(str(row["email_normalized"]))
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return emails

    # --- Wishlists ---
    def put_wishlist(self, event_id: str, owner_user_id: str, items: List[Dict[str, Any]]) -> None:
        self._table("wishlists").put_item(
            Item=_to_decimal_tree(
                {
                    "event_id": event_id,
                    "owner_user_id": owner_user_id,
                    "items": items,
                    "updated_at": _utc_now_iso(),
                }
            )
        )

    def get_wishlist(self, event_id: str, owner_user_id: str) -> Optional[Dict[str, Any]]:
        return (
            self._table("wishlists")
            .get_item(Key={"event_id": event_id, "owner_user_id": owner_user_id})
            .get("Item")
        )

    # --- Invitations ---
    def put_invitation(self, invitation_item: Dict[str, Any]) -> None:
        self._table("invitations").put_item(Item=_to_decimal_tree(invitation_item))

    def get_invitation(self, token_hash: str) -> Optional[Dict[str, Any]]:
        return self._table("invitations").get_item(Key={"token_hash": token_hash}).get("Item")

    def mark_invitation_used(self, token_hash: str, used_by_user_id: str) -> None:
        try:
            self._table("invitations").update_item(
                Key={"token_hash": token_hash},
                UpdateExpression="SET #st = :used, used_at = :ts, used_by_user_id = :uid",
                ConditionExpression="#st = :active AND attribute_not_exists(used_at)",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":used": INVITATION_STATUS_USED,
                    ":active": INVITATION_STATUS_ACTIVE,
                    ":ts": _utc_now_iso(),
                    ":uid": used_by_user_id,
                },
            )
        except Exception as exc:
            if _is_conditional_check_error(exc):
                raise ConflictError("Invitation has already been used or expired.") from exc
            raise

    def expire_event_invitations(self, event_id: str) -> None:
        from boto3.dynamodb.conditions import Key

        resp = self._table("invitations").query(
            IndexName="GSI_EventInvites",
            KeyConditionExpression=Key("event_id").eq(event_id),
        )
        now = _utc_now_iso()
        for inv in resp.get("Items", []):
            if inv.get("status") == INVITATION_STATUS_ACTIVE:
                try:
                    self._table("invitations").update_item(
                        Key={"token_hash": inv["token_hash"]},
                        UpdateExpression="SET #st = :exp, expires_at = :ts",
                        ConditionExpression="#st = :active",
                        ExpressionAttributeNames={"#st": "status"},
                        ExpressionAttributeValues={
                            ":exp": INVITATION_STATUS_EXPIRED,
                            ":active": INVITATION_STATUS_ACTIVE,
                            ":ts": now,
                        },
                    )
                except Exception as exc:
                    if not _is_conditional_check_error(exc):
                        raise

    # --- AssignmentVersions & Assignments (Two-Phase Publish) ---
    def get_assignments_for_version(self, event_id: str, version: int) -> Dict[str, str]:
        """Backend-only full graph read for recovery. NEVER exposed to API callers."""
        from boto3.dynamodb.conditions import Key

        pk = _assignment_partition_key(event_id, version)
        assignments: Dict[str, str] = {}
        kwargs: Dict[str, Any] = {"KeyConditionExpression": Key("event_id_version").eq(pk)}
        while True:
            resp = self._table("assignments").query(**kwargs)
            for row in resp.get("Items", []):
                assignments[str(row["giver_user_id"])] = str(row["recipient_user_id"])
            if "LastEvaluatedKey" not in resp:
                break
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
        return assignments

    def get_single_assignment(
        self, event_id: str, version: int, giver_user_id: str
    ) -> Optional[str]:
        """Scoped O(1) read for a single authenticated giver."""
        pk = _assignment_partition_key(event_id, version)
        item = (
            self._table("assignments")
            .get_item(Key={"event_id_version": pk, "giver_user_id": giver_user_id})
            .get("Item")
        )
        return str(item["recipient_user_id"]) if item else None

    def publish_assignment_version(
        self,
        event_id: str,
        expected_version: int,
        new_version: int,
        assignments: Dict[str, str],
        algorithm_metadata: Dict[str, Any],
        notifications: Sequence[Dict[str, Any]],
        created_from_version: Optional[int] = None,
    ) -> None:
        """
        Two-phase publish safe for any event size (avoids DynamoDB's 100-item
        TransactWriteItems limit):
          Phase 1: Write candidate AssignmentVersion, batch-write Assignments
                   (with 1-year TTL), and batch-write zero-secret Notifications.
          Phase 2: Atomic TransactWriteItems flips AssignmentVersion -> published,
                   marks previous version -> superseded (if any), and updates
                   Events.current_assignment_version with optimistic locking.
        """
        now = _utc_now_iso()
        ttl_epoch = _one_year_ttl_epoch()

        # Phase 1a: Create candidate AssignmentVersion
        version_item: Dict[str, Any] = {
            "event_id": event_id,
            "version": new_version,
            "status": "candidate",
            "created_at": now,
            "published_at": None,
            "participant_count": len(assignments),
            "algorithm_metadata": algorithm_metadata,
            "created_from_version": created_from_version,
        }
        try:
            self._table("assignment_versions").put_item(
                Item=_to_decimal_tree(version_item),
                ConditionExpression="attribute_not_exists(event_id) AND attribute_not_exists(version)",
            )
        except Exception as exc:
            if _is_conditional_check_error(exc):
                raise ConflictError(
                    f"Assignment version {new_version} already exists for event '{event_id}'."
                ) from exc
            raise

        # Phase 1b: Batch-write immutable Assignment rows (with 1-year retention TTL)
        pk = _assignment_partition_key(event_id, new_version)
        with self._table("assignments").batch_writer() as batch:
            for giver_id, recipient_id in assignments.items():
                batch.put_item(
                    Item={
                        "event_id_version": pk,
                        "event_id": event_id,
                        "assignment_version": new_version,
                        "giver_user_id": giver_id,
                        "recipient_user_id": recipient_id,
                        "expires_at": ttl_epoch,
                    }
                )

        # Phase 2: Atomic pointer flip via TransactWriteItems (<= 3 items)
        event_condition = (
            "(attribute_not_exists(current_assignment_version) OR current_assignment_version = :zero)"
            if expected_version == 0
            else "current_assignment_version = :expected"
        )
        event_expr_vals: Dict[str, Any] = {
            ":new_v": {"N": str(new_version)},
            ":status": {"S": "drawn"},
            ":ts": {"S": now},
        }
        if expected_version == 0:
            event_expr_vals[":zero"] = {"N": "0"}
        else:
            event_expr_vals[":expected"] = {"N": str(expected_version)}

        transact_items: List[Dict[str, Any]] = [
            {
                "Update": {
                    "TableName": self.table_names["events"],
                    "Key": {"event_id": {"S": event_id}},
                    "UpdateExpression": (
                        "SET current_assignment_version = :new_v, #st = :status, updated_at = :ts"
                    ),
                    "ConditionExpression": event_condition,
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": event_expr_vals,
                }
            },
            {
                "Update": {
                    "TableName": self.table_names["assignment_versions"],
                    "Key": {
                        "event_id": {"S": event_id},
                        "version": {"N": str(new_version)},
                    },
                    "UpdateExpression": "SET #st = :pub, published_at = :ts",
                    "ConditionExpression": "#st = :cand",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": {
                        ":pub": {"S": "published"},
                        ":cand": {"S": "candidate"},
                        ":ts": {"S": now},
                    },
                }
            },
        ]

        if expected_version > 0:
            transact_items.append(
                {
                    "Update": {
                        "TableName": self.table_names["assignment_versions"],
                        "Key": {
                            "event_id": {"S": event_id},
                            "version": {"N": str(expected_version)},
                        },
                        "UpdateExpression": "SET #st = :sup",
                        "ConditionExpression": "#st = :pub",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":sup": {"S": "superseded"},
                            ":pub": {"S": "published"},
                        },
                    }
                }
            )

        try:
            self.client.transact_write_items(TransactItems=transact_items)
        except Exception as exc:
            if _is_conditional_check_error(exc):
                raise ConflictError(
                    "Concurrent draw or recovery detected; refresh event version and retry."
                ) from exc
            raise

        # Write zero-secret Notifications after publication succeeds
        if notifications:
            with self._table("notifications").batch_writer() as batch:
                for notice in notifications:
                    item = dict(notice)
                    item["created_at_notif_id"] = (
                        f"{item['created_at']}#{item['notification_id']}"
                    )
                    batch.put_item(Item=_to_decimal_tree(item))

    # --- RecoveryCases ---
    def put_recovery_case(self, recovery_item: Dict[str, Any]) -> None:
        self._table("recovery_cases").put_item(Item=_to_decimal_tree(recovery_item))

    def update_recovery_case(
        self,
        event_id: str,
        recovery_case_id: str,
        status: str,
        safe_diagnostic_summary: Dict[str, Any],
    ) -> None:
        self._table("recovery_cases").update_item(
            Key={"event_id": event_id, "recovery_case_id": recovery_case_id},
            UpdateExpression="SET #st = :s, resolved_at = :ts, safe_diagnostic_summary = :diag",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":s": status,
                ":ts": _utc_now_iso(),
                ":diag": _to_decimal_tree(safe_diagnostic_summary),
            },
        )

    # --- Notifications ---
    def list_notifications(self, recipient_user_id: str) -> List[Dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        resp = self._table("notifications").query(
            KeyConditionExpression=Key("recipient_user_id").eq(recipient_user_id),
            ScanIndexForward=False,
        )
        return resp.get("Items", [])

    def mark_notification_read(self, recipient_user_id: str, created_at_notif_id: str) -> None:
        self._table("notifications").update_item(
            Key={
                "recipient_user_id": recipient_user_id,
                "created_at_notif_id": created_at_notif_id,
            },
            UpdateExpression="SET read_at = :ts",
            ConditionExpression="attribute_exists(recipient_user_id)",
            ExpressionAttributeValues={":ts": _utc_now_iso()},
        )


_repo_instance: Optional[MultiTableRepository] = None


def _get_repository() -> Optional[MultiTableRepository]:
    global _repo_instance
    if not USE_DYNAMODB:
        return None
    if _repo_instance is None:
        _repo_instance = MultiTableRepository()
    return _repo_instance


# ---------------------------------------------------------------------------
# Action Handlers
# ---------------------------------------------------------------------------

def _handle_upsert_user(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    user_id = _require_auth_user(event, body)
    email_norm = normalize_email(str(body.get("email", "")))
    display_name = str(body.get("display_name") or body.get("name") or "").strip()
    if not display_name:
        raise ValueError("display_name is required.")

    now = _utc_now_iso()
    user_item = {
        "user_id": user_id,
        "email_normalized": email_norm,
        "display_name": display_name,
        "created_at": now,
        "account_status": str(body.get("account_status", "active")).strip().lower(),
    }
    if repo is not None:
        repo.upsert_user(user_item)
    return 200, {"status": "ok", "user": user_item}


def _handle_create_event(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    organizer_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id") or uuid.uuid4()).strip()
    name = str(body.get("name") or body.get("group_name") or "").strip()
    if not name:
        raise ValueError("Event 'name' is required.")

    budget_amount = _parse_budget_decimal(
        body.get("budget_amount", body.get("max_budget")), "budget_amount"
    )
    budget_currency_code = _parse_currency_code(body.get("budget_currency_code", "INR"))
    registration_close_at = str(body.get("registration_close_at", "")).strip()
    if not registration_close_at:
        raise ValueError("registration_close_at (ISO-8601 UTC timestamp) is required.")

    _, custom_exclusion_records = _extract_custom_exclusion_tuples(
        body.get("custom_exclusions", [])
    )

    now = _utc_now_iso()
    event_item = {
        "event_id": event_id,
        "organizer_user_id": organizer_user_id,
        "name": name,
        "budget_amount": budget_amount,
        "budget_currency_code": budget_currency_code,
        "registration_close_at": registration_close_at,
        "status": "open",
        "current_assignment_version": 0,
        "custom_exclusions": custom_exclusion_records,
        "prior_exchange_year": str(body.get("prior_exchange_year", "")).strip() or None,
        "created_at": now,
        "updated_at": now,
    }
    if repo is not None:
        repo.create_event(event_item)
    return 201, {"status": "created", "event": event_item}


def _handle_get_event(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    auth_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "")).strip()
    if not event_id:
        raise ValueError("event_id is required.")
    if repo is None:
        raise ValueError("get_event requires DynamoDB persistence enabled.")

    ev = repo.get_event(event_id)
    if not ev:
        raise NotFoundError(f"Event '{event_id}' not found.")

    participants = repo.list_participants(event_id)
    member_ids = {str(p["user_id"]) for p in participants}
    if auth_user_id != ev.get("organizer_user_id") and auth_user_id not in member_ids:
        raise AuthorizationError("Only event members or the organizer can view event details.")

    return 200, {
        "event": {
            "event_id": ev["event_id"],
            "name": ev["name"],
            "budget_amount": ev["budget_amount"],
            "budget_currency_code": ev["budget_currency_code"],
            "registration_close_at": ev["registration_close_at"],
            "status": ev.get("status", "open"),
            "current_assignment_version": int(ev.get("current_assignment_version", 0)),
        },
        "roster": _safe_participant_roster(participants),
    }


def _handle_create_invitation(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    auth_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "")).strip()
    if not event_id:
        raise ValueError("event_id is required.")

    expires_at = str(body.get("expires_at", "")).strip()
    if repo is not None:
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if ev.get("organizer_user_id") != auth_user_id:
            raise AuthorizationError("Only the event organizer can create invitations.")
        if int(ev.get("current_assignment_version", 0)) > 0:
            raise ConflictError("Cannot create invitations after the draw has been performed.")
        expires_at = expires_at or str(ev["registration_close_at"])

    if not expires_at:
        raise ValueError("expires_at is required.")

    raw_token, inv_record = create_invitation_record(
        event_id=event_id,
        created_by=auth_user_id,
        expires_at=expires_at,
    )
    if repo is not None:
        repo.put_invitation(inv_record)

    # raw_token is returned ONCE to the organizer for sharing; ONLY token_hash is stored
    return 201, {
        "status": "created",
        "invitation_id": inv_record["invitation_id"],
        "event_id": event_id,
        "expires_at": inv_record["expires_at"],
        "raw_token": raw_token,
    }


def _handle_join_or_redeem(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "")).strip()
    raw_token = str(body.get("raw_token") or body.get("invite_token") or "").strip()

    ev: Optional[Dict[str, Any]] = None
    if repo is not None and raw_token:
        token_hash = hash_invite_token(raw_token)
        inv = repo.get_invitation(token_hash)
        if not inv:
            raise NotFoundError("Invitation token not found.")
        event_id = event_id or str(inv["event_id"])
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        event_drawn = int(ev.get("current_assignment_version", 0)) > 0
        if not verify_invitation_token(raw_token, inv, event_drawn=event_drawn):
            raise ConflictError("Invitation token is invalid, expired, or already used.")
    elif repo is not None:
        if not event_id:
            raise ValueError("event_id is required.")
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if int(ev.get("current_assignment_version", 0)) > 0:
            raise ConflictError("Cannot join an event after the draw has been performed.")

    city = str(body.get("city", "")).strip()
    country_code = str(body.get("country_code", "")).strip().upper()
    loc_key = compute_normalized_city_country_key(city, country_code)

    email_norm = normalize_email(str(body.get("email") or body.get("email_normalized") or ""))
    display_name = str(body.get("display_name") or body.get("name") or "").strip()
    if not display_name:
        raise ValueError("display_name is required.")

    status = str(body.get("participant_status", PARTICIPANT_STATUS_CONFIRMED)).strip().lower()
    if status not in ELIGIBLE_DRAW_STATUSES:
        raise ValueError("Joined participants must have status 'joined' or 'confirmed'.")

    prev_email_raw = (
        body.get("previous_year_recipient_email_normalized")
        or body.get("previous_year_recipient_email")
    )
    prev_email_norm: Optional[str] = None
    if prev_email_raw and str(prev_email_raw).strip():
        if repo is not None and ev and ev.get("prior_exchange_year"):
            year = str(ev["prior_exchange_year"])
            candidate_email = normalize_email(str(prev_email_raw))
            if not repo.prior_year_email_exists(year, candidate_email):
                raise ValueError(
                    "Previous-year recipient email was not found in the prior-year participant registry."
                )
            prev_email_norm = candidate_email
        elif "prior_year_participant_emails" in body:
            prev_email_norm = validate_previous_year_recipient_email(
                str(prev_email_raw),
                body["prior_year_participant_emails"],
            )
        else:
            prev_email_norm = normalize_email(str(prev_email_raw))

    now = _utc_now_iso()
    participant_item = {
        "event_id": event_id,
        "user_id": user_id,
        "display_name_snapshot": display_name,
        "email_normalized": email_norm,
        "city": city,
        "country_code": country_code,
        "normalized_city_country_key": loc_key,
        "previous_year_recipient_email_normalized": prev_email_norm,
        "participant_status": status,
        "joined_at": now,
        "updated_at": now,
    }

    if repo is not None:
        if raw_token:
            repo.mark_invitation_used(hash_invite_token(raw_token), user_id)
        repo.put_participant(participant_item)

    return 200, {
        "status": "joined",
        "event_id": event_id,
        "user_id": user_id,
        "normalized_city_country_key": loc_key,
        "participant_status": status,
    }


def _handle_update_participant_status(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    auth_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "")).strip()
    target_user_id = str(body.get("target_user_id") or auth_user_id).strip()
    new_status = str(body.get("participant_status", "")).strip().lower()
    if new_status not in VALID_PARTICIPANT_STATUSES:
        raise ValueError(f"Invalid participant_status: '{new_status}'.")

    if repo is not None:
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if auth_user_id != target_user_id and auth_user_id != ev.get("organizer_user_id"):
            raise AuthorizationError("Not allowed to update another participant's status.")
        if new_status == PARTICIPANT_STATUS_WITHDRAWN and int(ev.get("current_assignment_version", 0)) > 0:
            raise ConflictError(
                "Event is already drawn. Use action 'dropout' to withdraw and trigger recovery."
            )
        repo.update_participant_status(event_id, target_user_id, new_status)

    return 200, {
        "status": "updated",
        "event_id": event_id,
        "user_id": target_user_id,
        "participant_status": new_status,
    }


def _handle_set_custom_exclusions(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    auth_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "")).strip()
    _, records = _extract_custom_exclusion_tuples(body.get("custom_exclusions", []))

    if repo is not None:
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if ev.get("organizer_user_id") != auth_user_id:
            raise AuthorizationError("Only the event organizer can manage custom exclusions.")
        repo.update_event_exclusions(event_id, records)

    return 200, {
        "status": "updated",
        "event_id": event_id,
        "exclusion_count": len(records),
    }


def _handle_validate(
    body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    event_id = str(body.get("event_id", "local-preview")).strip()
    prior_registry = body.get("prior_year_participant_emails")

    if repo is not None and "participants" not in body:
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        participants = repo.list_participants(event_id)
        custom_tuples, _ = _extract_custom_exclusion_tuples(ev.get("custom_exclusions", []))
        if prior_registry is None and ev.get("prior_exchange_year"):
            prior_registry = repo.list_prior_year_emails(str(ev["prior_exchange_year"]))
    else:
        participants = body.get("participants", [])
        custom_tuples, _ = _extract_custom_exclusion_tuples(body.get("custom_exclusions", []))

    last_year = [tuple(p) for p in body.get("last_year_pairs", [])]
    custom_bidir = bool(body.get("custom_exclusions_bidirectional", True))

    graph, _, _ = build_allowed_graph(
        participants=participants,
        last_year_pairs=last_year,
        custom_exclusions=custom_tuples,
        custom_exclusions_bidirectional=custom_bidir,
        prior_year_participant_emails=prior_registry,
    )
    return 200, {"valid": True, "active_participant_count": len(graph)}


def _handle_draw(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    event_id = str(body.get("event_id", "local-preview")).strip()
    custom_bidir = bool(body.get("custom_exclusions_bidirectional", True))
    last_year = [tuple(p) for p in body.get("last_year_pairs", [])]
    prior_registry = body.get("prior_year_participant_emails")

    if repo is not None:
        auth_user_id = _require_auth_user(event, body)
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if ev.get("organizer_user_id") != auth_user_id:
            raise AuthorizationError("Only the event organizer can execute the draw.")
        expected_version = int(body.get("expected_version", ev.get("current_assignment_version", 0)))
        if expected_version != int(ev.get("current_assignment_version", 0)):
            raise ConflictError("Event assignment version has changed; refresh and retry.")
        participants = repo.list_participants(event_id)
        custom_tuples, _ = _extract_custom_exclusion_tuples(ev.get("custom_exclusions", []))
        if prior_registry is None and ev.get("prior_exchange_year"):
            prior_registry = repo.list_prior_year_emails(str(ev["prior_exchange_year"]))
    else:
        expected_version = int(body.get("expected_version", body.get("version", 0)))
        participants = body.get("participants", [])
        custom_tuples, _ = _extract_custom_exclusion_tuples(body.get("custom_exclusions", []))

    result = generate_assignments(
        participants=participants,
        last_year_pairs=last_year,
        custom_exclusions=custom_tuples,
        custom_exclusions_bidirectional=custom_bidir,
        prior_year_participant_emails=prior_registry,
        event_id=event_id,
    )

    new_version = expected_version + 1
    if repo is not None:
        repo.publish_assignment_version(
            event_id=event_id,
            expected_version=expected_version,
            new_version=new_version,
            assignments=result["assignments"],
            algorithm_metadata=result["algorithm_metadata"],
            notifications=result["notifications"],
            created_from_version=expected_version if expected_version > 0 else None,
        )
        # Per DATA_MODEL.md: invitations expire when the draw is performed
        repo.expire_event_invitations(event_id)

    # Privacy boundary: NEVER return `assignments`
    return 200, {
        "status": "published",
        "event_id": event_id,
        "version": new_version,
        "strategy": result["strategy"],
        "participant_count": result["participant_count"],
        "algorithm_metadata": result["algorithm_metadata"],
        "notifications_dispatched": len(result["notifications"]),
    }


def _handle_dropout(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    event_id = str(body.get("event_id", "local-preview")).strip()
    withdrawn_user_id = str(
        body.get("withdrawn_user_id") or body.get("dropped_user") or ""
    ).strip()
    if not withdrawn_user_id:
        raise ValueError("withdrawn_user_id is required.")

    custom_bidir = bool(body.get("custom_exclusions_bidirectional", True))
    recovery_case_id = str(uuid.uuid4())
    now = _utc_now_iso()

    if repo is not None:
        auth_user_id = _require_auth_user(event, body)
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        if auth_user_id != ev.get("organizer_user_id") and auth_user_id != withdrawn_user_id:
            raise AuthorizationError(
                "Only the event organizer or the withdrawing participant can trigger dropout recovery."
            )
        source_version = int(ev.get("current_assignment_version", 0))
        if source_version <= 0:
            raise ConflictError("Cannot run dropout recovery before an initial draw is published.")

        expected_version = int(body.get("expected_version", source_version))
        if expected_version != source_version:
            raise ConflictError("Event assignment version has changed; refresh and retry.")

        participants = repo.list_participants(event_id)
        current_assignments = repo.get_assignments_for_version(event_id, source_version)
        location_map = {str(p["user_id"]): p for p in participants}
        custom_tuples, _ = _extract_custom_exclusion_tuples(ev.get("custom_exclusions", []))

        # Resolve private one-way previous-year exclusions from EventParticipants
        from secret_santa_algo import resolve_previous_year_exclusions

        inferred_last_year = resolve_previous_year_exclusions(participants)
        last_year = list(inferred_last_year) + [tuple(p) for p in body.get("last_year_pairs", [])]

        repo.put_recovery_case(
            {
                "event_id": event_id,
                "recovery_case_id": recovery_case_id,
                "withdrawn_user_id": withdrawn_user_id,
                "source_assignment_version": source_version,
                "status": "running",
                "created_at": now,
                "resolved_at": None,
                "safe_diagnostic_summary": {},
            }
        )
    else:
        source_version = int(body.get("source_assignment_version", body.get("version", 1)))
        current_assignments = dict(body.get("current_assignments", {}))
        location_map = dict(body.get("location_map") or body.get("city_map") or {})
        custom_tuples, _ = _extract_custom_exclusion_tuples(body.get("custom_exclusions", []))
        last_year = [tuple(p) for p in body.get("last_year_pairs", [])]

    try:
        repair = handle_dropout(
            current_assignments=current_assignments,
            withdrawn_user_id=withdrawn_user_id,
            location_map=location_map,
            last_year_pairs=last_year,
            custom_exclusions=custom_tuples,
            custom_exclusions_bidirectional=custom_bidir,
            event_id=event_id,
            source_assignment_version=source_version,
        )
    except InfeasibleRecoveryError as err:
        if repo is not None:
            repo.update_recovery_case(
                event_id=event_id,
                recovery_case_id=recovery_case_id,
                status="infeasible",
                safe_diagnostic_summary={
                    "recovery_status": "infeasible",
                    "reason": str(err),
                },
            )
        raise

    new_version = source_version + 1
    if repo is not None:
        repo.publish_assignment_version(
            event_id=event_id,
            expected_version=source_version,
            new_version=new_version,
            assignments=repair["assignments"],
            algorithm_metadata=repair["algorithm_metadata"],
            notifications=repair["notifications"],
            created_from_version=source_version,
        )
        repo.update_participant_status(event_id, withdrawn_user_id, PARTICIPANT_STATUS_WITHDRAWN)
        repo.update_recovery_case(
            event_id=event_id,
            recovery_case_id=recovery_case_id,
            status="succeeded",
            safe_diagnostic_summary=repair["safe_diagnostic_summary"],
        )

    # Privacy boundary: NEVER return `assignments` or `affected_givers` user IDs
    return 200, {
        "status": "repaired",
        "event_id": event_id,
        "recovery_case_id": recovery_case_id,
        "recovery_status": repair["recovery_status"],
        "source_assignment_version": source_version,
        "version": new_version,
        "strategy": repair["strategy"],
        "affected_count": len(repair["affected_givers"]),
        "unaffected_touched_count": repair["unaffected_touched_count"],
        "untouched_count": repair["untouched_count"],
        "safe_diagnostic_summary": repair["safe_diagnostic_summary"],
        "notifications_dispatched": len(repair["notifications"]),
    }


def _handle_my_match(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    giver_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "local-preview")).strip()

    if repo is not None:
        ev = repo.get_event(event_id)
        if not ev:
            raise NotFoundError(f"Event '{event_id}' not found.")
        current_version = int(ev.get("current_assignment_version", 0))
        if current_version <= 0:
            raise NotFoundError("No published draw exists for this event yet.")

        recipient_user_id = repo.get_single_assignment(event_id, current_version, giver_user_id)
        if not recipient_user_id:
            raise NotFoundError("No assignment found for this participant.")

        recipient_rec = repo.get_participant(event_id, recipient_user_id) or {}
        wishlist_doc = repo.get_wishlist(event_id, recipient_user_id) or {}
        wishlist_items = wishlist_doc.get("items", [])
        budget_amount = ev["budget_amount"]
        budget_currency = ev["budget_currency_code"]
    else:
        current_version = int(body.get("version", 1))
        assignments = body.get("assignments", {})
        participants_map = body.get("participants", {})
        recipient_user_id = assignments.get(giver_user_id)
        if not recipient_user_id:
            raise NotFoundError("No assignment found for this participant.")
        recipient_rec = participants_map.get(recipient_user_id, {"user_id": recipient_user_id})
        wishlist_items = recipient_rec.get("wishlist", [])
        budget_amount = body.get("budget_amount", body.get("max_budget", 0))
        budget_currency = _parse_currency_code(body.get("budget_currency_code", "INR"))

    wishlist = filter_wishlist_by_budget(
        wishlist_items,
        max_budget=budget_amount,
        budget_currency_code=budget_currency,
    )

    return 200, {
        "event_id": event_id,
        "assignment_version": current_version,
        "recipient": {
            "user_id": recipient_user_id,
            "display_name": (
                recipient_rec.get("display_name_snapshot")
                or recipient_rec.get("display_name")
                or recipient_rec.get("name")
                or recipient_user_id
            ),
            "city": recipient_rec.get("city", ""),
            "country_code": recipient_rec.get("country_code", ""),
        },
        "budget_amount": budget_amount,
        "budget_currency_code": budget_currency,
        "wishlist": wishlist,
    }


def _handle_update_wishlist(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    owner_user_id = _require_auth_user(event, body)
    event_id = str(body.get("event_id", "local-preview")).strip()
    raw_items = body.get("items", body.get("wishlist", []))
    sanitized = _sanitize_wishlist_items(raw_items)

    if repo is not None:
        member = repo.get_participant(event_id, owner_user_id)
        if not member:
            raise AuthorizationError("Only event participants can update their event wishlist.")
        repo.put_wishlist(event_id, owner_user_id, sanitized)

    return 200, {
        "status": "wishlist_updated",
        "event_id": event_id,
        "item_count": len(sanitized),
    }


def _handle_wishlist_filter(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    items = body.get("items", body.get("wishlist_items", []))
    budget = body.get("budget_amount", body.get("max_budget", 0))
    currency = body.get("budget_currency_code")
    filtered = filter_wishlist_by_budget(
        items,
        max_budget=budget,
        budget_currency_code=currency,
    )
    return 200, filtered


def _handle_get_notifications(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    user_id = _require_auth_user(event, body)
    if repo is None:
        return 200, {"notifications": []}
    notices = repo.list_notifications(user_id)
    return 200, {"notifications": notices}


def _handle_mark_notification_read(
    event: Dict[str, Any], body: Dict[str, Any], repo: Optional[MultiTableRepository]
) -> Tuple[int, Dict[str, Any]]:
    user_id = _require_auth_user(event, body)
    notif_sk = str(body.get("created_at_notif_id", "")).strip()
    if not notif_sk:
        raise ValueError("created_at_notif_id is required.")
    if repo is not None:
        repo.mark_notification_read(user_id, notif_sk)
    return 200, {"status": "read", "created_at_notif_id": notif_sk}


# ---------------------------------------------------------------------------
# AWS Lambda Entry Point
# ---------------------------------------------------------------------------

def lambda_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[MultiTableRepository] = None,
) -> Dict[str, Any]:
    start = time.perf_counter()

    method = (
        (event.get("requestContext") or {}).get("http", {}).get("method")
        or event.get("httpMethod")
        or "POST"
    )
    if method == "OPTIONS":
        return _response(200, {"ok": True})

    event_id = "unknown"
    action = "unknown"
    try:
        body = _parse_body(event)
        action = str(body.get("action", "")).strip().lower()
        event_id = str(body.get("event_id", "local-preview")).strip()
        repo = repository if repository is not None else _get_repository()

        if action == "upsert_user":
            code, payload = _handle_upsert_user(event, body, repo)
        elif action == "create_event":
            code, payload = _handle_create_event(event, body, repo)
        elif action == "get_event":
            code, payload = _handle_get_event(event, body, repo)
        elif action == "create_invitation":
            code, payload = _handle_create_invitation(event, body, repo)
        elif action in {"redeem_invitation", "join_event"}:
            code, payload = _handle_join_or_redeem(event, body, repo)
        elif action == "update_participant_status":
            code, payload = _handle_update_participant_status(event, body, repo)
        elif action == "set_custom_exclusions":
            code, payload = _handle_set_custom_exclusions(event, body, repo)
        elif action == "validate":
            code, payload = _handle_validate(body, repo)
        elif action == "draw":
            code, payload = _handle_draw(event, body, repo)
        elif action == "dropout":
            code, payload = _handle_dropout(event, body, repo)
        elif action == "my_match":
            code, payload = _handle_my_match(event, body, repo)
        elif action == "update_wishlist":
            code, payload = _handle_update_wishlist(event, body, repo)
        elif action == "wishlist_filter":
            code, payload = _handle_wishlist_filter(body)
        elif action == "get_notifications":
            code, payload = _handle_get_notifications(event, body, repo)
        elif action == "mark_notification_read":
            code, payload = _handle_mark_notification_read(event, body, repo)
        else:
            return _response(400, {"error": f"Unsupported action: '{action}'."})

        _safe_log(
            event_id,
            action,
            "ok",
            (time.perf_counter() - start) * 1000,
            {k: v for k, v in payload.items() if k in {"status", "strategy", "version", "participant_count", "affected_count"}},
        )
        return _response(code, payload)

    except AuthenticationError as err:
        _safe_log(event_id, action, "unauthorized", (time.perf_counter() - start) * 1000)
        return _response(401, {"error": str(err)})
    except AuthorizationError as err:
        _safe_log(event_id, action, "forbidden", (time.perf_counter() - start) * 1000)
        return _response(403, {"error": str(err)})
    except NotFoundError as err:
        _safe_log(event_id, action, "not_found", (time.perf_counter() - start) * 1000)
        return _response(404, {"error": str(err)})
    except ConflictError as err:
        _safe_log(event_id, action, "conflict", (time.perf_counter() - start) * 1000)
        return _response(409, {"error": str(err)})
    except (InfeasibleDrawError, InfeasibleRecoveryError) as err:
        _safe_log(event_id, action, "infeasible", (time.perf_counter() - start) * 1000)
        return _response(422, {"status": "infeasible", "error": str(err)})
    except ValueError as err:
        _safe_log(event_id, action, "validation_error", (time.perf_counter() - start) * 1000)
        return _response(400, {"error": str(err)})
    except Exception as err:
        _safe_log(event_id, action, "server_error", (time.perf_counter() - start) * 1000)
        return _response(500, {"error": f"Internal error: {type(err).__name__}"})
