# sync-metabase

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Based on [metabase-sync](https://github.com/novucs/metabase-sync) by [novucs](https://github.com/novucs) (MIT). His work is the core of this project: the Terraform-style `plan`/`apply`, the [metabase/representations](https://github.com/metabase/representations) file format, and the documentation under "Core" below. This project is maintained separately and adds branch previews, SQL repo tags, `unmanaged: archive`, and Python 3.12 support.

## Additions

Install from a tag of this repo (Python 3.12+); the CLI is `mbs`, which is `metabase-sync` plus the commands below:

```bash
uv add "sync-metabase @ git+https://github.com/philjhowson/sync-metabase@v1.3.1"
```

### Branch previews

A draft copy of the managed collection inside a drafts collection, so the real collection changes only through `apply`. The key that previews needs no rights on the real collection: give its group Curate on the drafts collection (plus View on the managed one, if the same key also runs `plan`). It needs no admin rights: without them, users aren't listed and subscription recipients are sent by email address. Each repo can keep its previews in its own subcollection of the drafts collection (`--folder`, created if missing). `--parent` takes the drafts collection's name or entity id.

```bash
mbs preview apply   --parent "🚧 Drafts" --folder sales --name "🚧 my-branch"   # files -> preview
mbs preview destroy --parent "🚧 Drafts" --folder sales --name "🚧 my-branch"   # archive it
```

- Needs exactly one collection under `collections:` in `metabase-sync.yaml`.
- Previewing again updates the same items; items removed from the files are archived in the preview.
- Subscriptions are left out of previews, so nothing is sent.
- `METABASE_PREVIEW_PARENT`, `METABASE_PREVIEW_FOLDER`, and `METABASE_PREVIEW_NAME` can replace the flags.

### Archiving items the files never had

```yaml
# metabase-sync.yaml
unmanaged: archive   # default: keep
```

For collections where git is the only way in (the Metabase UI is view-only): `plan` and `apply` also archive items in the managed collections that no file and no `metabase-sync.state` entry knows about, such as ones created in the UI. Subscriptions are never archived this way, since viewers create their own.

### Unique top-level collection names

Renaming a collection is editing its `name:`; items are matched by entity id. `plan` and `apply` refuse a top-level collection whose name (ignoring case) another top-level collection in Metabase already has, so a stakeholder-facing name can't collide with someone else's.

### SQL repo tags

```bash
mbs tag --repo sales            # last line of every native SQL card: /* mb:repo=sales card=<path> */
mbs tag --repo sales --check    # exit 2 if any card is missing it (for CI)
mbs tag --repo sales --ticket PROJ-123 --since origin/develop
                                # /* mb:repo=sales ticket=PROJ-123 card=<path> */
```

`--ticket` (or `METABASE_SYNC_TICKET`) goes on cards that have no ticket yet and on cards whose file changed since `--since` (or `METABASE_SYNC_SINCE`, a git ref such as the branch's merge base); every other card keeps its ticket.

Warehouse query history then shows which repo and card ran each query. The tag is written into the files, so Metabase and git agree.

The tag is the last line, after everything (a trailing `;` or `[[ ... ]]` clause included), because Snowflake drops leading comments from `QUERY_HISTORY.QUERY_TEXT` and Metabase prepends its own. It is a block comment because Metabase wraps card SQL in a subquery (nested questions, filter values), where a trailing `--` comment would swallow the closing parenthesis. `mbs tag` moves the `-- mb:repo=` first line of 1.5 and earlier to the last line, and `validate` fails on a card that still has it, has more than one tag, or has it anywhere but the last line.

### Testing

```bash
uv run pytest --ignore=tests/integration --ignore=tests/contracts                  # unit, ~2 s
uv run pytest -m integration -n 0 tests/integration                               # needs Docker
METABASE_VERSION=v0.64.2 uv run pytest -m integration -n 0 tests/integration      # a specific Metabase
```

Run the integration tests before upgrading Metabase. Fixes from the original project can be cherry-picked from the `upstream` remote.

# Core

Metabase as code for the open-source edition. Export collections, questions, models, dashboards, snippets, and dashboard subscriptions to YAML in the [metabase/representations](https://github.com/metabase/representations) format, review changes in git, and apply them back with a Terraform-style `plan` and `apply`.

```
$ metabase-sync plan
  ~ update card 'Orders by date'  collections/main/sales/orders_by_date.yaml
      --- metabase
      +++ collections/main/sales/orders_by_date.yaml
      @@ -8,7 +8,7 @@
             native: |-
      -        SELECT count(*)
      +        SELECT count(*) AS orders
               FROM orders
  + create dashboard 'Q4 review'  collections/main/sales/q4_review.yaml
  - archive card 'Old revenue chart'

Plan: 1 to create, 1 to update, 1 to archive.
```

## Install

```bash
uv tool install metabase-sync
```

Tested on Metabase 0.58 (LTS), 0.64 (LTS), and 0.65, with Python 3.15. Versions in between, and newer ones, work with a warning. For Metabase 0.55 to 0.57, use metabase-sync 0.3.

## Quickstart

```bash
export METABASE_URL=https://metabase.example.com
export METABASE_API_KEY=mb_...
mkdir metabase && cd metabase
metabase-sync init
metabase-sync export
git add . && git commit -m "export metabase"
```

The API key must belong to the Administrators group (Admin settings > Authentication > API keys).

Day to day, build in Metabase and export, or edit files and apply:

```bash
metabase-sync status
metabase-sync export
metabase-sync plan
metabase-sync apply
```

## Commands

| Command        | Does                                                                                                                                                                               |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `init`         | Create `metabase-sync.yaml` and a `.gitignore`. `--collection NAME` manages only that collection, looked up by name or entity id; repeat it for more.                              |
| `export`       | Pull Metabase into the files, keeping edits you haven't applied. `--check` writes nothing and exits 2 if the files are out of date. `--force` takes Metabase's version everywhere. |
| `status`       | Show interrupted runs, changes to apply, changes made in Metabase, conflicts, and problems.                                                                                        |
| `plan`         | Show what `apply` would change, as a diff. `--out FILE` saves the plan, `--json` prints it as JSON, `--detailed-exitcode` exits 2 when there are changes to apply.                 |
| `apply [FILE]` | Apply the changes, after confirmation. With a saved plan, refuses if Metabase or the files changed since. `--auto-approve` skips the prompt.                                       |
| `validate`     | Check the files offline.                                                                                                                                                           |
| `fmt`          | Give files entity ids, and rewrite every file in canonical form and at its canonical path.                                                                                         |

Commands run in the current directory; `--chdir DIR` (or `METABASE_SYNC_CHDIR`) runs them in another. `--verbose` lists every file and HTTP request, and `--debug` shows tracebacks. These three options go before or after the command.

## Exit codes

| Code | Meaning                                                      |
|------|--------------------------------------------------------------|
| 0    | Success, no changes                                          |
| 1    | Error, conflict, or apply declined                           |
| 2    | `plan --detailed-exitcode` or `export --check` found changes |
| 130  | Interrupted                                                  |

## Configuration

Environment variables, or a `.env` file in the directory the command runs in:

| Variable               | Default |                                                              |
|------------------------|---------|--------------------------------------------------------------|
| `METABASE_URL`         |         | Required.                                                    |
| `METABASE_API_KEY`     |         | Required unless `METABASE_HEADERS` carries the credentials.  |
| `METABASE_HEADERS`     | `{}`    | JSON object of extra headers, for example for an auth proxy. |
| `METABASE_TIMEOUT`     | `120`   | Seconds per request.                                         |
| `METABASE_CONCURRENCY` | `12`    | Parallel requests.                                           |

`metabase-sync.yaml`:

```yaml
collections:
  - HyocLue0f_iGHD90nRWrl
snippets: false
removal: archive
```

- `collections` limits the files to those collections and everything inside them. Leave it out to manage the whole instance. `metabase-sync init --collection NAME` looks up a collection's entity id, and prints the line to add when the file already exists.
- `snippets` decides whether the files hold the instance's snippets. It defaults to `true` without `collections` and `false` with it, so repos that each manage their own collections leave the shared snippets alone. Questions can use snippets either way.
- `removal` is `archive` (the default) or `delete`. It decides what `apply` does with an item whose file you removed.

## Changes on both sides

`metabase-sync.state` records each item's content at the last sync, so the tool can tell your edits from edits made in Metabase. Commit it, and the entity ids `apply` writes into the files, after every `apply` and `export`. The [apply workflow](examples/github-actions-apply-on-merge.yml) commits them back for you.

| Your files | Metabase  | `export`                          | `plan` and `apply`            |
|------------|-----------|-----------------------------------|-------------------------------|
| unchanged  | changed   | takes Metabase's version          | leave it alone and list it    |
| changed    | unchanged | keeps your file                   | apply your change             |
| changed    | changed   | stops; `--force` takes Metabase's | stop; `--force` applies yours |

`apply --force` applies your files over every change made in Metabase since the last sync, not only the conflicts. `export --force` overwrites your unapplied edits, so commit them first.

To keep both sides of a conflict, commit your files, run `metabase-sync export --force`, redo your edits from `git diff`, then `apply`.

## What isn't managed

- Questions inside documents. `plan` lists them as unmanaged.
- Snippet folders, a paid-plan feature. Snippets are written without their folder.
- Public links.
- Personal collections.

Official collections are kept, but CI tests only the open-source edition.

## Files

```
metabase-sync.yaml
metabase-sync.state
collections/
  main/
    sales.yaml
    sales/
      orders_by_date.yaml
      q4_review.yaml
      q4_review/
        dashboard_question.yaml
  snippets/
    date_filter.yaml
subscriptions/
  q4_review.yaml
```

- Each item is one YAML file named after it. Collections and dashboards have a folder of the same name for what they contain.
- Collections, questions, dashboards, and snippets pass Metabase's own representation validator. Subscriptions are not part of that format and live in `subscriptions/`.
- References between items use entity ids. Databases, tables, and fields are referenced by name, so the files apply to any instance with the same databases.
- SQL with several lines is stored as a literal block, exactly as written.
- Same-named siblings get a short id suffix, so paths never change because of an unrelated item.
- `apply` only archives items listed in `metabase-sync.state`, so content created in Metabase since the last export is never touched.
- A subscription takes its name and its cards from its dashboard, as Metabase does. `attachments` lists the dashcards sent as CSV or XLSX, by dashcard `entity_id`, with Metabase's `include_csv`, `include_xls`, `format_rows`, and `pivot_results` settings.

## Writing new items by hand

Create the file without an `entity_id`, then `plan` and `apply`:

```yaml
name: Orders by date
collection_id: HyocLue0f_iGHD90nRWrl
display: line
dataset_query:
  database: Sample Database
  lib/type: mbql/query
  stages:
    - lib/type: mbql.stage/native
      native: |-
        SELECT created_at::date AS day, count(*)
        FROM orders
        GROUP BY 1
visualization_settings: {}
serdes/meta:
  - model: Card
```

Write the fields Metabase's schemas require, such as a card's `visualization_settings` and a dashcard's `row` and `col`. `validate` names any that are missing or misspelt. `apply` writes the id Metabase assigns into the file. To reference a new item from another file before applying, run `metabase-sync fmt` first to give it an id.

## Importing existing items

A file for an item that exists in Metabase but not in `metabase-sync.state` plans as an import: `apply` records the item and applies any differences, instead of creating a duplicate. Files are matched by entity id, or without one by name and collection (a subscription by dashboard and channels). A file that matches several items, or that matches the same item as another file, stops as a conflict; set its `entity_id` to import one, or pass `--force` to create it.

## Removing items

Delete the file. `plan` shows an archive (or a delete with `removal: delete`). Removing a collection archives it once; Metabase archives its contents with it, and `plan` lists them. If a removed collection or dashboard holds items that are not in the files, `plan` stops with a conflict until you export them or pass `--force`. Remove a question's dashcards along with its file.

With `removal: delete`, each removed item gets its own delete. Deleting a collection or dashboard in Metabase also deletes what it holds: its questions, dashboards, and collections (archived ones included), the subscriptions on those dashboards, and a collection's timelines. `plan` refuses to delete one that holds any of these that the plan doesn't delete, even with `--force`.

## Safety

- `apply PLANFILE` applies a saved plan only if planning now gives the same result. If Metabase or the files changed since `plan --out`, it stops before writing anything.
- `apply` records each change and each new id in `.metabase-sync/journal.jsonl` before relying on it. If a run is interrupted, the next `apply` finds what was created and finishes the rest.
- If Metabase refuses a change, `apply` records the changes it made and stops. Fix the files and run it again.
- If Metabase doesn't confirm a create, `apply` stops instead of sending it again. The next run checks for the item before creating it.
- `export` replaces each file atomically and removes stale files last, so an interrupted export loses nothing. Run it again to finish.

## Upgrading from 0.3

Export into a new directory with `metabase-sync init --chdir new` and `metabase-sync export --chdir new`, then replace the old files.

## CI

[`examples/`](examples/) has GitHub Actions workflows for planning on pull requests, applying on merge, and nightly drift detection.

## Several instances

Keep one directory per instance in the same repository, each with its own `metabase-sync.yaml` and `metabase-sync.state`, and point each run at one with `--chdir` and that instance's `METABASE_URL` and `METABASE_API_KEY`.

## Out of scope

Permissions, users, groups, alerts, segments, legacy metrics, and personal collections.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. This is an unofficial tool, not affiliated with Metabase, Inc.
