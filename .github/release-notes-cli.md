megaloader-cli 0.3.0 is out.

This release comes six weeks after 0.2.2. Upgrade now if you download from
Bunkr, Gofile, PixelDrain or Rule34: the CLI now requires megaloader 0.4.0,
which repairs those four plugins. 0.2.2 with megaloader 0.3.0 no longer
downloads from them.

Rule34 now needs an account. Set `RULE34_API_KEY` and `RULE34_USER_ID` before
you run the CLI; both values are on
https://rule34.xxx/index.php?page=account&s=options. Gofile downloads need the
account cookie that each extracted item carries, and the CLI sends it.

`megaloader download` is safer with names it gets from a site:

- A collection named `..` or a name with control characters stays inside the
  output directory. Windows device names such as `con` and `nul` get a `_`
  prefix.
- Two files with the same name in one run no longer overwrite each other. The
  second one is saved as `name (2).ext`.
- A download writes to a `.part` file and renames it when complete. Before, a
  run stopped with Ctrl-C left a truncated file that the next run skipped as
  already downloaded.
- Square brackets in a file or collection name print as text. Before, Rich read
  them as markup.

`megaloader plugins` prints one line per plugin, its name and its domains,
instead of one line per domain. The "Using plugin" line shows the same name,
`pixeldrain` instead of `PixelDrain`, and it now appears for a URL with a port
or an uppercase host. The rest is tests and dependency pins.

There are no changes to commands or flags, and `--json` output keeps its shape.

## Known problems

Gofile rotates its website-token salt every few months. When it rotates before
the next release, Gofile downloads fail with a 401. Set `GOFILE_SALT` to the
value in https://gofile.io/js/wt.obf.js until a release carries it.

## What to do

Upgrade with `pip install -U megaloader-cli`, or download `megaloader-cli-linux`
or `megaloader-cli-windows.exe` from the release assets. Report problems at
https://github.com/totallynotdavid/megaloader/issues.
