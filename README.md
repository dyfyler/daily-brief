# Daily Brief

A personal news page: major news outlets plus new papers from researchers you follow.

## Viewing it

The page is published with GitHub Pages at https://dyfyler.github.io/daily-brief/ and works on a phone. You can also open `index.html` locally. It reads `data/articles.js`, which the scheduled task rewrites.

## How it refreshes

Two scheduled jobs work together, three times a day (7:00, 12:00 and 17:00 New York time):

1. A GitHub Action (`.github/workflows/fetch.yml`) runs `pipeline.py fetch` about 40 minutes earlier and commits `data/candidates.json`. The fetch lives here because Claude's cloud sandbox blocks outside websites.
2. The cloud scheduled task "Daily Brief refresh" reads `CURATION.md` and the candidates, writes `data/selection.json` (which items, in what order, with summaries), runs `pipeline.py build` to produce `data/articles.js`, and pushes to `main`.

To refresh on demand from your phone: in the GitHub app, run the "Fetch candidates" workflow, then start a cloud session on this repository in the Claude app and ask it to refresh the brief.

## The map

The map at the top shades each country by how many of the page's stories are happening there. Select a country, on the map or in the list under it, to see only its stories. The selecting agent tags each story with country codes (`places` in `data/selection.json`), following the Map section of `CURATION.md`. The map outline and drawing library load from the jsDelivr CDN; if that fails, the country list still works.

The agent's full run instructions live in `AGENT.md`, so they can be changed without touching the scheduled task.

## Changing what you see

| To change | Edit |
|---|---|
| What gets picked, how many, tone of summaries, your interests | `CURATION.md` |
| News outlets and feeds | `feeds` in `config.json` |
| Researchers you follow | `authors` in `config.json` (name plus OpenAlex author id, found by searching the name at openalex.org) |
| How far back news and papers go | `news_window_hours`, `research_window_days` in `config.json` |

Papers come from OpenAlex, not Google Scholar, so a new paper can appear a few days later than a Scholar alert would.
