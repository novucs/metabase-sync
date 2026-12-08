from __future__ import annotations

from pathlib import Path

from metabase_sync.errors import ApiError
from metabase_sync.ext import owner, sqltag
from metabase_sync.ext import preview as pv
from metabase_sync.format.representations.card import Card
from metabase_sync.format.representations.collection import Collection
from metabase_sync.format.representations.dashboard import Dashboard
from metabase_sync.metabase.client import MetabaseClient
from metabase_sync.metabase.index import fetch_index
from metabase_sync.settings import Settings
from metabase_sync.store import tree, yamlio
from metabase_sync.store.tree import LocalTree, read_tree

TOP, CHILD, CARD, DASH, TAB, DC, DRAFTS = (c * 21 for c in "TKQDBXP")
REAL = (TOP, CHILD, CARD, DASH, TAB, DC)


def repo(root: Path) -> Path:
    main = root / "collections" / "main"
    yamlio.write(root / tree.CONFIG, {"collections": [TOP], "removal": "archive"})
    yamlio.write(
        main / "repo.yaml",
        {"name": "repo", "entity_id": TOP, "serdes/meta": [{"model": "Collection"}]},
    )
    yamlio.write(
        main / "repo" / "health.yaml",
        {
            "name": "health",
            "entity_id": CHILD,
            "parent_id": TOP,
            "serdes/meta": [{"model": "Collection"}],
        },
    )
    yamlio.write(
        main / "repo" / "health" / "runs.yaml",
        {
            "name": "runs",
            "entity_id": CARD,
            "collection_id": CHILD,
            "display": "table",
            "visualization_settings": {},
            "dataset_query": {
                "database": "db",
                "lib/type": "mbql/query",
                "stages": [{"lib/type": "mbql.stage/native", "native": "select 1"}],
            },
            "serdes/meta": [{"model": "Card"}],
        },
    )
    yamlio.write(
        main / "repo" / "board.yaml",
        {
            "name": "board",
            "entity_id": DASH,
            "collection_id": TOP,
            "tabs": [{"entity_id": TAB, "name": "One", "position": 0}],
            "dashcards": [
                {
                    "entity_id": DC,
                    "card_id": CARD,
                    "dashboard_tab_id": [DASH, TAB],
                    "row": 0,
                    "col": 0,
                    "size_x": 4,
                    "size_y": 4,
                }
            ],
            "serdes/meta": [{"model": "Dashboard"}],
        },
    )
    return root


def preview_of(local: LocalTree, at: Path, name: str = "🚧 b") -> LocalTree:
    """What Metabase would hold after a first preview: same layout, all-new ids."""
    top = local.entities[TOP].data
    assert isinstance(top, Collection)
    ptop = "p" * 21
    data = top.model_copy(update={"entity_id": ptop, "name": name, "parent_id": DRAFTS})
    content, _ = pv.translate(local, TOP, {TOP: ptop}, data)
    yamlio.write(at / tree.CONFIG, {"collections": [ptop]})
    for p, text in tree.render(content).items():
        (at / p).parent.mkdir(parents=True, exist_ok=True)
        (at / p).write_text(text)
    return read_tree(at)


def test_a_first_preview_has_no_real_ids_and_moves_the_top_under_the_drafts(
    tmp_path,
):
    local = read_tree(repo(tmp_path / "repo"))
    prev = preview_of(local, tmp_path / "prev")
    text = "".join(p.read_text() for p in (tmp_path / "prev").rglob("*.yaml"))
    assert not any(i in text for i in REAL)
    top = prev.entities["p" * 21].data
    assert isinstance(top, Collection) and top.parent_id == DRAFTS
    dash = next(e.data for e in prev.entities.values() if isinstance(e.data, Dashboard))
    card = next(e.entity_id for e in prev.entities.values() if e.kind == "card")
    assert dash.dashcards[0].card_id == card
    assert dash.dashcards[0].dashboard_tab_id == [
        dash.entity_id,
        dash.tabs[0].entity_id,
    ]


def test_previewing_again_matches_every_item_tab_and_dashcard_by_path(tmp_path):
    local = read_tree(repo(tmp_path / "repo"))
    prev = preview_of(local, tmp_path / "prev")
    matched = pv.match(local, TOP, prev, "p" * 21)
    assert set(matched) == set(REAL)
    assert len(set(matched.values())) == len(REAL)
    assert not set(matched.values()) & set(REAL)


def test_tag_sets_the_first_line_once(tmp_path):
    root = repo(tmp_path)
    assert sqltag.tag(root, "repo", check=True) == [
        "collections/main/repo/health/runs.yaml"
    ]
    sqltag.tag(root, "repo")
    card = read_tree(root).entities[CARD].data
    assert isinstance(card, Card)
    sql = card.dataset_query["stages"][0]["native"]
    assert sql == "-- mb:repo=repo card=repo/health/runs\nselect 1"
    assert sqltag.tag(root, "repo", check=True) == []


def test_owner_flags_only_cards_tagged_for_another_repo(tmp_path):
    root = repo(tmp_path)
    untagged = read_tree(root).entities[CARD].data
    sqltag.tag(root, "repo")
    tagged = read_tree(root).entities[CARD].data
    assert isinstance(untagged, Card) and isinstance(tagged, Card)
    assert owner.foreign([untagged, tagged], "repo") == {}
    assert owner.foreign([untagged, tagged], "other") == {"repo": ["runs"]}


def test_items_renamed_in_the_files_keep_their_preview_ids(tmp_path):
    repo_root = repo(tmp_path / "repo")
    prev = preview_of(read_tree(repo_root), tmp_path / "prev")
    for f in ("runs.yaml", "board.yaml"):
        old = next(repo_root.rglob(f))
        yamlio.write(old.with_name("x" + f), {**yamlio.read(old), "name": "x" + f[:-5]})
        old.unlink()
    local = read_tree(repo_root)
    matched = pv.match(local, TOP, prev, "p" * 21)
    assert set(matched) == set(REAL)
    assert len(set(matched.values())) == len(REAL)


class NotAdmin(MetabaseClient):
    def __init__(self) -> None:
        super().__init__(
            Settings.model_validate({"url": "http://mb.test", "api_key": "k"})
        )

    def get(self, path: str, **params: str) -> object:
        if path == "/api/session/properties":
            return {"version": {"tag": "v0.65.3"}}
        if path == "/api/user":
            raise ApiError("GET", path, 403, "You don't have permissions to do that.")
        return []


def test_a_key_that_may_not_list_users_still_indexes():
    assert fetch_index(NotAdmin()).users == {}


def _sql(root: Path) -> str:
    card = read_tree(root).entities[CARD].data
    assert isinstance(card, Card)
    return str(card.dataset_query["stages"][0]["native"])


def test_tag_keeps_a_ticket_until_the_card_changes(tmp_path):
    import subprocess

    root = repo(tmp_path)

    def git(*a: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *a],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    sqltag.tag(root, "repo", ticket="PROJ-1")
    assert _sql(root).startswith(
        "-- mb:repo=repo ticket=PROJ-1 card=repo/health/runs\n"
    )
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    assert sqltag.tag(root, "repo", ticket="PROJ-2", since=base) == []
    assert sqltag.tag(root, "repo") == []
    runs = next(root.rglob("runs.yaml"))
    runs.write_text(runs.read_text().replace("select 1", "select 2"))
    sqltag.tag(root, "repo", ticket="PROJ-2", since=base)
    assert _sql(root) == "-- mb:repo=repo ticket=PROJ-2 card=repo/health/runs\nselect 2"
    assert sqltag.ticket_of(_sql(root)) == "PROJ-2"
    card = read_tree(root).entities[CARD].data
    assert isinstance(card, Card) and owner.repo_of(card) == "repo"
