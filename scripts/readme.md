# Scripts

Run these from the repository root.

## generate-logo.py

Writes three files to `apps/docs/megaloader/public/` from one fixed random seed,
so a rerun reproduces them:

| File            | Use                                                        |
| --------------- | ---------------------------------------------------------- |
| `logo.svg`      | The nav logo in the light theme.                           |
| `logo-dark.svg` | The nav logo in the dark theme.                            |
| `favicon.svg`   | The browser tab icon. It follows the system colour scheme. |

```bash
mise run generate-logo
```

## validate-code-snippets.py

Parses every `python` code block in the Markdown files under `apps/docs` with
`ast.parse`. It checks syntax only and runs nothing. Blocks in other languages
are ignored, and so are blocks that contain `...` and function signatures with
no body. It exits 1 and lists the file and line of each syntax error.

```bash
mise run validate-snippets
```

On success it prints `All Python code snippets are valid` and the number of
files it checked.

## update-tool-versions.py

Changes one tool's version in every file that pins it, including each Python
project that declares a supported development dependency. `--dry-run` shows the
changes without writing them.

```bash
python scripts/update-tool-versions.py --tool python --version 3.14.0
python scripts/update-tool-versions.py --tool python-min --version 3.11
python scripts/update-tool-versions.py --tool ruff --version 0.15.0 --dry-run
```

`--tool` takes `python`, `python-min`, `uv`, `ruff`, `bun`, `mypy`, or `pytest`.

`mise.toml` holds the Python, uv, ruff, and Bun versions. The docs lockfile
holds the JavaScript formatter and linter versions.

The script edits `mise.toml` and the `pyproject.toml` files. Its tests are in
`scripts/script_tests/` and run with `mise run test`.

## fixtures.py

Keeps the sample uploads in `packages/core/sample/uploads.json` alive. The
plugin tests record against these links.

```bash
mise run fixtures:ping
PIXELDRAIN_API_KEY=... mise run fixtures:upload -- pixeldrain
GOFILE_TOKEN=... mise run fixtures:upload -- gofile
CYBERDROP_TOKEN=... mise run fixtures:upload -- cyberdrop
```

`ping` extracts every link and downloads each item in full. Gofile deletes files
that nobody downloads, and a full download counts. The byte counts must match
the files in `packages/core/sample`, so a host that serves an error page fails
the ping. It prints one line per link and exits 1 when any link fails.

Pixeldrain is the exception: `ping` reads its files from the API and downloads
nothing. Pixeldrain blocks a file as hotlinked once its downloads reach three
times its page views, and a script never registers a view, so weekly downloads
lock the samples. Each file's SHA-256 must match a sample. A free account's file
is deleted 60 days after the date the API reports as `date_last_view`, and with
no downloads that date never moves. The ping fails when fewer than 14 days are
left, so upload the samples again about every 45 days.

`upload` publishes the sample albums to Pixeldrain, Gofile or Cyberdrop and
rewrites that host's links in the manifest. Pixeldrain needs an API key from its
account page. Without `GOFILE_TOKEN`, Gofile creates a guest account and the
script prints its token, which is the only way to manage those folders later.
Cyberdrop needs the token shown in its dashboard. It reuses the account's
`images` and `videos` albums, so their links survive a re-upload. Uploading a
file the account already holds returns that file and leaves it in its album.
Cyberdrop's public album pages are cached on the server and can show 0 files for
hours after an upload. Bunkr takes uploads only through its dashboard; update
its links in the manifest by hand.

After an upload, run `mise run test-record` for that plugin and commit the
manifest, cassettes and snapshots together.

## gofile_salt.py

Checks that `BUILTIN_SALT` in the Gofile plugin matches the salt gofile.io
serves. Gofile rotates it every few months, and a stale salt makes every Gofile
extraction fail with a 401.

```bash
mise run gofile:salt
mise run gofile:salt -- --script saved-wt.obf.js
```

The salt is obfuscated and decoded at runtime, so `gofile_salt.js` runs
`https://gofile.io/js/wt.obf.js` under Bun in a `node:vm` context and records
the string its `generateWT` hashes. The salt is the last `::` field. It prints
`Gofile salt unchanged` and exits 0, or names both salts and exits 1. `node:vm`
is not a sandbox: run it where no secret is in reach. The weekly `live.yml` run
does this in a job without secrets.
