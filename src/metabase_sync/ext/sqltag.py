"""First line of every native SQL card: `-- mb:repo=<repo> [ticket=<ticket>] card=<path>`, so
warehouse query history shows which repo, ticket, and card ran a query. Written into the files, so
Metabase matches git. A card takes the given ticket when it has none yet or its file changed since
`since` (a git ref, e.g. the branch's merge base); every other card keeps the ticket it has."""

from __future__ import annotations

import copy
import re
import subprocess
from pathlib import Path

from metabase_sync.format import representations
from metabase_sync.format.representations.card import Card
from metabase_sync.store import yamlio
from metabase_sync.store.tree import MAIN, read_tree

TAG = "-- mb:repo="
TICKET = re.compile(r" ticket=(\S+)")


def tagged(sql: str, line: str) -> str:
    if sql.startswith(TAG):
        sql = sql.partition("\n")[2]
    return f"{line}\n{sql}"


def ticket_of(sql: str) -> str | None:
    if not sql.startswith(TAG):
        return None
    m = TICKET.search(sql.partition("\n")[0])
    return m.group(1) if m else None


def changed_since(root: Path, ref: str) -> set[str]:
    """Files under root that differ from `ref` (working tree, staged, or untracked), relative to root."""

    def git(*args: str) -> list[str]:
        out = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
        )
        return out.stdout.splitlines() if out.returncode == 0 else []

    return {
        *git("diff", "--name-only", "--relative", ref, "--", "."),
        *git("ls-files", "--others", "--exclude-standard", "--", "."),
    }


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
                line = f"{TAG}{repo}{f' ticket={t}' if t else ''} card={card}"
                stage["native"] = tagged(stage["native"], line)
        if new != query:
            changed.append(str(e.path))
            if not check:
                data = e.data.model_copy(update={"dataset_query": new})
                yamlio.write_text_atomic(
                    root / e.path, yamlio.dumps(representations.write(data))
                )
    return changed
