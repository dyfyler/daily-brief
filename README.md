# Daily Brief

A personal news page: major news outlets plus new papers from researchers you follow.

## Viewing it

The page is published with GitHub Pages at https://dyfyler.github.io/daily-brief/ and works on a phone. You can also open `index.html` locally. It reads `data/articles.js`, which the scheduled task rewrites.

## How it refreshes

A cloud scheduled task, "Daily Brief refresh", runs three times a day on Anthropic's servers against this repository and pushes the result:

1. `py pipeline.py fetch` pulls the feeds and papers into `data/candidates.json`.
2. Claude reads `CURATION.md` and the candidates, then writes `data/selection.json` (which items, in what order, with summaries).
3. `py pipeline.py build` merges the two into `data/articles.js`.

## Changing what you see

| To change | Edit |
|---|---|
| What gets picked, how many, tone of summaries, your interests | `CURATION.md` |
| News outlets and feeds | `feeds` in `config.json` |
| Researchers you follow | `authors` in `config.json` (name plus OpenAlex author id, found by searching the name at openalex.org) |
| How far back news and papers go | `news_window_hours`, `research_window_days` in `config.json` |

Papers come from OpenAlex, not Google Scholar, so a new paper can appear a few days later than a Scholar alert would.

To refresh on demand or steer a single run from your phone, start a cloud session on this repository in the Claude app and ask for a refresh.
