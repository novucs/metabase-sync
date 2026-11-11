"""Branch previews: a copy of the scoped collection inside a drafts collection (`parent`, optionally in a
`folder` subcollection per repo), so a key that may only curate the drafts can preview. Metabase assigns
its own entity ids on create, so preview items are matched to the files by path: previewing again updates
them in place. Nothing is written to the repo's state or files."""

from __future__ import annotations

import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from metabase_sync.errors import ConfigError, ValidationFailed
from metabase_sync.format import representations
from metabase_sync.format.representations import (
    CARD,
    COLLECTION,
    DASHBOARD,
    SUBSCRIPTION,
    Item,
)
from metabase_sync.format.representations.collection import Collection
from metabase_sync.format.representations.dashboard import Dashboard, Dashcard
from metabase_sync.ids import is_entity_id, new_entity_id
from metabase_sync.metabase.client import MetabaseClient
from metabase_sync.metabase.index import fetch_index, rows
from metabase_sync.store import tree
from metabase_sync.store.tree import CONFIG, Entity, LocalTree, read_tree
from metabase_sync.sync import commands as wf

Done = list[tuple[str, str, str]]


def ids_in(v: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(v, dict):
        for k, w in v.items():
            if k == "entity_id" and is_entity_id(w):
                out.add(w)
            else:
                ids_in(w, out)
    elif isinstance(v, list):
        for w in v:
            ids_in(w, out)
    return out


def _content(t: LocalTree) -> list[Entity]:
    return [e for e in t.entities.values() if e.kind != SUBSCRIPTION]


def paths(t: LocalTree, top: str) -> dict[str, str]:
    """entity id -> canonical path relative to the top collection ('' for the top itself)."""
    laid = tree.layout(_content(t))
    base = laid[top].with_suffix("")
    return {
        eid: "" if eid == top else p.relative_to(base).as_posix()
        for eid, p in laid.items()
        if eid == top or p.is_relative_to(base)
    }


def _tab_position(dc: Dashcard, tabs: dict[str, int]) -> int | None:
    ref = dc.dashboard_tab_id
    return tabs.get(ref[-1]) if isinstance(ref, list) and ref else None


def _signature(data: Item, mapping: dict[str, str]) -> str:
    """Content with names, descriptions, and own ids left out, references mapped to b's ids."""
    d = representations.comparable(representations.swapped(data, mapping))
    if isinstance(data, Dashboard):
        d["tabs"] = sorted(t["name"] for t in d.get("tabs", []))
        d["dashcards"] = sorted(
            json.dumps(
                {
                    k: v
                    for k, v in dc.items()
                    if k not in ("entity_id", "dashboard_tab_id")
                },
                sort_keys=True,
            )
            for dc in d.get("dashcards", [])
        )
    for k in ("name", "description", "entity_id"):
        d.pop(k, None)
    return json.dumps(d, sort_keys=True, default=str)


def _by_content(a: LocalTree, b: LocalTree, found: dict[str, str]) -> None:
    """Pair still-unmatched items (renamed ones) whose content and parent are the same."""
    for _ in range(len(a.entities)):
        taken = set(found.values())
        left_b = [e for e in _content(b) if e.entity_id not in taken]
        added = False
        for ea in [e for e in _content(a) if e.entity_id not in found]:
            hits = [
                eb
                for eb in left_b
                if eb.kind == ea.kind
                and _signature(ea.data, found | {ea.entity_id: eb.entity_id})
                == _signature(eb.data, {})
            ]
            if len(hits) == 1 and hits[0].entity_id not in set(found.values()):
                found[ea.entity_id] = hits[0].entity_id
                added = True
        if not added:
            return


def match(a: LocalTree, a_top: str, b: LocalTree, b_top: str) -> dict[str, str]:
    """a's entity ids -> b's, for items at the same path, plus their dashboards' tabs and cards."""
    b_at = {p: eid for eid, p in paths(b, b_top).items()}
    found = {
        ea: eb
        for ea, p in paths(a, a_top).items()
        if (eb := b_at.get(p)) and a.entities[ea].kind == b.entities[eb].kind
    }
    _by_content(a, b, found)
    for ea, eb in list(found.items()):
        da, db = a.entities[ea].data, b.entities[eb].data
        if not (isinstance(da, Dashboard) and isinstance(db, Dashboard)):
            continue
        b_tabs = {t.position: t.entity_id for t in db.tabs}
        found |= {
            t.entity_id: b_tabs[t.position] for t in da.tabs if t.position in b_tabs
        }
        pa = {t.entity_id: t.position for t in da.tabs}
        pb = {t.entity_id: t.position for t in db.tabs}
        b_cards = {
            (_tab_position(dc, pb), dc.card_id, dc.row, dc.col): dc.entity_id
            for dc in db.dashcards
        }
        for dc in da.dashcards:
            card = found.get(dc.card_id, dc.card_id) if dc.card_id else None
            if hit := b_cards.get((_tab_position(dc, pa), card, dc.row, dc.col)):
                found[dc.entity_id] = hit
    return found


def translate(
    t: LocalTree, top: str, matched: dict[str, str], top_data: Item
) -> tuple[list[Entity], dict[str, str]]:
    """t's content with matched ids swapped, every other id fresh, and the top replaced."""
    content = _content(t)
    ids = {i for e in content for i in ids_in(e.data.model_dump())}
    mapping = {i: matched.get(i) or new_entity_id() for i in ids}
    out = []
    for e in content:
        data = (
            top_data if e.entity_id == top else representations.swapped(e.data, mapping)
        )
        out.append(replace(e, data=data, path=None, provisional=[]))
    return out, mapping


def _scope(root: Path) -> str:
    cols = wf.load_config(root).collections
    if not cols or len(cols) != 1:
        raise ConfigError(
            f"preview needs exactly one collection under `collections:` in {CONFIG}"
        )
    return next(iter(cols))


def _local(root: Path) -> tuple[LocalTree, str]:
    top, local = _scope(root), read_tree(root)
    if local.problems:
        raise ValidationFailed(local.problems)
    if top not in local.entities:
        raise ConfigError(
            f"collection {top} has no file", hint="Run `metabase-sync export` first"
        )
    return local, top


def _collections(client: MetabaseClient) -> list[dict[str, Any]]:
    return rows(client.get("/api/collection", archived="false"))


def _in(c: dict[str, Any], parent: int) -> bool:
    loc = str(c.get("location", "")).strip("/").split("/")
    return loc[-1] == str(parent)


def find(client: MetabaseClient, name: str, parent: int) -> dict[str, Any] | None:
    return next(
        (c for c in _collections(client) if c.get("name") == name and _in(c, parent)),
        None,
    )


def home(
    client: MetabaseClient, parent: str, folder: str | None, create: bool = False
) -> dict[str, Any] | None:
    """The collection previews go in: `parent` (entity id or name), or its subcollection `folder`."""
    hits = [
        c for c in _collections(client) if parent in (c.get("entity_id"), c.get("name"))
    ]
    if len(hits) != 1:
        raise ConfigError(
            f"{len(hits)} collections the key can see match {parent!r}; previews need exactly one",
            hint="Set METABASE_PREVIEW_PARENT to the drafts collection's name or entity id",
        )
    top = hits[0]
    if not folder:
        return top
    found = find(client, folder, top["id"])
    if found is None and create:
        found = client.post("/api/collection", {"name": folder, "parent_id": top["id"]})
    return found


def _scratch(root: Path, scope: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / CONFIG).write_text(
        f"collections:\n  - {scope}\nremoval: archive\n", encoding="utf-8"
    )
    return root


def _pull(client: MetabaseClient, root: Path, scope: str) -> LocalTree:
    wf.export(client, _scratch(root, scope), force=True)
    return read_tree(root)


def apply(
    client: MetabaseClient,
    root: Path,
    parent: str,
    name: str,
    folder: str | None = None,
) -> Done:
    local, top = _local(root)
    at = home(client, parent, folder, create=True)
    assert at is not None
    existing = find(client, name, at["id"])
    done: Done = []
    with tempfile.TemporaryDirectory() as t:
        matched: dict[str, str] = {}
        if existing:
            current = _pull(client, Path(t) / "current", existing["entity_id"])
            matched = match(local, top, current, existing["entity_id"])
        real_top = local.entities[top].data
        assert isinstance(real_top, Collection)
        top_id = matched.get(top) or new_entity_id()
        top_data = real_top.model_copy(
            update={
                "entity_id": top_id,
                "name": name,
                "parent_id": at["entity_id"],
                "description": "Preview, not live: archived when its branch is deleted.",
            }
        )
        content, _ = translate(local, top, matched | {top: top_id}, top_data)
        scratch = _scratch(Path(t) / "preview", top_id)
        for p, text in tree.render(content).items():
            (scratch / p).parent.mkdir(parents=True, exist_ok=True)
            (scratch / p).write_text(text, encoding="utf-8")
        prepared, plan = wf.plan_apply(client, scratch, None, force=True)
        wf.apply(
            client,
            scratch,
            prepared,
            plan,
            lambda op, _: done.append((op.action, op.kind, op.name)),
        )
        after = read_tree(scratch)
        final = next(
            e.entity_id
            for e in after.entities.values()
            if isinstance(e.data, Collection) and e.data.parent_id == at["entity_id"]
        )
        keep = set(after.entities)
        idx = fetch_index(client, {final})
    for kind in (CARD, DASHBOARD, COLLECTION):
        for item in idx.live(kind):
            if item.entity_id and item.entity_id not in keep:
                client.put(f"/api/{kind}/{item.id}", {"archived": True})
                done.append(("archive", kind, item.name))
    return done


def destroy(
    client: MetabaseClient, parent: str, name: str, folder: str | None = None
) -> list[str]:
    """Archive the preview called `name`; nothing to do when it or its folder doesn't exist."""
    at = home(client, parent, folder)
    hit = find(client, name, at["id"]) if at else None
    if hit is None:
        return []
    client.put(f"/api/collection/{hit['id']}", {"archived": True})
    return [str(hit["name"])]
