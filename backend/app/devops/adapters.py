"""Native webhooks to CloudEvents (plano DevOps §3.2, DV1): one thin translator per tool.

Only the standard library, like ``mcp/nagare_mcp.py``: the same functions run embedded in
the Nagare (``POST /hooks/{integration}/{source}``), and can be copied into the relay or a
CI step (NGK-141). F1 brought the Git platforms (GitHub, GitLab, Azure DevOps, Bitbucket);
F2 (NGK-134) the independent CI/CD tools (Jenkins, Argo CD, Flux, Tekton, Spinnaker);
F3 (NGK-135) the feature flag tools (LaunchDarkly, Unleash, OpenFeature); F4 (NGK-136) the
incident tools (PagerDuty, Opsgenie, Sentry, Alertmanager/Grafana) and the security
scanners (Dependabot, Snyk, Trivy, CodeQL). The relay and the CLI carry a tool's native
JSON in a ``dev.nagare.ext.native`` CloudEvent and the Nagare translates it here, so the
translators live in one place (``core.expand_native``). Each translator
takes the request headers and the decoded JSON body and returns a list of CloudEvents 1.0
dicts whose ``data`` follows CDEvents (``{"subject": {"id": ..., "content": {...}}}``).
Events the Nagare does not use become an empty list (the hook still answers 202).

The CloudEvent ``id`` comes from the tool's delivery id (``X-GitHub-Delivery``...), so a
redelivery is recognised as a duplicate; without one, from a digest of the body.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

__all__ = ["TRANSLATORS", "cloudevent", "translate"]

SPEC = "1.0"
_V = ".0.2.0"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _h(headers: Mapping[str, str], name: str) -> str:
    """A header, case-insensitively (Starlette's headers already are; plain dicts not)."""
    for key, value in headers.items():
        if key.lower() == name.lower():
            return str(value)
    return ""


def _digest(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:32]


def cloudevent(
    *,
    type_: str,
    source: str,
    event_id: str,
    subject_id: str,
    content: dict[str, Any],
    time: str | None = None,
    extensions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """A structured CloudEvent with a CDEvents-shaped ``data``."""
    event: dict[str, Any] = {
        "specversion": SPEC,
        "id": event_id,
        "source": source,
        "type": type_,
        "time": time or _now(),
        "subject": subject_id,
        "datacontenttype": "application/json",
        "data": {"subject": {"id": subject_id, "content": content}},
    }
    for key, value in (extensions or {}).items():
        if value:
            event[key] = value
    return event


def _branch(ref: str | None) -> str | None:
    if not ref:
        return None
    for prefix in ("refs/heads/", "refs/tags/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _actor_kind(login: str | None, kind: str | None = None) -> str:
    text = f"{login or ''} {kind or ''}".lower()
    return "bot" if "[bot]" in text or text.strip().endswith("bot") else "human"


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------


def _github(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    kind = _h(headers, "X-GitHub-Event")
    # NGK-136: the repository's own webhook may carry its security alerts too.
    if kind == "dependabot_alert":
        return _dependabot(headers, body)
    if kind == "code_scanning_alert":
        return _codeql(headers, body)
    delivery = _h(headers, "X-GitHub-Delivery") or _digest(body)
    repo = body.get("repository") or {}
    full = str(repo.get("full_name") or "")
    source = f"github/{full}" if full else "github"
    repository = {"id": full, "url": repo.get("html_url")}
    sender = (body.get("sender") or {}).get("login")
    ext = {"nagareactor": sender or "", "nagareactorkind": _actor_kind(sender)}

    if kind == "create" and body.get("ref_type") == "branch":
        ref = str(body.get("ref") or "")
        return [
            cloudevent(
                type_="dev.cdevents.branch.created" + _V,
                source=source,
                event_id=delivery,
                subject_id=ref,
                content={"repository": repository, "branch": ref},
                extensions=ext,
            )
        ]
    if kind == "pull_request":
        pr = body.get("pull_request") or {}
        action = body.get("action")
        if action in ("opened", "reopened", "ready_for_review"):
            type_ = "change.created"
        elif action == "closed":
            type_ = "change.merged" if pr.get("merged") else "change.abandoned"
        elif action in ("synchronize", "edited"):
            type_ = "change.updated"
        else:
            return []
        number = str(pr.get("number") or body.get("number") or "")
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=number,
                time=pr.get("merged_at") or pr.get("updated_at"),
                content={
                    "repository": repository,
                    "number": number,
                    "title": pr.get("title"),
                    "description": pr.get("body"),
                    "branch": (pr.get("head") or {}).get("ref"),
                    "target_branch": (pr.get("base") or {}).get("ref"),
                    "url": pr.get("html_url"),
                    "commit": pr.get("merge_commit_sha"),
                    "author": (pr.get("user") or {}).get("login"),
                },
                extensions={
                    **ext,
                    "nagareactorkind": _actor_kind(
                        (pr.get("user") or {}).get("login"), (pr.get("user") or {}).get("type")
                    ),
                },
            )
        ]
    if kind == "pull_request_review" and body.get("action") == "submitted":
        pr = body.get("pull_request") or {}
        number = str(pr.get("number") or "")
        return [
            cloudevent(
                type_="dev.cdevents.change.reviewed" + _V,
                source=source,
                event_id=delivery,
                subject_id=number,
                content={
                    "repository": repository,
                    "number": number,
                    "title": pr.get("title"),
                    "branch": (pr.get("head") or {}).get("ref"),
                    "url": pr.get("html_url"),
                    "state": (body.get("review") or {}).get("state"),
                },
                extensions=ext,
            )
        ]
    if kind == "push":
        branch = _branch(body.get("ref"))
        commits = [
            {"id": c.get("id"), "message": c.get("message"), "url": c.get("url")}
            for c in body.get("commits") or []
        ]
        if not commits or body.get("deleted"):
            return []
        head = body.get("after") or commits[-1]["id"]
        on_default = branch == repo.get("default_branch")
        return [
            cloudevent(
                # On the main branch a push is work incorporated (trunk-based): a merged change.
                type_=(
                    "dev.cdevents.change.merged" if on_default else "dev.nagare.ext.branch.pushed"
                )
                + _V,
                source=source,
                event_id=delivery,
                subject_id=str(head),
                content={
                    "repository": repository,
                    "branch": branch,
                    "target_branch": branch if on_default else None,
                    "title": (commits[-1].get("message") or "").splitlines()[0],
                    "commits": commits,
                    "commit": head,
                    "url": body.get("compare"),
                },
                extensions=ext,
            )
        ]
    if kind == "workflow_run":
        run = body.get("workflow_run") or {}
        action = body.get("action")
        if action == "completed":
            outcome = {"success": "success", "failure": "failure", "cancelled": "cancel"}.get(
                str(run.get("conclusion")), "error"
            )
            type_ = "pipelinerun.finished"
        elif action == "requested":
            outcome, type_ = None, "pipelinerun.started"
        else:
            return []
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=str(run.get("id") or ""),
                time=run.get("updated_at"),
                content={
                    "repository": repository,
                    "pipelineName": run.get("name"),
                    "outcome": outcome,
                    "url": run.get("html_url"),
                    "branch": run.get("head_branch"),
                    "commit": run.get("head_sha"),
                    "title": (run.get("display_title") or ""),
                },
                extensions=ext,
            )
        ]
    if kind == "deployment_status":
        status = body.get("deployment_status") or {}
        deployment = body.get("deployment") or {}
        state = status.get("state")
        if state not in ("success", "failure", "error"):
            return []
        return [
            cloudevent(
                type_="dev.cdevents.service.deployed" + _V,
                source=source,
                event_id=delivery,
                subject_id=str(deployment.get("id") or ""),
                time=status.get("updated_at"),
                content={
                    "repository": repository,
                    "environment": {"id": deployment.get("environment")},
                    "artifactId": deployment.get("ref") or deployment.get("sha"),
                    "commit": deployment.get("sha"),
                    "outcome": "success" if state == "success" else "failure",
                    "url": status.get("environment_url") or status.get("target_url"),
                    "description": deployment.get("description"),
                },
                extensions=ext,
            )
        ]
    return []


# ---------------------------------------------------------------------------
# GitLab
# ---------------------------------------------------------------------------


def _gitlab(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    kind = _h(headers, "X-Gitlab-Event")
    delivery = _h(headers, "X-Gitlab-Event-UUID") or _digest(body)
    project = body.get("project") or {}
    path = str(project.get("path_with_namespace") or "")
    source = f"gitlab/{path}" if path else "gitlab"
    repository = {"id": path, "url": project.get("web_url")}
    user = body.get("user") or {}
    who = user.get("username") or body.get("user_username")
    ext = {"nagareactor": who or "", "nagareactorkind": _actor_kind(who)}

    if kind == "Push Hook":
        branch = _branch(body.get("ref"))
        commits = [
            {"id": c.get("id"), "message": c.get("message"), "url": c.get("url")}
            for c in body.get("commits") or []
        ]
        if not commits:
            return []
        on_default = branch == project.get("default_branch")
        head = body.get("checkout_sha") or body.get("after") or commits[-1]["id"]
        return [
            cloudevent(
                type_=(
                    "dev.cdevents.change.merged" if on_default else "dev.nagare.ext.branch.pushed"
                )
                + _V,
                source=source,
                event_id=delivery,
                subject_id=str(head),
                content={
                    "repository": repository,
                    "branch": branch,
                    "target_branch": branch if on_default else None,
                    "title": (commits[-1].get("message") or "").splitlines()[0],
                    "commits": commits,
                    "commit": head,
                },
                extensions=ext,
            )
        ]
    if kind == "Merge Request Hook":
        mr = body.get("object_attributes") or {}
        type_ = {
            "open": "change.created",
            "reopen": "change.created",
            "merge": "change.merged",
            "close": "change.abandoned",
            "update": "change.updated",
            "approved": "change.reviewed",
        }.get(str(mr.get("action")))
        if type_ is None:
            return []
        number = str(mr.get("iid") or "")
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=number,
                time=mr.get("updated_at"),
                content={
                    "repository": repository,
                    "number": number,
                    "title": mr.get("title"),
                    "description": mr.get("description"),
                    "branch": mr.get("source_branch"),
                    "target_branch": mr.get("target_branch"),
                    "url": mr.get("url"),
                    "commit": mr.get("merge_commit_sha"),
                },
                extensions=ext,
            )
        ]
    if kind == "Pipeline Hook":
        attrs = body.get("object_attributes") or {}
        status = str(attrs.get("status"))
        if status in ("success", "failed", "canceled"):
            outcome = {"success": "success", "failed": "failure", "canceled": "cancel"}[status]
            type_ = "pipelinerun.finished"
        elif status == "running":
            outcome, type_ = None, "pipelinerun.started"
        else:
            return []
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=str(attrs.get("id") or ""),
                content={
                    "repository": repository,
                    "pipelineName": attrs.get("name") or f"pipeline {attrs.get('id')}",
                    "outcome": outcome,
                    "url": attrs.get("url"),
                    "branch": attrs.get("ref"),
                    "commit": attrs.get("sha"),
                    "title": (body.get("commit") or {}).get("title"),
                },
                extensions=ext,
            )
        ]
    if kind == "Deployment Hook":
        status = str(body.get("status"))
        if status not in ("success", "failed"):
            return []
        return [
            cloudevent(
                type_="dev.cdevents.service.deployed" + _V,
                source=source,
                event_id=delivery,
                subject_id=str(body.get("deployment_id") or ""),
                time=body.get("status_changed_at"),
                content={
                    "repository": repository,
                    "environment": {"id": body.get("environment")},
                    "artifactId": body.get("ref"),
                    "commit": body.get("short_sha") or body.get("sha"),
                    "outcome": "success" if status == "success" else "failure",
                    "url": body.get("environment_external_url") or body.get("deployable_url"),
                    "commits": [{"id": body.get("sha"), "message": body.get("commit_title")}],
                },
                extensions=ext,
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Azure DevOps (service hooks)
# ---------------------------------------------------------------------------


def _azure(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    kind = str(body.get("eventType") or "")
    delivery = str(body.get("id") or _digest(body))
    resource = body.get("resource") or {}
    repo = resource.get("repository") or {}
    name = str(repo.get("name") or (repo.get("project") or {}).get("name") or "")
    source = f"azure_devops/{name}" if name else "azure_devops"
    repository = {"id": name, "url": repo.get("remoteUrl")}

    if kind == "git.push":
        refs = resource.get("refUpdates") or [{}]
        branch = _branch(refs[0].get("name"))
        commits = [
            {"id": c.get("commitId"), "message": c.get("comment"), "url": c.get("url")}
            for c in resource.get("commits") or []
        ]
        if not commits:
            return []
        default = _branch(repo.get("defaultBranch"))
        on_default = branch == default
        return [
            cloudevent(
                type_=(
                    "dev.cdevents.change.merged" if on_default else "dev.nagare.ext.branch.pushed"
                )
                + _V,
                source=source,
                event_id=delivery,
                subject_id=str(commits[0]["id"]),
                content={
                    "repository": repository,
                    "branch": branch,
                    "target_branch": branch if on_default else None,
                    "title": (commits[0].get("message") or "").splitlines()[0],
                    "commits": commits,
                    "commit": commits[0]["id"],
                },
            )
        ]
    if kind.startswith("git.pullrequest."):
        status = str(resource.get("status"))
        if kind == "git.pullrequest.created":
            type_ = "change.created"
        elif kind == "git.pullrequest.merged" or (
            status == "completed" and resource.get("mergeStatus") == "succeeded"
        ):
            type_ = "change.merged"
        elif status == "abandoned":
            type_ = "change.abandoned"
        else:
            type_ = "change.updated"
        number = str(resource.get("pullRequestId") or "")
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=number,
                content={
                    "repository": repository,
                    "number": number,
                    "title": resource.get("title"),
                    "description": resource.get("description"),
                    "branch": _branch(resource.get("sourceRefName")),
                    "target_branch": _branch(resource.get("targetRefName")),
                    "url": (resource.get("_links") or {}).get("web", {}).get("href")
                    or resource.get("url"),
                    "commit": (resource.get("lastMergeCommit") or {}).get("commitId"),
                },
            )
        ]
    if kind == "build.complete":
        result = str(resource.get("result"))
        outcome = {"succeeded": "success", "failed": "failure", "canceled": "cancel"}.get(
            result, "error"
        )
        definition = resource.get("definition") or {}
        return [
            cloudevent(
                type_="dev.cdevents.pipelinerun.finished" + _V,
                source=source,
                event_id=delivery,
                subject_id=str(resource.get("id") or ""),
                content={
                    "pipelineName": definition.get("name"),
                    "outcome": outcome,
                    "url": (resource.get("_links") or {}).get("web", {}).get("href"),
                    "branch": _branch(resource.get("sourceBranch")),
                    "commit": resource.get("sourceVersion"),
                },
            )
        ]
    if kind == "ms.vss-release.deployment-completed-event":
        deployment = resource.get("deployment") or {}
        environment = resource.get("environment") or deployment.get("releaseEnvironment") or {}
        status = str(deployment.get("deploymentStatus") or environment.get("status") or "")
        release = deployment.get("release") or resource.get("release") or {}
        return [
            cloudevent(
                type_="dev.cdevents.service.deployed" + _V,
                source=source,
                event_id=delivery,
                subject_id=str(deployment.get("id") or ""),
                content={
                    "environment": {"id": environment.get("name")},
                    "artifactId": release.get("name"),
                    "outcome": "success" if status.lower() == "succeeded" else "failure",
                    "url": (release.get("_links") or {}).get("web", {}).get("href"),
                    "description": release.get("description"),
                },
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Bitbucket Cloud
# ---------------------------------------------------------------------------


def _bitbucket(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    kind = _h(headers, "X-Event-Key")
    delivery = _h(headers, "X-Request-UUID") or _digest(body)
    repo = body.get("repository") or {}
    full = str(repo.get("full_name") or "")
    source = f"bitbucket/{full}" if full else "bitbucket"
    repository = {"id": full, "url": ((repo.get("links") or {}).get("html") or {}).get("href")}
    actor = (body.get("actor") or {}).get("nickname") or (body.get("actor") or {}).get(
        "display_name"
    )
    ext = {"nagareactor": actor or "", "nagareactorkind": _actor_kind(actor)}

    if kind == "repo:push":
        out = []
        main = (repo.get("mainbranch") or {}).get("name")
        for n, change in enumerate((body.get("push") or {}).get("changes") or []):
            new = change.get("new") or {}
            if new.get("type") != "branch":
                continue
            branch = new.get("name")
            commits = [
                {
                    "id": c.get("hash"),
                    "message": c.get("message"),
                    "url": ((c.get("links") or {}).get("html") or {}).get("href"),
                }
                for c in change.get("commits") or []
            ]
            if not commits:
                continue
            on_default = branch == main
            out.append(
                cloudevent(
                    type_=(
                        "dev.cdevents.change.merged"
                        if on_default
                        else "dev.nagare.ext.branch.pushed"
                    )
                    + _V,
                    source=source,
                    event_id=f"{delivery}:{n}",
                    subject_id=str(commits[0]["id"]),
                    content={
                        "repository": repository,
                        "branch": branch,
                        "target_branch": branch if on_default else None,
                        "title": (commits[0].get("message") or "").splitlines()[0],
                        "commits": commits,
                        "commit": commits[0]["id"],
                    },
                    extensions=ext,
                )
            )
        return out
    if kind.startswith("pullrequest:"):
        pr = body.get("pullrequest") or {}
        type_ = {
            "pullrequest:created": "change.created",
            "pullrequest:fulfilled": "change.merged",
            "pullrequest:rejected": "change.abandoned",
            "pullrequest:updated": "change.updated",
            "pullrequest:approved": "change.reviewed",
        }.get(kind)
        if type_ is None:
            return []
        number = str(pr.get("id") or "")
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=number,
                content={
                    "repository": repository,
                    "number": number,
                    "title": pr.get("title"),
                    "description": pr.get("description"),
                    "branch": ((pr.get("source") or {}).get("branch") or {}).get("name"),
                    "target_branch": ((pr.get("destination") or {}).get("branch") or {}).get(
                        "name"
                    ),
                    "url": ((pr.get("links") or {}).get("html") or {}).get("href"),
                    "commit": (pr.get("merge_commit") or {}).get("hash"),
                },
                extensions=ext,
            )
        ]
    if kind in ("repo:commit_status_updated", "repo:commit_status_created"):
        status = body.get("commit_status") or {}
        state = str(status.get("state"))
        if state in ("SUCCESSFUL", "FAILED", "STOPPED"):
            outcome = {"SUCCESSFUL": "success", "FAILED": "failure", "STOPPED": "cancel"}[state]
            type_ = "pipelinerun.finished"
        elif state == "INPROGRESS":
            outcome, type_ = None, "pipelinerun.started"
        else:
            return []
        return [
            cloudevent(
                type_="dev.cdevents." + type_ + _V,
                source=source,
                event_id=delivery,
                subject_id=str(status.get("key") or ""),
                content={
                    "repository": repository,
                    "pipelineName": status.get("name") or status.get("key"),
                    "outcome": outcome,
                    "url": status.get("url"),
                    "branch": (status.get("refname") or None),
                    "commit": ((status.get("commit") or {}).get("hash")),
                },
                extensions=ext,
            )
        ]
    return []


# ---------------------------------------------------------------------------
# F2 (NGK-134, DV9): the independent CI/CD tools — Jenkins, Argo CD, Flux, Tekton, Spinnaker.
# They know nothing of the card: the key comes from the branch, the commit message, or an
# explicit ``cards`` (a build parameter, an annotation, a label) that becomes the
# ``nagarecardkeys`` extension.
# ---------------------------------------------------------------------------


def _keys_ext(value: Any) -> dict[str, str]:
    if isinstance(value, list):
        value = ",".join(str(v) for v in value if v)
    return {"nagarecardkeys": str(value)} if value else {}


def _short(sha: Any) -> str | None:
    text = str(sha or "").strip()
    return text or None


def _jenkins(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """The Notification plugin's JSON (``{"name", "build": {"phase", "status", "scm"...}}``),
    the same shape a pipeline's ``httpRequest`` step can send."""
    build = body.get("build") or {}
    job = str(body.get("name") or body.get("display_name") or "")
    number = str(build.get("number") or "")
    phase = str(build.get("phase") or "").upper()
    if not job or not number or phase not in ("STARTED", "COMPLETED", "FINALIZED"):
        return []
    if phase == "FINALIZED" and build.get("status") is None:
        return []
    scm = build.get("scm") or {}
    params = build.get("parameters") or {}
    branch = _branch(str(scm.get("branch") or params.get("BRANCH_NAME") or "") or None)
    if branch and branch.startswith("origin/"):
        branch = branch[len("origin/") :]
    commits = [
        {"id": c.get("id") or c.get("commitId"), "message": c.get("msg") or c.get("message")}
        for c in scm.get("changes") or []
        if isinstance(c, dict)
    ]
    started = phase == "STARTED"
    status = str(build.get("status") or "").upper()
    outcome = None
    if not started:
        outcome = {
            "SUCCESS": "success",
            "FAILURE": "failure",
            "UNSTABLE": "failure",
            "ABORTED": "cancel",
            "NOT_BUILT": "cancel",
        }.get(status, "error")
    # COMPLETED and FINALIZED tell the same end: one event per build end.
    event_id = f"jenkins/{job}#{number}:{'start' if started else 'end'}"
    stamp = build.get("timestamp")
    started_at = None
    if isinstance(stamp, int | float) and stamp > 0:
        started_at = datetime.fromtimestamp(stamp / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [
        cloudevent(
            type_="dev.cdevents.pipelinerun." + ("started" if started else "finished") + _V,
            source=f"jenkins/{job}",
            event_id=event_id,
            subject_id=f"{job}#{number}",
            content={
                "pipelineName": job,
                "outcome": outcome,
                "url": build.get("full_url") or build.get("url"),
                "branch": branch,
                "commit": _short(scm.get("commit")),
                "commits": commits,
                "repository": {"id": scm.get("url")} if scm.get("url") else None,
                "started_at": started_at,
                "title": f"{job} #{number}",
            },
            extensions=_keys_ext(params.get("NAGARE_CARDS") or params.get("cards")),
        )
    ]


def _argocd(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """An Argo CD Notifications webhook. Either the whole ``app`` (``{{toJson .app}}``) or
    the flat template of docs/API.md §17.10 (``app``, ``phase``, ``revision``...)."""
    app = body.get("app")
    if isinstance(app, dict):
        meta = app.get("metadata") or {}
        status = app.get("status") or {}
        operation = status.get("operationState") or {}
        spec = app.get("spec") or {}
        labels = meta.get("labels") or {}
        annotations = meta.get("annotations") or {}
        name = str(meta.get("name") or "")
        phase = str(operation.get("phase") or "")
        revision = (operation.get("syncResult") or {}).get("revision") or (
            status.get("sync") or {}
        ).get("revision")
        finished = operation.get("finishedAt")
        environment = labels.get("nagare.dev/environment") or (spec.get("destination") or {}).get(
            "namespace"
        )
        repo = (spec.get("source") or {}).get("repoURL")
        version = annotations.get("nagare.dev/version") or revision
        cards = annotations.get("nagare.dev/cards")
        url = body.get("url")
    else:
        name = str(body.get("app") or "")
        phase = str(body.get("phase") or "")
        revision = body.get("revision")
        finished = body.get("finishedAt") or body.get("finished_at")
        environment = body.get("environment") or body.get("namespace")
        repo = body.get("repo")
        version = body.get("version") or revision
        cards = body.get("cards")
        url = body.get("url")
    if not name or phase not in ("Succeeded", "Failed", "Error"):
        return []
    outcome = "success" if phase == "Succeeded" else "failure"
    return [
        cloudevent(
            type_="dev.cdevents.service.deployed" + _V,
            source=f"argocd/{name}",
            event_id=f"argocd/{name}/{revision or '-'}/{phase}/{finished or _digest(body)}",
            subject_id=name,
            time=finished,
            content={
                "environment": {"id": environment} if environment else None,
                "artifactId": version,
                "commit": _short(revision),
                "outcome": outcome,
                "url": url,
                "repository": {"id": repo} if repo else None,
                "description": body.get("message"),
            },
            extensions=_keys_ext(cards),
        )
    ]


_FLUX_OK = {
    "ReconciliationSucceeded",
    "InstallSucceeded",
    "UpgradeSucceeded",
    "TestSucceeded",
}


def _flux(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """A Flux notification-controller event (provider ``generic`` or ``generic-hmac``). The
    Alert's ``eventMetadata`` may name the ``environment`` and the ``cards``."""
    obj = body.get("involvedObject") or {}
    name = str(obj.get("name") or "")
    kind = str(obj.get("kind") or "")
    if not name or kind not in ("Kustomization", "HelmRelease"):
        return []
    severity = str(body.get("severity") or "info")
    reason = str(body.get("reason") or "")
    if severity == "error":
        outcome = "failure"
    elif reason in _FLUX_OK:
        outcome = "success"
    else:
        return []
    meta = body.get("metadata") or {}
    revision = str(meta.get("revision") or "")
    commit = revision.rsplit(":", 1)[-1] if ":" in revision else None
    environment = meta.get("environment") or obj.get("namespace")
    return [
        cloudevent(
            type_="dev.cdevents.service.deployed" + _V,
            source=f"flux/{obj.get('namespace') or '-'}/{kind}/{name}",
            event_id=f"flux/{_digest(body)}",
            subject_id=name,
            time=body.get("timestamp"),
            content={
                "environment": {"id": environment} if environment else None,
                "artifactId": meta.get("version") or revision or None,
                "commit": commit,
                "outcome": outcome,
                "description": body.get("message"),
            },
            extensions=_keys_ext(meta.get("cards")),
        )
    ]


def _tekton(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """Tekton Pipelines' CloudEvents (``dev.tekton.event.pipelinerun.*.v1``), binary (the
    ``ce-*`` headers) or structured. Tekton's own CDEvents (``dev.cdevents.*``) go to the
    generic endpoint as they are."""
    type_ = _h(headers, "ce-type") or str(body.get("type") or "")
    data = body.get("data") if isinstance(body.get("data"), dict) and body.get("type") else body
    run = (data or {}).get("pipelineRun") or (data or {}).get("taskRun")
    if not isinstance(run, dict) or not type_.startswith("dev.tekton.event."):
        return []
    step = type_.split(".")[4] if len(type_.split(".")) > 4 else ""
    if step == "started":
        outcome, cd_type = None, "pipelinerun.started"
    elif step in ("successful", "failed"):
        outcome = "success" if step == "successful" else "failure"
        cd_type = "pipelinerun.finished"
    else:
        return []
    meta = run.get("metadata") or {}
    labels = meta.get("labels") or {}
    annotations = meta.get("annotations") or {}
    status = run.get("status") or {}
    params = {
        str(p.get("name")): p.get("value")
        for p in ((run.get("spec") or {}).get("params") or [])
        if isinstance(p, dict)
    }
    pipeline = (
        labels.get("tekton.dev/pipeline") or labels.get("tekton.dev/task") or meta.get("name")
    )
    uid = str(meta.get("uid") or meta.get("name") or _digest(body))
    event_id = _h(headers, "ce-id") or str(body.get("id") or "") or f"tekton/{uid}/{step}"
    return [
        cloudevent(
            type_="dev.cdevents." + cd_type + _V,
            source=_h(headers, "ce-source") or str(body.get("source") or "tekton"),
            event_id=event_id,
            subject_id=uid,
            time=status.get("completionTime") or status.get("startTime"),
            content={
                "pipelineName": pipeline,
                "outcome": outcome,
                "branch": params.get("revision-branch")
                or params.get("branch")
                or annotations.get("nagare.dev/branch"),
                "commit": _short(params.get("revision") or params.get("git-revision")),
                "started_at": status.get("startTime"),
                "title": meta.get("name"),
            },
            extensions=_keys_ext(annotations.get("nagare.dev/cards") or params.get("cards")),
        )
    ]


def _spinnaker(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """Spinnaker's Echo webhook (``details.type`` = ``orca:pipeline:starting|complete|
    failed``). A pipeline whose trigger parameters name an ``environment`` is a deploy;
    any other is a pipeline run."""
    details = body.get("details") or {}
    kind = str(details.get("type") or "")
    if not kind.startswith("orca:pipeline:"):
        return []
    step = kind.rsplit(":", 1)[-1]
    content = body.get("content") or {}
    execution = content.get("execution") or {}
    trigger = execution.get("trigger") or {}
    params = trigger.get("parameters") or {}
    application = str(details.get("application") or execution.get("application") or "")
    name = str(execution.get("name") or application or "pipeline")
    execution_id = str(execution.get("id") or content.get("executionId") or _digest(body))
    environment = params.get("environment") or params.get("env")
    version = params.get("version") or (trigger.get("buildInfo") or {}).get("number")
    commit = (trigger.get("hash") or params.get("commit")) or None
    cards = params.get("cards") or params.get("NAGARE_CARDS")
    started = execution.get("startTime")
    ended = execution.get("endTime")
    as_iso = lambda ms: (  # noqa: E731 - a local formatter
        datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if isinstance(ms, int | float) and ms > 0
        else None
    )
    if step == "starting":
        if environment:
            return []  # a deploy is told by its end
        return [
            cloudevent(
                type_="dev.cdevents.pipelinerun.started" + _V,
                source=f"spinnaker/{application}",
                event_id=f"spinnaker/{execution_id}/start",
                subject_id=execution_id,
                time=as_iso(started),
                content={"pipelineName": name, "commit": _short(commit), "title": name},
                extensions=_keys_ext(cards),
            )
        ]
    if step not in ("complete", "failed"):
        return []
    outcome = "success" if step == "complete" else "failure"
    if environment:
        return [
            cloudevent(
                type_="dev.cdevents.service.deployed" + _V,
                source=f"spinnaker/{application}",
                event_id=f"spinnaker/{execution_id}/{step}",
                subject_id=application,
                time=as_iso(ended),
                content={
                    "environment": {"id": environment},
                    "artifactId": version,
                    "commit": _short(commit),
                    "outcome": outcome,
                    "description": name,
                },
                extensions=_keys_ext(cards),
            )
        ]
    return [
        cloudevent(
            type_="dev.cdevents.pipelinerun.finished" + _V,
            source=f"spinnaker/{application}",
            event_id=f"spinnaker/{execution_id}/{step}",
            subject_id=execution_id,
            time=as_iso(ended),
            content={
                "pipelineName": name,
                "outcome": outcome,
                "commit": _short(commit),
                "started_at": as_iso(started),
                "title": name,
            },
            extensions=_keys_ext(cards),
        )
    ]


# ---------------------------------------------------------------------------
# F3 (NGK-135, DVO-11): release to the customers by feature flag — LaunchDarkly, Unleash and
# OpenFeature. DV40: a flag is released when it is on in an environment serving the "on"
# value to everyone (100%) or to a targeted audience; a partial rollout is only shown; off
# after being on is a rollback. Every translator says what the environment serves now as
# ``(state, percentage, audience)``, ``state`` in ``released``, ``partial`` or ``off``.
# ---------------------------------------------------------------------------

_KEY = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,7})\b")
_FEATURE_RELEASED = "dev.nagare.ext.feature.released" + _V
_FEATURE_ROLLEDBACK = "dev.nagare.ext.feature.rolledback" + _V

Serving = tuple[str, float | None, bool]
_OFF: Serving = ("off", 0.0, False)


def _flag_keys(*identifiers: Any, texts: tuple[Any, ...] = ()) -> list[str]:
    """Card keys in flag identifiers (a key, a tag: read upper-cased, ``ngk-12-x`` counts)
    and in free texts (as written), in order, without repeats."""
    seen: dict[str, None] = {}
    values = [str(v).upper() for v in identifiers if v] + [str(t) for t in texts if t]
    for value in values:
        for key in _KEY.findall(value):
            seen.setdefault(key, None)
    return list(seen)


def _serving(share: float, audience: bool) -> Serving:
    """DV40 from the share served on to everyone and whether a targeted audience gets it."""
    share = min(100.0, max(0.0, share))
    if share >= 100:
        return ("released", 100.0, False)
    if audience:
        return ("released", share, True)
    if share > 0:
        return ("partial", share, False)
    return _OFF


def _feature_event(
    *,
    serving: Serving,
    before: Serving,
    source: str,
    event_id: str,
    flag: str,
    environment: str,
    content: dict[str, Any],
    time: str | None,
    extensions: dict[str, str],
) -> list[dict[str, Any]]:
    """The canonical feature event for a change of what an environment serves (none when
    nothing changed, or when an off flag stays off)."""
    if serving == before:
        return []
    state, share, audience = serving
    if state == "off":
        if before[0] == "off":
            return []
        type_, outcome, share = _FEATURE_ROLLEDBACK, "rolledback", 0.0
    else:
        type_, outcome = _FEATURE_RELEASED, state
    return [
        cloudevent(
            type_=type_,
            source=source,
            event_id=event_id,
            subject_id=flag,
            time=time,
            content={
                **content,
                "flag": flag,
                "environment": environment,
                "outcome": outcome,
                "percentage": share,
                "audience": audience or None,
            },
            extensions=extensions,
        )
    ]


def _ms_iso(value: Any) -> str | None:
    if isinstance(value, int | float) and value > 0:
        return datetime.fromtimestamp(value / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


# LaunchDarkly ---------------------------------------------------------------


def _ld_on(flag: dict[str, Any], env: dict[str, Any]) -> set[int]:
    """The variations that serve the feature: the ``true`` ones of a boolean flag; of a
    multivariate one, every variation but the off one."""
    variations = flag.get("variations") or []
    values = [v.get("value") if isinstance(v, dict) else v for v in variations]
    if any(isinstance(v, bool) for v in values):
        return {i for i, v in enumerate(values) if v is True}
    off = env.get("offVariation", flag.get("offVariation"))
    return {i for i in range(len(values)) if i != off}


def _ld_share(serve: Any, on: set[int]) -> float:
    """The share (0-100) a ``fallthrough`` or a rule serves on: one variation, or a rollout
    whose weights are in thousandths of a percent (100000 = 100%)."""
    if not isinstance(serve, dict):
        return 0.0
    if serve.get("variation") is not None:
        return 100.0 if serve.get("variation") in on else 0.0
    rollout = serve.get("rollout") or {}
    weights = [w for w in rollout.get("variations") or [] if isinstance(w, dict)]
    return sum(float(w.get("weight") or 0) for w in weights if w.get("variation") in on) / 1000


def _ld_serving(flag: Any, env_key: str) -> Serving:
    if not isinstance(flag, dict):
        return _OFF
    env = (flag.get("environments") or {}).get(env_key)
    if not isinstance(env, dict) or not env.get("on"):
        return _OFF
    on = _ld_on(flag, env)
    fallthrough = env.get("fallthrough", flag.get("fallthrough"))
    rules = env.get("rules", flag.get("rules")) or []
    targets = [
        *(env.get("targets", flag.get("targets")) or []),
        *(env.get("contextTargets", flag.get("contextTargets")) or []),
    ]
    audience = any(_ld_share(r, on) > 0 for r in rules if isinstance(r, dict)) or any(
        t.get("variation") in on and t.get("values")
        for t in targets
        if isinstance(t, dict) and t.get("values") is not None
    )
    return _serving(_ld_share(fallthrough, on), audience)


def _launchdarkly(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """A LaunchDarkly webhook: an audit-log entry (``kind: "flag"``) with the flag before
    (``previousVersion``) and after (``currentVersion``). One event per environment whose
    serving changed."""
    if body.get("kind") != "flag" or not isinstance(body.get("currentVersion"), dict):
        return []
    current = body["currentVersion"]
    previous = body.get("previousVersion") if isinstance(body.get("previousVersion"), dict) else {}
    key = str(current.get("key") or previous.get("key") or "")
    if not key:
        return []
    envs = sorted(
        {*(current.get("environments") or {}), *((previous or {}).get("environments") or {})}
    )
    accesses = body.get("accesses") or []
    resource = str((accesses[0] or {}).get("resource") or "") if accesses else ""
    project = (
        resource.split(":", 1)[0].removeprefix("proj/") if resource.startswith("proj/") else ""
    )
    site = ((body.get("_links") or {}).get("site") or {}).get("href")
    if site and str(site).startswith("/"):
        site = "https://app.launchdarkly.com" + str(site)
    tags = current.get("tags") or []
    name = current.get("name") or body.get("name")
    description = current.get("description")
    member = body.get("member") or {}
    actor = member.get("email") or " ".join(
        str(member.get(k)) for k in ("firstName", "lastName") if member.get(k)
    )
    delivery = str(body.get("_id") or _digest(body))
    out: list[dict[str, Any]] = []
    for env in envs:
        out += _feature_event(
            serving=_ld_serving(current, env),
            before=_ld_serving(previous, env),
            source=f"launchdarkly/{project}" if project else "launchdarkly",
            event_id=f"launchdarkly/{delivery}/{env}",
            flag=key,
            environment=env,
            content={
                "title": name,
                "description": description,
                "url": site,
                "card_keys": _flag_keys(key, *tags, texts=(name, description)) or None,
                "provider": "launchdarkly",
            },
            time=_ms_iso(body.get("date")),
            extensions={"nagareactor": actor, "nagareactorkind": _actor_kind(actor)},
        )
    return out


# Unleash ------------------------------------------------------------------------

_UNLEASH_ROLLOUTS = {
    "flexibleRollout",
    "gradualRolloutUserId",
    "gradualRolloutRandom",
    "gradualRolloutSessionId",
}


def _unleash_serving(strategies: list[Any]) -> Serving:
    """What a set of activation strategies serves (any strategy on turns the flag on). A
    rollout reads its ``rollout``/``percentage`` (100 when missing); constraints, segments
    and the other built-in or custom strategies (``userWithId``...) are an audience."""
    share, audience = 0.0, False
    for strategy in strategies:
        if not isinstance(strategy, dict) or strategy.get("disabled"):
            continue
        name = str(strategy.get("name") or "default")
        params = strategy.get("parameters") or {}
        targeted = bool(strategy.get("constraints") or strategy.get("segments"))
        if name == "default" or name in _UNLEASH_ROLLOUTS:
            try:
                rollout = float(params.get("rollout", params.get("percentage", 100)))
            except (TypeError, ValueError):
                rollout = 100.0
            if targeted:
                audience = audience or rollout > 0
            else:
                share = max(share, rollout)
        else:
            audience = True
    return _serving(share, audience)


def _unleash(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """The Unleash webhook addon's event (``{id, type, createdBy, createdAt, featureName,
    project, environment, data, preData, tags}``). Enabling an environment releases it (the
    strategies, when the event carries them in ``data.strategies``, say how much); a
    strategy added or changed tells what the environment serves now; disabling is a
    rollback. A removed strategy says nothing of the ones left: no event."""
    kind = str(body.get("type") or "")
    flag = str(body.get("featureName") or (body.get("data") or {}).get("name") or "")
    if not flag:
        return []
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    pre = body.get("preData") if isinstance(body.get("preData"), dict) else {}
    environment = str(body.get("environment") or data.get("environment") or "default")
    if kind == "feature-environment-enabled":
        strategies = data.get("strategies")
        now = _unleash_serving(strategies) if isinstance(strategies, list) else _serving(100, False)
        before = _OFF
    elif kind == "feature-environment-disabled":
        now, before = _OFF, ("released", 100.0, False)
    elif kind in ("feature-strategy-add", "feature-strategy-update"):
        now = _unleash_serving([data])
        before = _unleash_serving([pre]) if pre else _OFF
    elif kind in ("feature-updated", "feature-created") and isinstance(data.get("enabled"), bool):
        # The legacy (v3) event: the whole toggle, without environments.
        now = _unleash_serving(data.get("strategies") or []) if data["enabled"] else _OFF
        if isinstance(pre.get("enabled"), bool):
            before = _unleash_serving(pre.get("strategies") or []) if pre["enabled"] else _OFF
        else:
            # Without the toggle as it was, an update that turns it off was on until now.
            on_before = kind == "feature-updated" and now == _OFF
            before = ("released", 100.0, False) if on_before else _OFF
    else:
        return []
    tags = [t.get("value") if isinstance(t, dict) else t for t in body.get("tags") or []]
    description = data.get("description")
    project = str(body.get("project") or data.get("project") or "")
    actor = str(body.get("createdBy") or "")
    return _feature_event(
        serving=now,
        before=before,
        source=f"unleash/{project}" if project else "unleash",
        event_id=f"unleash/{body['id']}" if body.get("id") else f"unleash/{_digest(body)}",
        flag=flag,
        environment=environment,
        content={
            "title": flag,
            "description": description,
            "card_keys": _flag_keys(flag, *tags, texts=(description,)) or None,
            "provider": "unleash",
        },
        time=body.get("createdAt"),
        extensions={"nagareactor": actor, "nagareactorkind": _actor_kind(actor)},
    )


# OpenFeature --------------------------------------------------------------------


def _openfeature(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """OpenFeature has no webhook: the Nagare's own small format, what an app sends when its
    SDK fires ``PROVIDER_CONFIGURATION_CHANGED`` (the event's ``flagsChanged``) or a script
    after a change — ``{"flag", "environment", "state": "on|off|partial", "percentage",
    "audience", "provider", "title", "card_keys", "time", "id"}`` (a list of them, too)."""
    flag = str(body.get("flag") or body.get("flagKey") or "")
    if not flag:
        return []
    state = str(body.get("state") or "on").lower()
    try:
        share = float(body["percentage"]) if body.get("percentage") is not None else None
    except (TypeError, ValueError):
        share = None
    audience = bool(body.get("audience"))
    before: Serving = _OFF
    if state in ("off", "disabled", "rolledback"):
        now: Serving = _OFF
        before = ("released", 100.0, False)
    elif state == "partial":
        now = ("partial", None if share is None else min(100.0, max(0.0, share)), False)
    elif share is None:
        # On, with no share told: to everyone, or to the audience a targeting rule picks.
        now = ("released", None, True) if audience else ("released", 100.0, False)
    else:
        now = _serving(share, audience)
        if now == _OFF:
            return []
    provider = str(body.get("provider") or "openfeature")
    keys = body.get("card_keys") or body.get("cards")
    if isinstance(keys, str):
        keys = [k for k in keys.split(",") if k.strip()]
    title = body.get("title")
    actor = str(body.get("actor") or "")
    return _feature_event(
        serving=now,
        before=before,
        source=f"openfeature/{provider}",
        event_id=str(body.get("id") or f"openfeature/{_digest(body)}"),
        flag=flag,
        environment=str(body.get("environment") or "default"),
        content={
            "title": title,
            "description": body.get("description"),
            "url": body.get("url"),
            "card_keys": [str(k).strip().upper() for k in keys]
            if isinstance(keys, list) and keys
            else _flag_keys(flag, texts=(title,)) or None,
            "provider": provider,
        },
        time=body.get("time"),
        extensions={"nagareactor": actor, "nagareactorkind": _actor_kind(actor) if actor else ""},
    )


# ---------------------------------------------------------------------------
# F4 (NGK-136, DV9): incidents — PagerDuty, Opsgenie, Sentry, Alertmanager/Grafana — and
# security — Dependabot, Snyk, Trivy, CodeQL. An incident is ``incident.detected`` or
# ``.resolved`` with the environment, the service and the severity as the tool says them
# (the core maps the severity); a finding is ``vulnerability.found``, ``.fixed`` or
# ``.dismissed`` with the identifier (CVE first), package, repository, rule and file that
# make it the same finding whatever tool told it.
# ---------------------------------------------------------------------------

_INCIDENT = "dev.cdevents.incident.{}" + _V
_VULN = "dev.nagare.ext.vulnerability.{}" + _V


def _incident(
    *,
    stage: str,
    source: str,
    event_id: str,
    subject_id: str,
    title: str | None,
    environment: Any,
    service: Any,
    severity: Any,
    url: Any,
    time: Any,
    description: Any = None,
    keys: Any = None,
    actor: str | None = None,
) -> dict[str, Any]:
    return cloudevent(
        type_=_INCIDENT.format(stage),
        source=source,
        event_id=event_id,
        subject_id=subject_id,
        content={
            "title": title,
            "description": description,
            "environment": {"id": str(environment)} if environment else None,
            "service": {"id": str(service)} if service else None,
            "severity": severity,
            "url": url,
        },
        time=_ms_iso(time) or (str(time) if time else None),
        extensions={
            **_keys_ext(keys),
            "nagareactor": actor or "",
            "nagareactorkind": "bot",
        },
    )


def _pagerduty(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """PagerDuty V3 webhook (``{"event": {"event_type": "incident.triggered", "data": ...}}``).
    The priority (P1-P5) is the severity; without one, the urgency (high, low)."""
    event = body.get("event") if isinstance(body.get("event"), dict) else {}
    kind = str(event.get("event_type") or "")
    stage = {
        "incident.triggered": "detected",
        "incident.reopened": "detected",
        "incident.priority_updated": "detected",
        "incident.resolved": "resolved",
    }.get(kind)
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if stage is None or data.get("type") not in (None, "incident"):
        return []
    number = data.get("id") or data.get("number")
    if not number:
        return []
    service = data.get("service") if isinstance(data.get("service"), dict) else {}
    priority = data.get("priority") if isinstance(data.get("priority"), dict) else {}
    urgency = {"high": "high", "low": "low"}.get(str(data.get("urgency") or ""))
    agent = event.get("agent") if isinstance(event.get("agent"), dict) else {}
    title = data.get("title") or data.get("summary")
    return [
        _incident(
            stage=stage,
            source="pagerduty",
            event_id=f"pagerduty/{event.get('id') or _digest(body)}",
            subject_id=f"pagerduty/{number}",
            title=title,
            environment=None,
            service=service.get("summary") or service.get("name"),
            severity=priority.get("summary") or urgency,
            url=data.get("html_url"),
            time=event.get("occurred_at"),
            keys=_KEY.findall(str(title or "")),
            actor=str(agent.get("summary") or ""),
        )
    ]


def _tag(tags: Any, name: str) -> str | None:
    """``env:prod`` style tags (Opsgenie, Sentry ``[["environment", "prod"]]``)."""
    for tag in tags or []:
        if isinstance(tag, (list, tuple)) and len(tag) == 2 and str(tag[0]).lower() == name:
            return str(tag[1])
        if isinstance(tag, str) and ":" in tag:
            key, value = tag.split(":", 1)
            if key.strip().lower() == name:
                return value.strip()
    return None


def _opsgenie(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """Opsgenie's Webhook integration (``{"action": "Create", "alert": {...}}``): Create and
    a priority change open, Close resolves. Environment and service from the alert's
    details (``environment``, ``service``) or tags (``env:prod``, ``service:api``)."""
    action = str(body.get("action") or "")
    stage = {"Create": "detected", "UpdatePriority": "detected", "Close": "resolved"}.get(action)
    alert = body.get("alert") if isinstance(body.get("alert"), dict) else {}
    alert_id = alert.get("alertId") or alert.get("alias")
    if stage is None or not alert_id:
        return []
    details = alert.get("details") if isinstance(alert.get("details"), dict) else {}
    tags = alert.get("tags") or []
    title = alert.get("message")
    stamp = alert.get("updatedAt") or alert.get("createdAt")
    return [
        _incident(
            stage=stage,
            source="opsgenie",
            event_id=f"opsgenie/{alert_id}/{action}/{stamp or _digest(body)}",
            subject_id=f"opsgenie/{alert_id}",
            title=title,
            description=alert.get("description"),
            environment=details.get("environment")
            or details.get("env")
            or _tag(tags, "env")
            or _tag(tags, "environment"),
            service=details.get("service") or _tag(tags, "service") or alert.get("entity"),
            severity=alert.get("priority"),
            url=details.get("url"),
            time=stamp,
            keys=details.get("nagare_cards") or _KEY.findall(" ".join(map(str, [title, *tags]))),
            actor=str(alert.get("username") or ""),
        )
    ]


def _sentry(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """Sentry's integration webhooks (``Sentry-Hook-Resource``): an issue created or
    unresolved opens, resolved (or archived) resolves; an issue alert (``event_alert``)
    opens the issue with its environment; a metric alert opens at ``critical``/``warning``
    and resolves at ``resolved``. The Sentry project is the service."""
    resource = _h(headers, "Sentry-Hook-Resource")
    action = str(body.get("action") or "")
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    request_id = _h(headers, "Request-ID") or _digest(body)
    if resource == "issue":
        issue = data.get("issue") if isinstance(data.get("issue"), dict) else {}
        stage = {
            "created": "detected",
            "unresolved": "detected",
            "resolved": "resolved",
            "archived": "resolved",
            "ignored": "resolved",
        }.get(action)
        if stage is None or not issue.get("id"):
            return []
        project = issue.get("project") if isinstance(issue.get("project"), dict) else {}
        title = issue.get("title")
        when = issue.get("lastSeen") if stage == "detected" else None
        return [
            _incident(
                stage=stage,
                source="sentry",
                event_id=f"sentry/{request_id}",
                subject_id=f"sentry/{issue['id']}",
                title=f"{issue.get('shortId')}: {title}" if issue.get("shortId") else title,
                environment=None,
                service=project.get("slug") or project.get("name"),
                severity=issue.get("level"),
                url=issue.get("permalink") or issue.get("web_url"),
                time=when,
                keys=_KEY.findall(str(title or "")),
            )
        ]
    if resource == "event_alert":
        event = data.get("event") if isinstance(data.get("event"), dict) else {}
        issue_id = event.get("issue_id")
        if action != "triggered" or not issue_id:
            return []
        title = event.get("title")
        return [
            _incident(
                stage="detected",
                source="sentry",
                event_id=f"sentry/{request_id}",
                subject_id=f"sentry/{issue_id}",
                title=title,
                environment=event.get("environment") or _tag(event.get("tags"), "environment"),
                service=event.get("project_slug") or event.get("project"),
                severity=event.get("level"),
                url=event.get("web_url") or event.get("issue_url"),
                time=event.get("datetime"),
                keys=_KEY.findall(str(title or "")),
            )
        ]
    if resource == "metric_alert":
        alert = data.get("metric_alert") if isinstance(data.get("metric_alert"), dict) else {}
        rule = alert.get("alert_rule") if isinstance(alert.get("alert_rule"), dict) else {}
        stage = {"critical": "detected", "warning": "detected", "resolved": "resolved"}.get(action)
        if stage is None or not alert.get("id"):
            return []
        title = data.get("description_title") or rule.get("name")
        when = alert.get("date_closed") if stage == "resolved" else alert.get("date_detected")
        projects = rule.get("projects") or []
        return [
            _incident(
                stage=stage,
                source="sentry",
                event_id=f"sentry/{request_id}",
                subject_id=f"sentry/metric/{alert['id']}",
                title=title,
                environment=rule.get("environment"),
                service=projects[0] if projects else None,
                severity=action if stage == "detected" else None,
                url=data.get("web_url"),
                time=when,
                keys=_KEY.findall(str(title or "")),
            )
        ]
    return []


def _alertmanager(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """The Alertmanager webhook (version 4), the same shape Grafana's contact point sends:
    each ``firing`` alert opens, ``resolved`` resolves. Environment from the label
    ``environment``/``env``, service from ``service``/``job``, severity from ``severity``,
    cards from ``nagare_cards`` (label or annotation). The id is the relay's, so the same
    alert through both is one event."""
    alerts = body.get("alerts")
    if not isinstance(alerts, list):
        return []
    events = []
    for alert in alerts[:_MAX_ITEMS]:
        if not isinstance(alert, dict):
            continue
        labels = alert.get("labels") if isinstance(alert.get("labels"), dict) else {}
        notes = alert.get("annotations") if isinstance(alert.get("annotations"), dict) else {}
        resolved = str(alert.get("status") or body.get("status") or "firing").lower() == "resolved"
        stage = "resolved" if resolved else "detected"
        name = labels.get("alertname") or "alert"
        fingerprint = alert.get("fingerprint") or _digest(labels)[:16]
        starts = alert.get("startsAt") or ""
        summary = notes.get("summary") or notes.get("description") or ""
        keys = ",".join(
            str(v) for v in (labels.get("nagare_cards"), notes.get("nagare_cards")) if v
        )
        events.append(
            _incident(
                stage=stage,
                source="alertmanager",
                event_id=f"alertmanager/{fingerprint}/{starts}/{stage}",
                subject_id=str(fingerprint),
                title=f"{name}: {summary}" if summary else name,
                description=notes.get("description"),
                environment=labels.get("environment") or labels.get("env"),
                service=labels.get("service") or labels.get("job"),
                severity=labels.get("severity"),
                url=alert.get("generatorURL") or body.get("externalURL"),
                time=alert.get("endsAt") if resolved else starts,
                keys=keys or None,
            )
        )
    return events


def _vulnerability(
    *,
    stage: str,
    source: str,
    event_id: str,
    subject_id: str,
    scanner: str,
    repository: str | None,
    identifier: Any,
    package: Any,
    severity: Any,
    title: Any,
    url: Any,
    time: Any,
    rule: Any = None,
    file: Any = None,
    package_version: Any = None,
    fixed_version: Any = None,
    description: Any = None,
    target: Any = None,
) -> dict[str, Any]:
    return cloudevent(
        type_=_VULN.format(stage),
        source=source,
        event_id=event_id,
        subject_id=subject_id,
        content={
            "title": title,
            "description": (str(description)[:2000] if description else None),
            "repository": {"id": repository} if repository else None,
            "identifier": identifier,
            "package": package,
            "package_version": package_version,
            "fixed_version": fixed_version,
            "rule": rule,
            "file": file,
            "severity": severity,
            "url": url,
            "scanner": scanner,
            "target": target,
        },
        time=_ms_iso(time) or (str(time) if time else None),
        extensions={"nagareactorkind": "bot"},
    )


_GITHUB_ALERT_STAGE = {
    "created": "found",
    "reopened": "found",
    "reintroduced": "found",
    "auto_reopened": "found",
    "reopened_by_user": "found",
    "appeared_in_branch": "found",
    "fixed": "fixed",
    "dismissed": "dismissed",
    "auto_dismissed": "dismissed",
    "closed_by_user": "dismissed",
}


def _dependabot(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """GitHub's ``dependabot_alert`` webhook. The CVE is the identifier (else the GHSA)."""
    if _h(headers, "X-GitHub-Event") not in ("", "dependabot_alert"):
        return []
    stage = _GITHUB_ALERT_STAGE.get(str(body.get("action") or ""))
    alert = body.get("alert") if isinstance(body.get("alert"), dict) else {}
    if stage is None or not alert.get("number"):
        return []
    repo = str((body.get("repository") or {}).get("full_name") or "")
    advisory = alert.get("security_advisory") or {}
    vulnerability = alert.get("security_vulnerability") or {}
    dependency = alert.get("dependency") or {}
    package = (dependency.get("package") or vulnerability.get("package") or {}).get("name")
    patched = (vulnerability.get("first_patched_version") or {}).get("identifier")
    when = (
        {
            "fixed": alert.get("fixed_at"),
            "dismissed": alert.get("dismissed_at") or alert.get("auto_dismissed_at"),
        }.get(stage)
        or alert.get("updated_at")
        or alert.get("created_at")
    )
    return [
        _vulnerability(
            stage=stage,
            source=f"github/{repo}" if repo else "github",
            event_id=_h(headers, "X-GitHub-Delivery") or f"dependabot/{_digest(body)}",
            subject_id=f"dependabot/{repo}#{alert['number']}",
            scanner="dependabot",
            repository=repo or None,
            identifier=advisory.get("cve_id") or advisory.get("ghsa_id"),
            package=package,
            severity=vulnerability.get("severity") or advisory.get("severity"),
            title=advisory.get("summary"),
            description=advisory.get("description"),
            url=alert.get("html_url"),
            time=when,
            file=dependency.get("manifest_path"),
            fixed_version=patched,
        )
    ]


def _codeql(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """GitHub's ``code_scanning_alert`` webhook (CodeQL and any SARIF tool on code
    scanning). No CVE: the rule and the file make the finding."""
    if _h(headers, "X-GitHub-Event") not in ("", "code_scanning_alert"):
        return []
    stage = _GITHUB_ALERT_STAGE.get(str(body.get("action") or ""))
    alert = body.get("alert") if isinstance(body.get("alert"), dict) else {}
    if stage is None or not alert.get("number"):
        return []
    repo = str((body.get("repository") or {}).get("full_name") or "")
    rule = alert.get("rule") or {}
    instance = alert.get("most_recent_instance") or {}
    location = instance.get("location") or {}
    tool = str((alert.get("tool") or {}).get("name") or "CodeQL")
    level = rule.get("security_severity_level") or {
        "error": "high",
        "warning": "medium",
        "note": "low",
    }.get(str(rule.get("severity") or ""), rule.get("severity"))
    when = (
        {"fixed": alert.get("fixed_at"), "dismissed": alert.get("dismissed_at")}.get(stage)
        or alert.get("updated_at")
        or alert.get("created_at")
    )
    return [
        _vulnerability(
            stage=stage,
            source=f"github/{repo}" if repo else "github",
            event_id=_h(headers, "X-GitHub-Delivery") or f"codeql/{_digest(body)}",
            subject_id=f"codeql/{repo}#{alert['number']}",
            scanner="codeql" if tool.lower() == "codeql" else tool.lower()[:40],
            repository=repo or None,
            identifier=None,
            package=None,
            severity=level,
            title=rule.get("description") or rule.get("name") or rule.get("id"),
            url=alert.get("html_url"),
            time=when,
            rule=rule.get("id"),
            file=location.get("path"),
        )
    ]


def _snyk_repo(project: dict[str, Any]) -> str | None:
    """``org/repo:package.json`` (Snyk's name for an imported project) -> ``org/repo``."""
    name = str(project.get("name") or "")
    return name.split(":", 1)[0] or None if name else None


def _snyk(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """Snyk's ``project_snapshot`` webhook: ``newIssues`` are found, ``removedIssues``
    fixed. Only vulnerabilities (not license issues)."""
    if not _h(headers, "X-Snyk-Event").startswith("project_snapshot") and "newIssues" not in body:
        return []
    project = body.get("project") if isinstance(body.get("project"), dict) else {}
    repo = _snyk_repo(project)
    target = str(project.get("name") or "") or None
    digest = _digest(body)
    events = []
    for field_name, stage in (("newIssues", "found"), ("removedIssues", "fixed")):
        for issue in (body.get(field_name) or [])[:_MAX_ITEMS]:
            if not isinstance(issue, dict) or issue.get("issueType", "vuln") != "vuln":
                continue
            data = issue.get("issueData") if isinstance(issue.get("issueData"), dict) else {}
            ids = data.get("identifiers") if isinstance(data.get("identifiers"), dict) else {}
            cves = ids.get("CVE") or []
            snyk_id = issue.get("id") or data.get("id")
            versions = issue.get("pkgVersions") or []
            fixed_in = (issue.get("fixInfo") or {}).get("fixedIn") or []
            events.append(
                _vulnerability(
                    stage=stage,
                    source=f"snyk/{project.get('id') or repo or 'project'}",
                    event_id=f"snyk/{digest}/{snyk_id}/{stage}",
                    subject_id=f"snyk/{project.get('id')}/{snyk_id}",
                    scanner="snyk",
                    repository=repo,
                    identifier=(cves[0] if cves else snyk_id),
                    package=issue.get("pkgName"),
                    package_version=versions[0] if versions else None,
                    fixed_version=fixed_in[0] if fixed_in else None,
                    severity=data.get("severity"),
                    title=data.get("title"),
                    description=data.get("description"),
                    url=data.get("url") or project.get("browseUrl"),
                    time=None,
                    target=target,
                )
            )
    return events


def _trivy_repo(headers: Mapping[str, str], body: dict[str, Any]) -> str | None:
    given = _h(headers, "X-Nagare-Repository")
    if given:
        return given
    meta = body.get("Metadata") if isinstance(body.get("Metadata"), dict) else {}
    url = str(meta.get("RepoURL") or "")
    if url:
        text = url.split("://", 1)[-1].removesuffix(".git")
        return text.split("/", 1)[1] if "/" in text else text
    return str(body.get("ArtifactName") or "") or None


def _trivy(headers: Mapping[str, str], body: dict[str, Any]) -> list[dict[str, Any]]:
    """A Trivy JSON report (``trivy … --format json``), posted by a CI step: each
    vulnerability is found, and the whole report is one scan of its target, so what the
    tool had found there before and no longer lists is fixed. The repository comes from
    ``X-Nagare-Repository``, the report's ``RepoURL`` or the artifact name."""
    results = body.get("Results")
    if not isinstance(results, list):
        return []
    repo = _trivy_repo(headers, body)
    target = str(body.get("ArtifactName") or "") or None
    created = body.get("CreatedAt") or _h(headers, "X-Nagare-Time") or _now()
    scan_id = _h(headers, "X-Nagare-Scan-Id") or _digest(body)
    events, present = [], []
    for result in results:
        if not isinstance(result, dict):
            continue
        for vuln in (result.get("Vulnerabilities") or [])[:2000]:
            if not isinstance(vuln, dict) or not vuln.get("VulnerabilityID"):
                continue
            ident, package = vuln["VulnerabilityID"], vuln.get("PkgName")
            present.append({"identifier": ident, "package": package})
            events.append(
                _vulnerability(
                    stage="found",
                    source=f"trivy/{repo or target or 'scan'}",
                    event_id=f"trivy/{scan_id}/{ident}/{package}/{result.get('Target')}",
                    subject_id=f"trivy/{repo}/{package}/{ident}",
                    scanner="trivy",
                    repository=repo,
                    identifier=ident,
                    package=package,
                    package_version=vuln.get("InstalledVersion"),
                    fixed_version=vuln.get("FixedVersion"),
                    severity=vuln.get("Severity"),
                    title=vuln.get("Title") or ident,
                    description=vuln.get("Description"),
                    url=vuln.get("PrimaryURL"),
                    time=created,
                    file=result.get("Target"),
                    target=target,
                )
            )
    events.append(
        cloudevent(
            type_=_VULN.format("scanned"),
            source=f"trivy/{repo or target or 'scan'}",
            event_id=f"trivy/{scan_id}/scanned",
            subject_id=f"trivy/{repo}/{target}",
            content={
                "repository": {"id": repo} if repo else None,
                "target": target,
                "scanner": "trivy",
                "present": present,
            },
            time=_ms_iso(created) or str(created),
            extensions={"nagareactorkind": "bot"},
        )
    )
    return events


TRANSLATORS: dict[str, Callable[[Mapping[str, str], dict[str, Any]], list[dict[str, Any]]]] = {
    "github": _github,
    "gitlab": _gitlab,
    "azure_devops": _azure,
    "bitbucket": _bitbucket,
    "jenkins": _jenkins,
    "argocd": _argocd,
    "flux": _flux,
    "tekton": _tekton,
    "spinnaker": _spinnaker,
    "launchdarkly": _launchdarkly,
    "unleash": _unleash,
    "openfeature": _openfeature,
    "pagerduty": _pagerduty,
    "opsgenie": _opsgenie,
    "sentry": _sentry,
    "alertmanager": _alertmanager,
    "dependabot": _dependabot,
    "snyk": _snyk,
    "trivy": _trivy,
    "codeql": _codeql,
}
#: Sources whose body may be a JSON list of items, each translated on its own.
_LIST_SOURCES = ("openfeature",)
_MAX_ITEMS = 100


def translate(source: str, headers: Mapping[str, str], body: Any) -> list[dict[str, Any]]:
    """The CloudEvents for one native webhook of ``source`` (unknown kinds: none)."""
    translator = TRANSLATORS.get(source)
    if translator is None:
        return []
    if isinstance(body, list) and source in _LIST_SOURCES:
        return [
            event
            for item in body[:_MAX_ITEMS]
            if isinstance(item, dict)
            for event in translator(headers, item)
        ]
    if not isinstance(body, dict):
        return []
    return translator(headers, body)
