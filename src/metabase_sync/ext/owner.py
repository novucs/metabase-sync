"""`mbs owner`: refuse collections whose SQL cards another repo tagged (`/* mb:repo= */`). A dashboard
folder copied from another repo still names that repo's collection in metabase-sync.yaml."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from metabase_sync.ext.sqltag import split
from metabase_sync.format.representations import CARD
from metabase_sync.format.representations.card import Card
from metabase_sync.metabase.client import MetabaseClient
from metabase_sync.store.tree import read_tree
from metabase_sync.sync.commands import connect, load_config


def repo_of(card: Card) -> str | None:
    for stage in card.dataset_query.get("stages", []):
        sql = stage.get("native") if isinstance(stage, dict) else None
        payload = split(sql)[1] if isinstance(sql, str) else None
        if payload:
            return payload.split(maxsplit=1)[0]
    return None


def foreign(cards: Iterable[Card], repo: str) -> dict[str, list[str]]:
    """Other repo -> names of the cards tagged for it."""
    out: dict[str, list[str]] = {}
    for card in cards:
        other = repo_of(card)
        if other and other != repo:
            out.setdefault(other, []).append(card.name)
    return out


def check(client: MetabaseClient, root: Path, repo: str) -> dict[str, list[str]]:
    remote = connect(client, load_config(root), read_tree(root))
    cards = (remote.item(CARD, item) for item in remote.index.live(CARD))
    return foreign((c for c in cards if isinstance(c, Card)), repo)
