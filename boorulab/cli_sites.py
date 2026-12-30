"""The ``sites`` and ``site`` subcommands: which boorus the library knows, and what one
of them looks like to the library.

``boorulab site`` answers the questions a person has when a database behaves unexpectedly
-- which rating names does it take, which categories, which columns does this export
not have -- from the workspace's own site, so it is the database's answer rather than
the documentation's.
"""

from __future__ import annotations

import argparse
import json
from .cli_logs import report_error


def _site_for(args: argparse.Namespace) -> tuple:
    """The named site, or the workspace's, or the default; plus notes and blanks."""
    from .sites import TABLE_NAMES, get_site

    if getattr(args, "name", None):
        site = get_site(args.name)
        return site, [], {t: site.absent(t) if site.has_table(t) else () for t in TABLE_NAMES}
    from .workspace import Workspace

    workspace = Workspace(args.root)
    if workspace.paths.tags.exists():
        # The build's record says which site it is; loading the vocabulary (a few
        # hundred MB on the real export) would tell nothing more.
        return workspace._settle_site()
    site = workspace.site
    return (
        site,
        [f"no database under {args.root}; showing the default site"],
        {t: site.absent(t) if site.has_table(t) else () for t in TABLE_NAMES},
    )


def _cmd_sites(args: argparse.Namespace) -> int:
    from .sites import site_rows

    rows = site_rows()
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    width = max(len(r["name"]) for r in rows)
    print(f"{len(rows)} site{'s' if len(rows) != 1 else ''} registered:\n")
    for row in rows:
        mark = "  (default)" if row["default"] else ""
        reached = (
            "exports and API"
            if row["exports"] and row["api"]
            else "exports"
            if row["exports"]
            else "API only"
        )
        pools = "" if row["pools"] else "; no pools"
        print(
            f"  {row['name']:<{width}}  {reached}; ratings {', '.join(row['ratings'])}; "
            f"{row['categories']} tag categories{pools}{mark}"
        )
    print(
        "\nA site defined in a recipe is listed once its module is imported: set "
        "BOORULAB_SITE_MODULES, or pass --site-module."
    )
    return 0


def _cmd_site(args: argparse.Namespace) -> int:
    from .errors import BooruLabError
    from .sites import save_site_file

    try:
        site, notes, blank = _site_for(args)
        if args.save:
            print(f"wrote {save_site_file(site)}")
            print(f"From now on this file is the site {site.name}. Delete it to undo that.")
            return 0
    except (BooruLabError, OSError) as exc:
        report_error(exc)
        return 2
    data = site.describe()
    data["blank_columns"] = {t: list(c) for t, c in blank.items()}
    data["notes"] = list(notes)
    if args.json:
        print(json.dumps(data, indent=2, default=str))
        return 0

    print(f"site: {data['title']}" + (f" -- {data['description']}" if data["description"] else ""))
    for note in notes:
        print(f"  note: {note}")
    print("\nratings (a query takes the name or the code):")
    for rating in data["ratings"]:
        print(f"  {rating['code']:<4} {rating['name']}")
    print("\ntag categories:")
    for category in data["tag_categories"]:
        print(f"  {category['code']:<4} {category['name']}")
    print("  255  rating  (the library's: a post's rating written as a tag)")
    print(f"\ndefault tag file order: {', '.join(data['tag_order'])}")
    print("\ntag attributes, for {name} in filenames and tag templates:")
    width = max((len(a["name"]) for a in data["tag_attributes"]), default=0)
    for attr in data["tag_attributes"]:
        print(f"  {attr['name']:<{width}}  {attr['help']}")
    print("\nexports:")
    for table, spec in data["exports"].items():
        if spec is None:
            print(f"  {table}: none -- the site has no {table} export")
            continue
        print(f"  {table} ({spec['stem']}-*.csv.gz):")
        for name, column in spec["columns"].items():
            headers = " or ".join(column["from"])
            shown = "" if headers == name else f" <- {headers}"
            print(f"    {name}{shown}  [{column['parse']}]")
        if spec["drop_rows"]:
            rule = spec["drop_rows"]
            print(f"    rows left out: {' or '.join(rule['from'])} in {rule['values']}")
        if blank.get(table):
            print(f"    no values in this database: {', '.join(blank[table])}")
    print(f"\nCDN: {data['cdn']['base_url']} (variants: {', '.join(data['cdn']['variants'])})")
    if data["hooks"]:
        print(f"hooks: {', '.join(data['hooks'])} (Python code; not savable as JSON)")
    return 0


def add_site_module_flag(parser: argparse.ArgumentParser) -> None:
    """Add ``--site-module``, which imports a module that registers a site first."""
    parser.add_argument(
        "--site-module",
        action="append",
        default=[],
        metavar="MODULE",
        help="import a module (or .py file) that registers a site, before anything "
        "else; repeatable. BOORULAB_SITE_MODULES does the same for every command",
    )


def add_sites_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Add ``boorulab sites`` and ``site`` to the command line."""
    sites = subparsers.add_parser("sites", help="list the imageboards the library knows")
    sites.add_argument("--json", action="store_true", help="machine-readable output")
    add_site_module_flag(sites)
    sites.set_defaults(func=_cmd_sites)

    site = subparsers.add_parser(
        "site",
        help="show a site: its ratings, categories, attributes and columns",
        description=(
            "Without a name, the site the workspace's database was built from, with the "
            "columns this database holds no values for."
        ),
    )
    site.add_argument("name", nargs="?", help="a registered site (default: the workspace's)")
    site.add_argument("--root", default=".", help="workspace directory")
    site.add_argument("--json", action="store_true", help="machine-readable output")
    site.add_argument(
        "--save",
        action="store_true",
        help="write the site's profile into the sites folder, as NAME.json, to change it there; "
        "a file already there is kept",
    )
    add_site_module_flag(site)
    site.set_defaults(func=_cmd_site)
