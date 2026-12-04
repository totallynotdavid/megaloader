# Scripts

Run these from the repository root.

## generate-logo.py

Writes the project logo to `apps/docs/megaloader/public/logo.svg`.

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

`ping` extracts every link and downloads each item in full. Pixeldrain and
Gofile delete files that nobody downloads, and a full download counts. The byte
counts must match the files in `packages/core/sample`, so a host that serves an
error page fails the ping. It prints one line per link and exits 1 when any link
fails.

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
