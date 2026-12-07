"""Native webhooks to CloudEvents (plano DevOps §3.2, DV1): one thin translator per tool.

Only the standard library, like ``mcp/nagare_mcp.py``: the same functions run embedded in
the Nagare (``POST /hooks/{integration}/{source}``), and can be copied into the relay or a
CI step (NGK-141). Each translator takes the request headers and the decoded JSON body and
returns a list of CloudEvents 1.0 dicts whose ``data`` follows CDEvents
(``{"subject": {"id": ..., "content": {...}}}``). Events the Nagare does not use become an
empty list (the hook still answers 202).

The CloudEvent ``id`` comes from the tool's delivery id (``X-GitHub-Delivery``...), so a
redelivery is recognised as a duplicate; without one, from a digest of the body.
"""

from __future__ import annotations

import hashlib
import json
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


TRANSLATORS: dict[str, Callable[[Mapping[str, str], dict[str, Any]], list[dict[str, Any]]]] = {
    "github": _github,
    "gitlab": _gitlab,
    "azure_devops": _azure,
    "bitbucket": _bitbucket,
}


def translate(source: str, headers: Mapping[str, str], body: Any) -> list[dict[str, Any]]:
    """The CloudEvents for one native webhook of ``source`` (unknown kinds: none)."""
    translator = TRANSLATORS.get(source)
    if translator is None or not isinstance(body, dict):
        return []
    return translator(headers, body)
