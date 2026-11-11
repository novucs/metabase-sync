from __future__ import annotations

import pytest

from metabase_sync.ext import preview as pv
from metabase_sync.sync import commands as workflow

from ._content import build_rich, unique
from .test_roundtrip import scope

pytestmark = pytest.mark.integration


def test_preview_lives_in_its_folder_under_the_drafts_and_updates_in_place(
    client, mb, tmp_path
):
    rich = build_rich(mb)
    root = scope(tmp_path / "root", rich.collection["entity_id"])
    workflow.export(client, root)
    drafts = mb.create_collection(unique("Drafts"))
    folder, name = unique("repo"), unique("🚧 branch")

    done = pv.apply(client, root, drafts["entity_id"], name, folder)
    assert ("create", "collection", name) in done
    at = pv.find(client, folder, drafts["id"])
    assert at is not None
    top = pv.find(client, name, at["id"])
    assert top is not None
    assert workflow.plan(client, root)[1].empty

    again = pv.apply(client, root, drafts["entity_id"], name, folder)
    assert not [d for d in again if d[0] in ("create", "archive")]
    assert pv.find(client, folder, drafts["id"]) == at

    assert pv.destroy(client, drafts["entity_id"], name, folder) == [name]
    assert mb.get(f"/api/collection/{top['id']}")["archived"]
    assert pv.destroy(client, drafts["entity_id"], name, folder) == []
