"""`mbs`: the upstream CLI plus `preview` and `tag`."""

from __future__ import annotations

from typing import Annotated

import typer

from metabase_sync import cli as core
from metabase_sync.ext import preview as pv
from metabase_sync.ext import sqltag
from metabase_sync.metabase.client import MetabaseClient
from metabase_sync.settings import load_settings

app = core.app
preview = typer.Typer(
    help="Drafts of the files in a drafts collection, never in the real one.",
    no_args_is_help=True,
)
app.add_typer(preview, name="preview")

Parent = Annotated[
    str,
    typer.Option(
        "--parent",
        envvar="METABASE_PREVIEW_PARENT",
        help="Drafts collection that holds previews, by name or entity id.",
    ),
]
Folder = Annotated[
    str | None,
    typer.Option(
        "--folder",
        envvar="METABASE_PREVIEW_FOLDER",
        help="Subcollection of --parent for this repo's previews; created if missing.",
    ),
]
Name = Annotated[
    str,
    typer.Option(
        "--name",
        envvar="METABASE_PREVIEW_NAME",
        help="Preview collection name, e.g. '🚧 my-branch'.",
    ),
]


@preview.command("apply", help="Copy the files into the preview collection.")
def preview_apply(
    parent: Parent,
    name: Name,
    folder: Folder = None,
    root: core.Root = None,
    verbose: core.Verbose = False,
    debug: core.Debug = False,
) -> None:
    root = core._start(root, verbose, debug)
    with core._client(root) as client:
        done = pv.apply(client, root, parent, name, folder)
    for action, kind, item in done:
        core.out.print(f"  {action} {kind} {item!r}", markup=False)
    n = len(done)
    core.out.print(
        f"Preview {name!r}: {n} change{'' if n == 1 else 's'}.", markup=False
    )


@preview.command("destroy", help="Archive the preview collection.")
def preview_destroy(
    parent: Parent,
    name: Name,
    folder: Folder = None,
    root: core.Root = None,
    verbose: core.Verbose = False,
    debug: core.Debug = False,
) -> None:
    root = core._start(root, verbose, debug)
    with MetabaseClient(
        load_settings(root)
    ) as client:  # no files needed: CI runs it after the branch is gone
        gone = pv.destroy(client, parent, name, folder)
    core.out.print(f"Archived {len(gone)} preview(s) named {name!r}.", markup=False)


@app.command(
    help="Set `-- mb:repo=REPO card=PATH` as the first line of every native SQL card."
)
def tag(
    repo: Annotated[str, typer.Option("--repo", envvar="METABASE_SYNC_REPO")],
    check: Annotated[
        bool, typer.Option(help="Write nothing; exit 2 if any card needs it.")
    ] = False,
    root: core.Root = None,
    verbose: core.Verbose = False,
    debug: core.Debug = False,
) -> None:
    root = core._start(root, verbose, debug)
    changed = sqltag.tag(root, repo, check)
    for path in changed:
        core.out.print(f"  {'needs tag' if check else 'tagged'} {path}", markup=False)
    if check and changed:
        raise typer.Exit(2)


main = core.main
