megaloader 0.4.0 is out.

This release comes six weeks after 0.3.0. It is a repair release: four sites
changed under their plugins, and 0.3.0 no longer downloads from them.

Bunkr dropped the encrypted CDN URL. The plugin now follows the site's signed
download flow, and it knows the current domains, `bunkr.cr` and `bunkr.ac` among
them. Gofile rotated its website-token salt, and its downloads now need the
account cookie, which each item carries in `DownloadItem.headers`. When the salt
rotates again, the 401 error names `GOFILE_SALT` and where to find the new
value. PixelDrain lists and files now come from its JSON API, not from data
scraped out of the viewer page.

Rule34 answers every HTML page with a CAPTCHA, so the plugin now reads posts
only through the API. The API refuses requests without an account. Pass
`api_key` and `user_id`, or set `RULE34_API_KEY` and `RULE34_USER_ID`. Both
values are on https://rule34.xxx/index.php?page=account&s=options. Without them
the plugin raises `ExtractionError` with `category="auth"`. The scraping path it
replaces already failed for every caller.

Each plugin class now declares its `name` and `domains`, the registry builds
itself from them, and the new `megaloader.plugins.PLUGINS` tuple lists every
plugin. Every registered domain also matches its subdomains; before, only
`pixiv.net` did. A URL with a port, userinfo or an uppercase host now resolves,
where 0.3.0 raised `UnsupportedDomainError`.

Four smaller fixes:

- A persistent 429 keeps its `rate_limit` category after retries run out.
- A filename such as `a..b` is accepted. Only `.` and `..` are rejected.
- A Thothub title with a slash or backslash now makes a safe filename.
- Pixiv accepts an empty work list.

The rest is tests, docs, CI, dependency pins and a script that keeps the test
uploads alive.

## Breaking changes

The Thothub plugins report errors under their registered names. 0.3.0 used the
lowercase class names. `ExtractionError.source` is now `thothub-to` instead of
`thothubto`, and `thothub-vip` instead of `thothubvip`. The new values match the
names `extract(url, plugin=...)` already took.

```python
from megaloader.exceptions import ExtractionError

# before (0.3.0)
def is_thothub(e: ExtractionError) -> bool:
    return e.source in ("thothubto", "thothubvip")

# after (0.4.0)
def is_thothub(e: ExtractionError) -> bool:
    return e.source in ("thothub-to", "thothub-vip")
```

## Known problems

Gofile rotates its salt every few months. When it rotates before the next
release, Gofile extraction fails with a 401. Set `GOFILE_SALT` to the value in
https://gofile.io/js/wt.obf.js until a release carries it.

## What to do

Upgrade with `pip install -U megaloader`. If you use Rule34, set your API
credentials. If you download items with your own HTTP client, send
`DownloadItem.headers` with each request; Gofile refuses the download without
them. Report problems at https://github.com/totallynotdavid/megaloader/issues.
