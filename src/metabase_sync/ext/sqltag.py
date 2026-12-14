"""Last line of every native SQL card: `/* mb:repo=<repo> [ticket=<ticket>] card=<path> */`, so
warehouse query history shows which repo, ticket, and card ran a query. A footer, because Snowflake
drops leading comments from QUERY_HISTORY.QUERY_TEXT (and Metabase prepends its own); a block
comment, because Metabase nests card SQL in a subquery, where a trailing `--` comment would swallow
the closing parenthesis. It goes after everything, a trailing `;` included. `tag` moves the old
first-line `-- mb:repo=` header there. Written into the files, so Metabase matches git. A card takes
the given ticket when it has none yet or its file changed since `since` (a git ref, e.g. the
branch's merge base); every other card keeps the ticket it has."""

from __future__ import annotations

import copy
import re
import subprocess
from pathlib import Path

from metabase_sync.format import representations
from metabase_sync.format.representations.card import Card
from metabase_sync.store import yamlio
from metabase_sync.store.tree import MAIN, read_tree

MARK = "mb:repo="
HEADER = f"-- {MARK}"  # before 1.6.0: the first line
FOOTER = re.compile(r"/\* mb:repo=(.*) \*/")
TICKET = re.compile(r" ticket=(\S+)")


def split(sql: str) -> tuple[str, str | None]:
    """The SQL without its marker (footer, legacy header, or both), and the marker's
    `<repo> [ticket=<ticket>] card=<path>`; the footer's when there are both."""
    payload = None
    if sql.startswith(HEADER):
        first, _, sql = sql.partition("\n")
        payload = first[len(HEADER) :].strip()
    sql = sql.rstrip()
    head, _, last = sql.rpartition("\n")
    if m := FOOTER.fullmatch(last.strip()):
        return head.rstrip(), m.group(1)
    return sql, payload


def tagged(sql: str, payload: str) -> str:
    nl = "\r\n" if "\r\n" in sql else "\n"
    return f"{split(sql)[0]}{nl}/* {MARK}{payload} */"


def ticket_of(sql: str) -> str | None:
    payload = split(sql)[1]
    m = TICKET.search(payload) if payload else None
    return m.group(1) if m else None


def problem(sql: str) -> str | None:
    """What is wrong with the SQL's marker, if it has one: exactly one, as the last line."""
    n = sql.count(MARK)
    if n and sql.startswith(HEADER):
        return "the SQL starts with the old `-- mb:repo=` header; run `mbs tag` (`./metabase/mb.sh tag`) to move it to a `/* mb:repo=... */` last line"
    if n > 1:
        return f"the SQL has {n} `mb:repo=` markers; keep one, as the last line (`mbs tag` does)"
    if n and split(sql)[1] is None:
        return "the `mb:repo=` marker must be the last line, as `/* mb:repo=... */`; run `mbs tag` (`./metabase/mb.sh tag`)"
    return None


def changed_since(root: Path, ref: str) -> set[str]:
    """Files under root that differ from `ref` (working tree, staged, or untracked), relative to
    root, other than in the lines with the marker: moving or retagging it is no change."""

    def git(*args: str) -> list[str]:
        out = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
        )
        return out.stdout.splitlines() if out.returncode == 0 else []

    def unmarked(lines: list[str]) -> list[str]:
        return [line for line in lines if MARK not in line]

    def changed(path: str) -> bool:
        now = root / path
        return not now.is_file() or unmarked(
            git("show", f"{ref}:./{path}")
        ) != unmarked(now.read_text().splitlines())

    files = {
        *git("diff", "--name-only", "--relative", ref, "--", "."),
        *git("ls-files", "--others", "--exclude-standard", "--", "."),
    }
    return {path for path in files if changed(path)}


def tag(
    root: Path,
    repo: str,
    check: bool = False,
    ticket: str | None = None,
    since: str | None = None,
) -> list[str]:
    touched = changed_since(root, since) if ticket and since else set()
    changed = []
    for e in read_tree(root).entities.values():
        if not isinstance(e.data, Card) or e.path is None:
            continue
        query = e.data.dataset_query
        new = copy.deepcopy(query)
        card = e.path.relative_to(MAIN).with_suffix("").as_posix()
        for stage in new.get("stages", []):
            if isinstance(stage, dict) and isinstance(stage.get("native"), str):
                old = ticket_of(stage["native"])
                t = (
                    ticket
                    if ticket and (old is None or e.path.as_posix() in touched)
                    else old
                )
                payload = f"{repo}{f' ticket={t}' if t else ''} card={card}"
                stage["native"] = tagged(stage["native"], payload)
        if new != query:
            changed.append(str(e.path))
            if not check:
                data = e.data.model_copy(update={"dataset_query": new})
                yamlio.write_text_atomic(
                    root / e.path, yamlio.dumps(representations.write(data))
                )
    return changed
