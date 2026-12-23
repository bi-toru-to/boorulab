"""The tools that save, and what plans and follows a save: plan_save and save_posts,
plan_collection and run_collection, job_status and cancel_job.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .. import Service
from .registry import ToolContext, ToolError, tool
from .inputs import CollectionIn, CollectionRunIn, JobIdIn, JobIn, SaveIn, SaveRunIn
from .answers import _confirmation, _database_only, _read, _size, _stale, _with_notes


def _save_payload(args: SaveIn) -> dict[str, Any]:
    images = None
    if args.resize_to or args.image_format != "same":
        images = {
            "max_short_side": args.resize_to,
            "delete_original": True,
            "ext": "same" if args.image_format == "same" else "." + args.image_format,
        }
    return {
        "db": args.db,
        "dest": args.folder,
        "filename": args.names,
        "subdir": args.subfolders,
        "tag_files": args.tag_files,
        "skip_obtained": args.leave_out_saved,
        "images": images,
    }


def _not_started(answer: bool | None, question: str) -> dict[str, Any]:
    """Why a run did not start, in words the model can pass on: the user's no is theirs;
    a question closed unanswered may never have been shown to them."""
    if answer is False:
        reason = (
            "the user answered no to BooruLab's own question (not the chat app's approval "
            "of the tool call): nothing was saved"
        )
    else:
        reason = (
            "the chat app closed BooruLab's question without an answer, perhaps without "
            "showing it: do not tell the user they said no. Nothing was saved"
        )
    return {"started": False, "question": question, "reason": reason}


def _save_folder(svc: Service, args: SaveIn, ctx: ToolContext) -> Path:
    """The folder a save goes into, refused unless it is inside the database's folder or
    one the user allowed: a model picks it, and must not write anywhere else."""
    root = svc.root(args.db)
    folder = Path(args.folder).expanduser()
    folder = (folder if folder.is_absolute() else root / folder).resolve()
    allowed = [root.resolve(), *(Path(r).expanduser().resolve() for r in ctx.save_roots)]
    if not any(folder.is_relative_to(a) for a in allowed):
        if not ctx.can_save:
            raise ToolError(
                f"saving is not allowed on this server, and {folder} is outside the "
                f"folders a save could go into ({', '.join(str(a) for a in allowed)}): "
                "the user can allow both (boorulab mcp --allow-save --save-root DIR)"
            )
        raise ToolError(
            f"{folder} is outside the folders a save may go into "
            f"({', '.join(str(a) for a in allowed)}): choose one inside them, or "
            "ask the user to allow another (boorulab mcp --save-root DIR)"
        )
    return folder


#: What a plan says where it cannot be run, in place of its confirmation.
_SAVING_OFF = (
    "not allowed on this server, so this plan cannot be run here: the user can allow "
    "saving (boorulab mcp --allow-save)"
)


def _runnable(out: dict[str, Any], ctx: ToolContext, confirmation: str) -> dict[str, Any]:
    """A plan with its confirmation, or with why it cannot be run here."""
    if not ctx.can_save:
        out["saving"] = _SAVING_OFF
    elif out.get("posts"):
        out["confirmation"] = confirmation
    return out


def _save_plan(
    svc: Service, args: SaveIn, ctx: ToolContext
) -> tuple[dict[str, Any], dict[str, Any]]:
    _database_only(args.db, "saving")
    folder = _save_folder(svc, args, ctx)
    query, notes, text = _read(svc, args.db, args.search)
    payload = {**_save_payload(args), "dest": str(folder), "query": query}
    if args.also:
        payload |= {
            "dbs": list(args.also),
            "combine": args.combine,
            "prefer": args.prefer,
            "shape_across": args.shape_across,
            "text": text,
        }
    return payload, _with_notes(svc.call("save_plan", payload), notes)


def _plan_words(plan: dict[str, Any]) -> dict[str, Any]:
    batches = plan.get("batches") or []
    # A save's folder; a collection's batch's, when it has one, else the collection's.
    folder = plan.get("output_dir")
    if folder is None:
        folder = batches[0].get("dest") if len(batches) == 1 else None
        folder = folder or plan.get("folder")
    out = {
        "posts": plan["posts"],
        "size": _size(plan.get("bytes")),
        "folder": folder,
    }
    sites = {db: n for b in batches for db, n in (b.get("sites") or {}).items() if n}
    if sites:
        out["from_each_site"] = sites
    left = sum(b.get("already_obtained") or 0 for b in batches)
    if left:
        out["left_out_as_saved_before"] = left
    if len(batches) > 1:
        out["batches"] = [
            {
                "name": b["name"],
                "posts": b["posts"],
                "size": _size(b.get("bytes")),
                "folder": b.get("dest"),
            }
            for b in batches
        ]
    out["steps"] = [f"{s['name']}: {s['summary']}" for s in plan.get("stages", [])]
    warnings = [
        d.get("message", str(d)) if isinstance(d, dict) else str(d)
        for d in plan.get("diagnostics") or []
    ]
    if warnings:
        out["warnings"] = warnings
    if plan.get("examples"):
        out["examples"] = plan["examples"][:3]
    if plan.get("notes"):
        out["notes"] = plan["notes"]
    return out


@tool("plan_save", SaveIn, title="Plan a save")
def _plan_save(svc: Service, args: SaveIn, ctx: ToolContext) -> dict[str, Any]:
    """What saving a search's posts into a folder would do, doing nothing: how many
    posts, how much to download, where, file names, and the steps. Show this to the user;
    if they agree, save_posts with the same arguments and the confirmation given here.
    To save only some, end the search with limit:N, the first N in its order: newest
    first when it names none, as find_posts lists them (order:score limit:10 is the ten
    best)."""
    _, plan = _save_plan(svc, args, ctx)
    return _runnable(_plan_words(plan), ctx, _confirmation("save", args, plan))


@tool("save_posts", SaveRunIn, title="Save posts", writes=True, open_world=True)
def _save_posts(svc: Service, args: SaveRunIn, ctx: ToolContext) -> dict[str, Any]:
    """Save a search's posts into a folder, as plan_save planned it: only with that
    plan's confirmation, after the user agreed to it. Starts a job and returns its id;
    job_status follows it. A save stopped part way goes on where it was when run again."""
    payload, plan = _save_plan(svc, args, ctx)
    if args.confirmation != _confirmation("save", args, plan):
        raise _stale("save")
    words = _plan_words(plan)
    question = f"Save {plan['posts']:,} posts ({words['size']}) into {words['folder']}?"
    answer = ctx.ask(question)
    if not answer:
        return _not_started(answer, question)
    job = svc.call("save", payload)
    return {
        "started": True,
        "job": job["id"],
        "title": job["title"],
        "folder": job.get("folder"),
        "next": "job_status with this id shows how it goes",
    }


@tool("plan_collection", CollectionIn, title="Plan a collection's run")
def _plan_collection(svc: Service, args: CollectionIn, ctx: ToolContext) -> dict[str, Any]:
    """What running a collection would do, doing nothing: each batch's posts, size and
    folder, and the steps. Show this to the user; if they agree, run_collection with the
    confirmation given here."""
    _database_only(args.db, "collections")
    plan = svc.call("profile_plan", {"db": args.db, "name": args.name, "only": args.only})
    return _runnable(_plan_words(plan), ctx, _confirmation("collection", args, plan))


@tool("run_collection", CollectionRunIn, title="Run a collection", writes=True, open_world=True)
def _run_collection(svc: Service, args: CollectionRunIn, ctx: ToolContext) -> dict[str, Any]:
    """Run a collection, as plan_collection planned it: only with that plan's
    confirmation, after the user agreed to it. Starts a job and returns its id."""
    _database_only(args.db, "collections")
    plan = svc.call("profile_plan", {"db": args.db, "name": args.name, "only": args.only})
    if args.confirmation != _confirmation("collection", args, plan):
        raise _stale("collection")
    words = _plan_words(plan)
    question = f"Run {args.name}: {plan['posts']:,} posts ({words['size']}) into {words['folder']}?"
    answer = ctx.ask(question)
    if not answer:
        return _not_started(answer, question)
    job = svc.call("profile_run", {"db": args.db, "name": args.name, "only": args.only})
    return {
        "started": True,
        "job": job["id"],
        "title": job["title"],
        "folder": job.get("folder"),
        "next": "job_status with this id shows how it goes",
    }


def _progress(event: dict[str, Any] | None) -> str | None:
    if not event:
        return None
    done, total = event.get("done"), event.get("total")
    what = event.get("stage") or event.get("name") or ""
    unit = event.get("unit") or ""
    if done is None:
        return what or None
    counted = f"{done:,} of {total:,}" if total else f"{done:,}"
    said = " ".join(part for part in (f"{what}:" if what else "", counted, unit) if part)
    if event.get("overall") and event.get("fraction") is not None:
        eta = event.get("eta")
        left = f", about {_minutes(eta)} left" if eta is not None else ""
        said += f" ({event['fraction']:.0%} of the whole{left})"
    return said


def _minutes(seconds: int) -> str:
    """Time left in words: "40 seconds", "3 minutes", "2 hours"."""
    if seconds < 90:
        return f"{max(seconds, 1)} seconds"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600, 1):g} hours"


def _result_words(result: Any) -> Any:
    """A finished run's outcome in brief: each batch's posts and each step's counts."""
    if not isinstance(result, dict) or "batches" not in result:
        return result
    out = []
    for batch in result["batches"]:
        download = (batch.get("stages") or {}).get("download")
        counts = download.get("counts", {}) if isinstance(download, dict) else {}
        out.append(
            {
                "batch": batch.get("name"),
                "folder": batch.get("dest"),
                "posts": batch.get("selected"),
                "left_out_as_saved_before": batch.get("already_obtained"),
                # None saved is said: a run stopped before its download saved none.
                "saved": counts.get("ok", 0),
                "already_there": counts.get("skipped"),
                "could_not_be_had": (counts.get("missing", 0) + counts.get("failed", 0)),
            }
        )
    return [{k: v for k, v in b.items() if v or k == "saved"} for b in out]


def _state(job: dict[str, Any]) -> str:
    """A job's state, "stopping" once it is asked to stop and until it has."""
    return "stopping" if job.get("stopping") else job["state"]


@tool("job_status", JobIn, title="How a save goes")
def _job_status(svc: Service, args: JobIn, ctx: ToolContext) -> dict[str, Any]:
    """How a save or a collection's run goes: running, stopping, done, failed or
    cancelled, its latest progress, and when done what it saved. Without an id, the
    recent jobs."""
    if args.id is None:
        return {
            "jobs": [
                {"id": j["id"], "title": j["title"], "state": _state(j)}
                for j in svc.call("jobs")[:10]
            ]
        }
    job = svc.call("job", {"id": args.id})
    out = {
        "id": job["id"],
        "title": job["title"],
        "state": _state(job),
        "folder": job.get("folder"),
        "progress": _progress(job.get("progress")),
    }
    if job.get("error"):
        error = job["error"]
        out["error"] = error.get("message") if isinstance(error, dict) else error
    if job.get("result") is not None:
        out["result"] = _result_words(job["result"])
    return {k: v for k, v in out.items() if v is not None}


@tool("cancel_job", JobIdIn, title="Stop a save", writes=True)
def _cancel_job(svc: Service, args: JobIdIn, ctx: ToolContext) -> dict[str, Any]:
    """Stop a save or a collection's run. What it saved stays, and running it again goes
    on from there."""
    job = svc.call("job_cancel", {"id": args.id})
    out = {"id": job["id"], "title": job["title"], "state": _state(job)}
    if out["state"] == "stopping":
        out["next"] = "it stops at its next check: job_status says when it has"
    return out
