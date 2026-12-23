"""The History screen's operations: what each ledger records -- what was wanted, what
landed, what never did -- folder by folder, and turning any of it into a post list.

A ledger is the record a save keeps (:mod:`boorulab.history`): one per collection or
saved folder, each row a post and what became of it, labelled with the folder it was
saved into. Nothing here downloads; "forget" is the one change, and says what it drops.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from ..errors import ConfigError
from .ops import DbArgs, jsonable, operation
from ..i18n import msg

if TYPE_CHECKING:
    from . import Service
    from ..history import History

#: What a run's posts may be asked for: everything wanted, what landed, what never did.
Which = Literal["selected", "obtained", "unobtained"]


class LedgerArgs(DbArgs):
    """A ledger of saved posts, or one folder's part of it."""

    name: str = Field(min_length=1, description="The ledger's name.")
    run: str | None = Field(default=None, description="Only this folder's posts.")


class LedgerListArgs(LedgerArgs):
    """A ledger's posts added to a post list."""

    which: Which = "obtained"
    list: str = Field(min_length=1, description="The post list to add them to.")


def _ledger(svc: Service, args: LedgerArgs) -> History:
    ws = svc.workspace(args.db)
    if args.name not in ws.histories():
        raise ConfigError(
            msg(
                "no record named {name!r}; the records of this database: {names}",
                name=args.name,
                names=", ".join(sorted(ws.histories())) or msg("none yet: a save makes one"),
            ),
            field_path=("name",),
            input_value=args.name,
        )
    return ws.history(args.name)


def _ids(ledger: History, which: str, run: str | None) -> list[int]:
    import polars as pl

    from ..history import ON_DISK

    frame = ledger.frame()
    if run is not None:
        frame = frame.filter(pl.col("run") == run)
    got = frame.filter(pl.col("status").is_in(sorted(ON_DISK)))["id"].unique()
    if which == "obtained":
        return got.sort().to_list()
    wanted = frame["id"].unique().sort()
    if which == "selected":
        return wanted.to_list()
    return wanted.filter(~wanted.is_in(got.implode())).to_list()


@operation("histories", DbArgs, group="history", light=True)
def _histories(svc: Service, args: DbArgs) -> list[dict[str, Any]]:
    """Every ledger beside a database: per folder it saved into, how many posts were
    wanted, landed and never did, and when it was first and last used."""
    import polars as pl

    from ..history import ON_DISK

    ws = svc.workspace(args.db)
    out = []
    for name in ws.histories():
        frame = ws.history(name).frame()
        runs = []
        if frame.height:
            per = (
                frame.group_by("run")
                .agg(
                    pl.col("id").n_unique().alias("selected"),
                    pl.col("id")
                    .filter(pl.col("status").is_in(sorted(ON_DISK)))
                    .n_unique()
                    .alias("obtained"),
                    pl.col("recorded_at").min().alias("first"),
                    pl.col("recorded_at").max().alias("last"),
                    pl.col("status").value_counts().alias("statuses"),
                )
                .sort("last", descending=True)
            )
            for row in per.iter_rows(named=True):
                statuses = {s["status"]: s["count"] for s in row["statuses"]}
                runs.append(
                    {
                        "run": row["run"],
                        "selected": row["selected"],
                        "obtained": row["obtained"],
                        "unobtained": row["selected"] - row["obtained"],
                        "failed": statuses.get("failed", 0) + statuses.get("missing", 0),
                        "first": jsonable(row["first"]),
                        "last": jsonable(row["last"]),
                    }
                )
        out.append(
            {
                "name": name,
                "rows": frame.height,
                "runs": runs,
                "obtained": sum(r["obtained"] for r in runs),
                "last": max((r["last"] for r in runs), default=None),
            }
        )
    return sorted(out, key=lambda x: x["last"] or "", reverse=True)


@operation("history_list", LedgerListArgs, group="history", light=True)
def _history_list(svc: Service, args: LedgerListArgs) -> dict[str, Any]:
    """Put a ledger's posts (everything wanted, what landed, or what never did) in a
    post list, so a search can name them: list:name, -list:name."""
    from ..lists import PostLists

    ids = _ids(_ledger(svc, args), args.which, args.run)
    if not ids:
        raise ConfigError(
            msg("no posts are {which} there", which=args.which),
            field_path=("which",),
            input_value=args.which,
        )
    return {"list": args.list, "added": len(ids), "count": PostLists().add(args.list, ids)}


@operation("history_forget", LedgerArgs, group="history", light=True)
def _history_forget(svc: Service, args: LedgerArgs) -> dict[str, Any]:
    """Forget what a ledger says about one folder (or all of it), so those posts count
    as never saved: the next save there fetches them again. Files stay where they are."""
    ledger = _ledger(svc, args)
    if args.run is None:
        rows = len(ledger)
        ledger.clear()
        return {"forgotten": rows}
    return {"forgotten": ledger.forget(run=args.run)}
