"""The canonical event (plano DevOps §4.2): CloudEvents 1.0 envelope, CDEvents types.

:func:`parse_request` reads one request body into CloudEvents (structured JSON, binary mode
with ``ce-*`` headers, or a batch); :func:`normalize` turns one of them into what the core
uses — the family (``kind``), the rule trigger, the texts the card keys are looked for in,
the environment, the version and the outcome. Nothing here names a tool (§3.1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

__all__ = [
    "BATCH_MEDIA",
    "KEY_PATTERN",
    "MAX_BATCH",
    "MAX_BODY",
    "EventError",
    "Normalized",
    "finding_key",
    "key_of",
    "keys_in",
    "normalize",
    "parse_request",
    "severity",
]

BATCH_MEDIA = "application/cloudevents-batch+json"
MAX_BODY = 1024 * 1024
MAX_BATCH = 100
#: A card key in free text: the project key (2 to 10 letters or digits, starting with a
#: letter) and the number. Only keys of cards that exist in the product link (§4.4).
KEY_PATTERN = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,7})\b")
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_VERSIONED = re.compile(r"^(?P<base>.+?)(?:\.\d+\.\d+\.\d+(?:[-+.][0-9A-Za-z.-]+)?)$")
_REQUIRED = ("specversion", "id", "source", "type")


class EventError(ValueError):
    """A body or an event the Nagare cannot take; ``code`` is the API's error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _iso(value: Any) -> str | None:
    """An instant from the event as ISO UTC ``...Z`` (``None`` when unreadable)."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_request(body: bytes, headers: Mapping[str, str]) -> list[dict[str, Any]]:
    """The CloudEvents in one request (§4.3). Raises :class:`EventError` on a bad body."""
    if len(body) > MAX_BODY:
        raise EventError("payload_too_large", "The body is over 1 MB.")
    media = (headers.get("content-type") or "").split(";")[0].strip().lower()
    try:
        payload = json.loads(body.decode("utf-8")) if body else None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EventError("invalid_json", "The body is not valid JSON.") from exc
    if headers.get("ce-specversion"):
        # Binary mode: the attributes travel as ce-* headers, the body is the data.
        event = {
            key[3:]: value
            for key, value in headers.items()
            if key.lower().startswith("ce-") and len(key) > 3
        }
        event = {k.lower(): v for k, v in event.items()}
        event["data"] = payload
        if media:
            event["datacontenttype"] = media
        return [event]
    if media == BATCH_MEDIA or isinstance(payload, list):
        if not isinstance(payload, list):
            raise EventError("invalid_batch", "A batch is a JSON list of CloudEvents.")
        if len(payload) > MAX_BATCH:
            raise EventError("batch_too_large", f"A batch carries at most {MAX_BATCH} events.")
        return [item if isinstance(item, dict) else {} for item in payload]
    if not isinstance(payload, dict):
        raise EventError("invalid_event", "The body is not a CloudEvent.")
    return [payload]


def check_envelope(event: dict[str, Any]) -> str | None:
    """Why ``event`` is not a usable CloudEvent 1.0, or ``None``."""
    missing = [name for name in _REQUIRED if not str(event.get(name) or "").strip()]
    if missing:
        return f"missing attribute(s): {', '.join(missing)}"
    if str(event.get("specversion")) != "1.0":
        return "specversion must be 1.0"
    if len(str(event["id"])) > 300 or len(str(event["source"])) > 500:
        return "id or source too long"
    return None


def keys_in(*texts: Any) -> list[str]:
    """Card keys mentioned in the texts, in order of appearance, without repeats."""
    seen: dict[str, None] = {}
    for text in texts:
        if text:
            for match in KEY_PATTERN.findall(str(text)):
                seen.setdefault(match, None)
    return list(seen)


#: CDEvents (and the Nagare's own) types, without the version, to (kind, trigger).
_TYPES: dict[str, tuple[str, str | None]] = {
    "dev.cdevents.branch.created": ("branch", "branch_created"),
    "dev.cdevents.branch.deleted": ("branch", None),
    "dev.nagare.ext.branch.pushed": ("branch", None),
    "dev.cdevents.change.created": ("change", "change_opened"),
    "dev.cdevents.change.updated": ("change", None),
    "dev.cdevents.change.reviewed": ("change", None),
    "dev.cdevents.change.merged": ("change", "change_merged"),
    "dev.cdevents.change.abandoned": ("change", None),
    "dev.cdevents.pipelinerun.queued": ("pipeline", None),
    "dev.cdevents.pipelinerun.started": ("pipeline", None),
    "dev.cdevents.pipelinerun.finished": ("pipeline", "pipeline_finished"),
    "dev.cdevents.testsuiterun.started": ("testsuite", None),
    "dev.cdevents.testsuiterun.finished": ("testsuite", None),
    "dev.cdevents.artifact.packaged": ("artifact", None),
    "dev.cdevents.artifact.published": ("artifact", None),
    "dev.cdevents.environment.created": ("environment", None),
    "dev.cdevents.environment.modified": ("environment", None),
    "dev.cdevents.environment.deleted": ("environment", None),
    "dev.cdevents.service.deployed": ("deployment", "deployment"),
    "dev.cdevents.service.upgraded": ("deployment", "deployment"),
    "dev.cdevents.service.rolledback": ("deployment", "deployment"),
    "dev.cdevents.service.removed": ("deployment", None),
    "dev.cdevents.service.published": ("deployment", None),
    "dev.cdevents.incident.detected": ("incident", None),
    "dev.cdevents.incident.reported": ("incident", None),
    "dev.cdevents.incident.resolved": ("incident", None),
    "dev.nagare.ext.approval.requested": ("approval", None),
    "dev.nagare.ext.approval.granted": ("approval", None),
    "dev.nagare.ext.approval.rejected": ("approval", None),
    "dev.nagare.ext.vulnerability.found": ("vulnerability", None),
    "dev.nagare.ext.vulnerability.fixed": ("vulnerability", None),
    # NGK-136: the tool stops showing it without calling it fixed (dismissed, won't fix)
    "dev.nagare.ext.vulnerability.dismissed": ("vulnerability", None),
    # NGK-136: a whole scan of one target (Trivy): what it did not list again is fixed
    "dev.nagare.ext.vulnerability.scanned": ("scan", None),
    "dev.nagare.ext.feature.released": ("feature", None),
    "dev.nagare.ext.feature.rolledback": ("feature", None),
}


def base_type(type_: str) -> str:
    """``dev.cdevents.service.deployed.0.2.0`` -> ``dev.cdevents.service.deployed``."""
    match = _VERSIONED.match(type_)
    return match.group("base") if match else type_


#: ``Co-Authored-By: Name <email>`` on a line of its own, as git writes the trailer.
_TRAILER = re.compile(r"^\s*co-authored-by:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def coauthors_in(text: Any) -> list[str]:
    """The co-authors a commit message names (``Name <email>``), at most 10 (DVO-17)."""
    seen: list[str] = []
    for match in _TRAILER.finditer(text if isinstance(text, str) else ""):
        value = match.group(1)[:200]
        if value not in seen:
            seen.append(value)
    return seen[:10]


def _text(value: Any, limit: int = 2000) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        value = value.get("id") or value.get("name") or value.get("url")
        if value is None:
            return None
    return str(value)[:limit]


@dataclass
class Normalized:
    """What the core reads from one event."""

    type: str
    base: str
    kind: str
    trigger: str | None
    source: str
    event_id: str
    time: str
    subject: str | None
    title: str | None = None
    description: str | None = None
    url: str | None = None
    repository: str | None = None
    branch: str | None = None
    target_branch: str | None = None
    number: str | None = None
    commit: str | None = None
    commits: list[dict[str, Any]] = field(default_factory=list)
    pipeline: str | None = None
    environment: str | None = None
    version: str | None = None
    outcome: str | None = None
    actor: str | None = None
    actor_kind: str | None = None
    explicit_keys: list[str] = field(default_factory=list)
    product: str | None = None
    #: NGK-134 (DVO-04): when a run started (a finished event may carry it), which attempt
    #: of the same run it is, and the tests that failed then passed (flaky)
    started_at: str | None = None
    attempt: int | None = None
    flaky: list[str] = field(default_factory=list)
    #: a review's verdict (``approved``, ``changes_requested``...) and a draft PR
    review_state: str | None = None
    draft: bool = False
    #: NGK-135 (DVO-11): a feature flag's key, the share of users it serves on (0-100) and
    #: whether a targeting rule (an audience) serves it on
    flag: str | None = None
    percentage: float | None = None
    audience: bool = False
    provider: str | None = None
    #: NGK-136 (DVO-14, DVO-15): the canonical severity (``critical`` ... ``info``), the
    #: service an incident is about, and what a vulnerability is (identifier = CVE, GHSA or
    #: the tool's id; package and versions; the rule and file of a code finding)
    severity: str | None = None
    service: str | None = None
    package: str | None = None
    package_version: str | None = None
    fixed_version: str | None = None
    identifier: str | None = None
    rule: str | None = None
    file: str | None = None
    scanner: str | None = None
    #: a scan's target and the finding keys it listed (``vulnerability.scanned``)
    target: str | None = None
    present: list[str] = field(default_factory=list)

    def texts(self) -> list[Any]:
        """Where a card key may be written (§4.4): branch, title, body, commit messages."""
        return [
            self.subject if self.kind in ("branch", "feature") else None,
            # a flag key is often written in lower case (ngk-12-checkout)
            self.flag.upper() if self.flag else None,
            self.branch,
            self.title,
            self.description,
            *(c.get("message") for c in self.commits),
        ]

    def summary(self) -> dict[str, Any]:
        """The fields kept for good (the raw payload expires)."""
        data = {
            "title": self.title,
            "url": self.url,
            "repository": self.repository,
            "branch": self.branch,
            "target_branch": self.target_branch,
            "number": self.number,
            "commit": self.commit,
            "commits": [
                {
                    key: value
                    for key, value in (
                        ("id", c.get("id")),
                        ("message", (c.get("message") or "")[:300]),
                        ("time", c.get("time")),
                        # NGK-137 (DVO-17): the trailers sit at the end of the message, past
                        # the 300 characters kept
                        ("coauthors", coauthors_in(c.get("message")) or None),
                    )
                    if value is not None
                }
                for c in self.commits[:50]
            ],
            "pipeline": self.pipeline,
            "environment": self.environment,
            "version": self.version,
            "outcome": self.outcome,
            "actor": self.actor,
            "actor_kind": self.actor_kind,
            "trigger": self.trigger,
            "started_at": self.started_at,
            "attempt": self.attempt,
            "flaky": self.flaky[:50],
            "review_state": self.review_state,
            "draft": self.draft or None,
            "flag": self.flag,
            "percentage": self.percentage,
            "audience": self.audience or None,
            "provider": self.provider,
            "severity": self.severity,
            "service": self.service,
            "package": self.package,
            "package_version": self.package_version,
            "fixed_version": self.fixed_version,
            "identifier": self.identifier,
            "rule": self.rule,
            "file": self.file,
            "scanner": self.scanner,
            "target": self.target,
            "present": self.present[:2000] or None,
        }
        return {key: value for key, value in data.items() if value not in (None, [], "")}


def _version(value: Any) -> str | None:
    text = _text(value, 200)
    if text and text.startswith("pkg:") and "@" in text:
        # A package URL (pkg:oci/nagare@v1.4.2?...) — the version is after the "@".
        text = text.split("@", 1)[1].split("?", 1)[0]
    return text


def _attempt(value: Any) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 10_000 else None


def _names(value: Any) -> list[str]:
    """A list of names from a list (of names or ``{"name": ...}``) or a comma-separated text."""
    if isinstance(value, str):
        value = [part for part in value.split(",") if part.strip()]
    if not isinstance(value, list):
        return []
    out = []
    for item in value[:100]:
        name = _text(item, 300)
        if name:
            out.append(name.strip())
    return out


def normalize(event: dict[str, Any], env_map: Mapping[str, Any] | None = None) -> Normalized:
    """One CloudEvent as the core reads it. ``env_map`` maps the tool's environment names."""
    type_ = str(event.get("type") or "")
    base = base_type(type_)
    kind, trigger = _TYPES.get(base, ("other", None))
    data = event.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            data = {}
    data = data if isinstance(data, dict) else {}
    subject_block = data.get("subject") if isinstance(data.get("subject"), dict) else {}
    content = subject_block.get("content") if isinstance(subject_block, dict) else None
    if not isinstance(content, dict):
        content = data.get("content") if isinstance(data.get("content"), dict) else data
    subject = _text(subject_block.get("id") if subject_block else None, 500) or _text(
        event.get("subject"), 500
    )

    commits = [
        {
            "id": _text(c.get("id"), 100),
            "message": _text(c.get("message"), 2000),
            # NGK-135 (DVO-09): when the commit was written, the start of the change lead time
            "time": _iso(c.get("timestamp") or c.get("time")),
        }
        for c in (content.get("commits") or [])
        if isinstance(c, dict)
    ]
    environment = _text(content.get("environment"), 100)
    if environment and env_map:
        environment = str(env_map.get(environment, environment))
    outcome = _text(content.get("outcome"), 30)
    if kind == "deployment":
        if base == "dev.cdevents.service.rolledback":
            outcome = "rolledback"
        elif outcome not in ("failure", "error"):
            outcome = "success"
        else:
            outcome = "failure"
        trigger = "deployment_succeeded" if outcome == "success" else "deployment_failed"
    elif trigger == "pipeline_finished":
        trigger = "pipeline_succeeded" if outcome == "success" else "pipeline_failed"
    percentage = _percentage(content.get("percentage"))
    audience = bool(content.get("audience")) if kind == "feature" else False
    if kind == "feature":
        # DV40 (09/12/2026): released = served on to everyone (100%) or to a targeted
        # audience; a partial rollout is only shown; turning it off later is a rollback.
        if base.endswith(".rolledback") or outcome in ("rolledback", "off", "disabled"):
            outcome = "rolledback"
        elif outcome == "partial" or (
            outcome != "released" and not audience and percentage is not None and percentage < 100
        ):
            outcome = "partial"
        else:
            outcome = "released"
        trigger = "feature_released" if outcome == "released" else None

    explicit = event.get("nagarecardkeys") or content.get("card_keys")
    if isinstance(explicit, list):
        explicit = ",".join(str(k) for k in explicit)
    title = _text(content.get("title"), 500)
    description = _text(content.get("description"), 4000)
    if not title and description:
        title = description.splitlines()[0][:500]

    return Normalized(
        type=type_,
        base=base,
        kind=kind,
        trigger=trigger,
        source=str(event.get("source") or ""),
        event_id=str(event.get("id") or ""),
        time=_iso(event.get("time")) or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        subject=subject,
        title=title,
        description=description,
        url=_text(content.get("url") or content.get("uri"), 1000),
        repository=_text(content.get("repository"), 300),
        branch=_text(content.get("branch"), 200),
        target_branch=_text(content.get("target_branch") or content.get("targetBranch"), 200),
        number=_text(content.get("number"), 50),
        commit=_text(content.get("commit") or content.get("revision"), 100),
        commits=commits,
        pipeline=_text(content.get("pipelineName") or content.get("pipeline"), 200),
        environment=environment,
        version=_version(content.get("artifactId") or content.get("version")),
        outcome=outcome,
        actor=_text(event.get("nagareactor") or content.get("author"), 200),
        actor_kind=_text(event.get("nagareactorkind"), 10),
        explicit_keys=keys_in(explicit) if explicit else [],
        product=_text(event.get("nagareproduct"), 40),
        started_at=_iso(content.get("started_at") or content.get("startedAt")),
        attempt=_attempt(content.get("attempt") or content.get("runAttempt")),
        flaky=_names(content.get("flaky")),
        review_state=_text(content.get("state") if kind == "change" else None, 40),
        draft=bool(content.get("draft")) if kind == "change" else False,
        flag=_text(content.get("flag") or content.get("flagKey"), 300)
        if kind == "feature"
        else None,
        percentage=percentage if kind == "feature" else None,
        audience=audience,
        provider=_text(content.get("provider"), 60) if kind == "feature" else None,
        severity=severity(content.get("severity") or content.get("priority"))
        if kind in ("incident", "vulnerability")
        else None,
        service=_text(content.get("service"), 200) if kind == "incident" else None,
        package=_text(content.get("package"), 300),
        package_version=_text(content.get("package_version"), 100),
        fixed_version=_text(content.get("fixed_version"), 100),
        identifier=_text(content.get("identifier") or content.get("cve"), 200),
        rule=_text(content.get("rule"), 300),
        file=_text(content.get("file"), 500),
        scanner=_text(content.get("scanner"), 60),
        target=_text(content.get("target"), 500),
        present=_present(_text(content.get("repository"), 300), content.get("present"))
        if kind == "scan"
        else [],
    )


#: Each tool's scale to the canonical one (DVO-14, DVO-15). P1-P5 are PagerDuty's and
#: Opsgenie's priorities; ``fatal``/``error``/``warning`` Sentry's levels; ``page`` and
#: ``warning`` the usual Alertmanager labels; ``urgent`` PagerDuty's urgency ``high``.
_SEVERITY = {
    "critical": "critical",
    "crit": "critical",
    "fatal": "critical",
    "p1": "critical",
    "sev1": "critical",
    "emergency": "critical",
    "page": "critical",
    "blocker": "critical",
    "high": "high",
    "error": "high",
    "p2": "high",
    "sev2": "high",
    "major": "high",
    "urgent": "high",
    "medium": "medium",
    "moderate": "medium",
    "warning": "medium",
    "warn": "medium",
    "p3": "medium",
    "sev3": "medium",
    "minor": "medium",
    "low": "low",
    "p4": "low",
    "sev4": "low",
    "note": "low",
    "info": "info",
    "informational": "info",
    "information": "info",
    "debug": "info",
    "p5": "info",
    "sev5": "info",
    "none": "info",
    "unknown": "medium",
}


def key_of(
    repository: Any,
    package: Any = None,
    identifier: Any = None,
    rule: Any = None,
    file: Any = None,
    fallback: Any = None,
) -> str:
    """What makes two findings the same (Paulo, 10/12/2026): the CVE (or the advisory id)
    in the same package and repository, whatever tool found it; without one, the rule and
    the file in the repository (a code finding: CodeQL)."""
    repo = str(repository or "").strip().lower()
    pkg = str(package or "").strip().lower()
    ident = str(identifier or "").strip().upper()
    if ident and (pkg or not rule):
        return f"{repo}|{pkg}|{ident}"[:600]
    if rule:
        return f"{repo}|rule:{str(rule).strip().lower()}|{str(file or '').strip()}"[:600]
    return f"{repo}|{pkg}|{fallback or ''}"[:600]


def finding_key(n: Normalized) -> str:
    """The finding an event is about (:func:`key_of`)."""
    return key_of(n.repository, n.package, n.identifier, n.rule, n.file, n.subject or n.event_id)


def _present(repository: str | None, items: Any) -> list[str]:
    """The finding keys a scan listed: keys as they are, or ``{identifier, package, rule,
    file}`` items made into keys of the scan's repository."""
    out = []
    for item in (items or [])[:5000] if isinstance(items, list) else []:
        if isinstance(item, dict):
            out.append(
                key_of(
                    repository,
                    _text(item.get("package"), 300),
                    _text(item.get("identifier") or item.get("cve"), 200),
                    _text(item.get("rule"), 300),
                    _text(item.get("file"), 500),
                )
            )
        elif item:
            out.append(str(item)[:600])
    return out


def severity(value: Any, default: str = "high") -> str:
    """The canonical severity of a tool's value; unreadable is ``default``."""
    if isinstance(value, dict):
        value = value.get("id") or value.get("name") or value.get("summary")
    text = str(value or "").strip().lower()
    return _SEVERITY.get(text, default) if text else default


def _percentage(value: Any) -> float | None:
    try:
        number = float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
    return min(100.0, max(0.0, number))


def looks_like_commit(value: str | None) -> bool:
    return bool(value and _SHA.match(value))
