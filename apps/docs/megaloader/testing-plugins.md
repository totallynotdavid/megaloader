# Testing plugins

Plugin tests live in `packages/core/tests/`. Two kinds cover a plugin, and each
has one job.

| Directory                      | Tests                                                           | Input                                   |
| ------------------------------ | --------------------------------------------------------------- | --------------------------------------- |
| `packages/core/tests/unit/`    | Parsing, URL classification, and error handling                 | Hand-written strings and `fake_fetcher` |
| `packages/core/tests/plugins/` | Full traversal and item assembly through the public `extract()` | Recorded responses (vcr cassettes)      |

A test in `packages/core/tests/plugins/` replays a real recording, so it asserts
what the site returns and not what a developer imagined it returns. Hand-written
input belongs in `packages/core/tests/unit/`, where the input's shape is the
thing under test.

Run the offline suite:

```bash
mise run test
```

It is `pytest --block-network packages/core/tests packages/cli/tests`. It needs
no network and no credentials.

## Unit tests with `fake_fetcher`

`fake_fetcher` in `packages/core/tests/helpers.py` builds a `Fetcher` from a
dictionary of request URL to outcome. A `str` becomes a `200` response with that
body. A `Response` is returned as is. An exception is raised. A URL missing from
the dictionary fails the test, so a plugin cannot reach the network by accident.

```python
import pytest

from megaloader.plugins.thotslife import Thotslife

from tests.helpers import fake_fetcher


@pytest.mark.unit
def test_post_lists_videos_and_images() -> None:
    url = "https://thotslife.com/some-post/"
    page = (
        '<h1 class="entry-title">Set</h1>'
        '<div itemprop="articleBody">'
        '<video><source src="https://cdn.example/a.mp4"></video>'
        '<img data-src="https://cdn.example/b.jpg">'
        "</div>"
    )

    items = list(Thotslife(url).extract(fake_fetcher({url: page})))

    assert [item.filename for item in items] == ["a.mp4", "b.jpg"]
    assert items[0].collection_name == "Set"
```

Use this style for pagination boundaries and failures that a recording cannot
capture cleanly. `test_model_traversal_stops_on_404` in
`packages/core/tests/unit/test_faults.py` injects an `ExtractionError` with
`http_status=404` to end a model listing.

## Recorded tests

One module per plugin, named `packages/core/tests/plugins/test_<plugin>.py`.
Each test is marked `@pytest.mark.vcr`, calls `extract()` on a fixture URL, and
compares the normalised items with a snapshot. `DownloadItem` rejects an empty
URL and an unsafe filename when it is built, so the test does not check them:

```python
@pytest.mark.vcr
def test_pixeldrain_list_images(snapshot: SnapshotAssertion) -> None:
    items = list(extract(PIXELDRAIN_URLS["images"]))

    assert items
    assert normalize_items(items) == snapshot
```

| Path                                                           | Holds                                                                                                                                               |
| -------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `packages/core/tests/test_urls.py`                             | The fixture URLs, one dictionary per platform. The file hosts' links come from `packages/core/sample/uploads.json`.                                 |
| `packages/core/tests/plugins/cassettes/test_<plugin>/*.yaml`   | The recorded HTTP exchanges.                                                                                                                        |
| `packages/core/tests/plugins/__snapshots__/test_<plugin>.ambr` | The syrupy snapshot of the extracted items.                                                                                                         |
| `packages/core/tests/plugins/normalize.py`                     | `normalize_items`, which drops each download URL's query string and the signed Thothub `/get_file/` prefix, so CDN signatures do not read as drift. |

A fixture whose collection keeps growing, such as a Fapello model, snapshots
only its oldest items, so new posts do not read as drift.

Vcr matches a request on method, scheme, host, port, path, query, and body. It
removes the `Authorization`, `Cookie`, `X-Api-Key`, and `X-Api-Token` request
headers, and `Set-Cookie` from responses, before it writes a cassette
(`packages/core/tests/conftest.py`). A request that a cassette lacks fails the
test.

Prefer a small album or a single file as the fixture. A model that walks
hundreds of pages makes a large, brittle cassette. Cover its pagination with a
`fake_fetcher` test.

## Record a cassette

Recording sends real requests. When these values are in the environment or in
`.env` at the repository root, each test goes out through its own exit IP on a
rotating Geonode proxy:

```bash
GEONODE_USERNAME=...
GEONODE_PASSWORD=...
GEONODE_HOST=...
GEONODE_PORT_RANGE=9000-9010
```

Without them, recording goes out directly and warns once per test. The fixtures
are small, so a direct run stays under the sites' rate limits. Replay never
reads them.

Record every plugin and update the snapshots:

```bash
mise run test-record
```

Record one plugin. Plugins that need a credential also read it from the
environment:

```bash
RULE34_API_KEY=... RULE34_USER_ID=... uv run --all-packages --extra dev pytest \
  packages/core/tests/plugins/test_rule34.py --record-mode=rewrite --snapshot-update
```

Then run `mise run test` to confirm the new cassette replays offline, and commit
the cassettes and the `.ambr` files together. The snapshot diff shows what
changed on the site.

`mise run proxy-probe -- <url>` sends one request through the same proxy for
debugging a live site. It accepts `-X`, headers, cookies, and `--no-proxy`.

## Add tests for a new plugin

1. Add fixture URLs to `packages/core/tests/test_urls.py`.
2. Create `packages/core/tests/plugins/test_<plugin>.py` in the shape above.
3. Record it with `--record-mode=rewrite --snapshot-update`, and run
   `mise run test`.
4. Add unit tests for URL classification, parsing helpers, and failure paths.

## Continuous integration

| Workflow   | Runs                                                                                                                                                                              |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ci.yml`   | The offline suite with `--block-network`.                                                                                                                                         |
| `live.yml` | A weekly run that checks every sample upload and re-records the plugin cassettes against the live sites without updating snapshots. A snapshot mismatch means a platform changed. |

`ci.yml` runs on every push and pull request. A stale or missing cassette fails
there instead of reaching a live site. `live.yml` runs on a schedule or when you
start it by hand. It never runs on a pull request, so a failure tells the
maintainers without blocking one. Its `keepalive` job runs
`mise run fixtures:ping`, whose full downloads stop Gofile from deleting the
sample uploads. It checks Pixeldrain through the API instead, because downloads
with no page views get a file blocked as hotlinked, and it fails two weeks
before Pixeldrain's 60-day expiry. Its `drift` job runs `mise run test:live`,
which compares the re-recorded items with the committed snapshots without
updating them. A failed test runs once more through a fresh proxy exit, because
some exits are refused by a site or present the wrong certificate. A changed
site fails both times. Its `gofile-salt` job runs `mise run gofile:salt`, which
reads the salt in Gofile's website-token script and fails when it differs from
`BUILTIN_SALT` in the Gofile plugin. The job has no secrets, because it runs
Gofile's own script. When any job fails, the run opens an issue titled "Live
drift check failed", or comments on the open one. A rotated salt puts the new
value in the issue: set `BUILTIN_SALT` to it and release core. A failed ping
means a host lost the uploads: publish them again with
`mise run fixtures:upload` (see `scripts/readme.md`). A failed drift check means
a site changed: run `mise run test-record` locally and review the snapshot diff.
