# Zotero Research Skill

Use this skill when the user wants to search academic papers by topic, deduplicate them, rank them, and save selected references to Zotero.

## Goal

Given a research topic, search scholarly metadata sources, deduplicate results, rank papers, and import selected papers into Zotero.

## Environment

Required environment variables:

- ZOTERO_USER_ID
- ZOTERO_API_KEY
- ZOTERO_LIBRARY_TYPE

Optional environment variables:

- ZOTERO_GROUP_ID
- SEMANTIC_SCHOLAR_API_KEY
- OPENALEX_MAILTO

Never print, log, or commit API keys.

## Default workflow

1. Parse the user's topic.
2. Search OpenAlex first.
3. Search arXiv if the topic is related to computer science, mathematics, physics, statistics, quantitative biology, quantitative finance, or electrical engineering.
4. Search Semantic Scholar if available.
5. Use Crossref to enrich DOI metadata when a DOI is present.
6. Normalize all results into a common paper schema.
7. Deduplicate by DOI, arXiv ID, OpenAlex ID, Semantic Scholar ID, and fuzzy title matching.
8. Rank papers by:
   - topical relevance
   - publication year
   - citation count
   - source quality
   - availability of DOI or arXiv ID
9. Before importing, search Zotero for existing DOI or title matches.
10. Create or reuse a Zotero collection named after the topic.
11. Import selected papers into Zotero.
12. Add tags:
   - auto-imported
   - source:<source>
   - topic:<topic>
13. Add a child note with:
   - search topic
   - source API
   - abstract
   - reason for inclusion
   - imported timestamp

## Commands

Dry run:

```bash
python research_to_zotero.py --topic "<topic>" --limit 20 --dry-run
```

Import:

```bash
python research_to_zotero.py --topic "<topic>" --limit 20 --collection "<collection>" --yes
```

Recent papers:

```bash
python research_to_zotero.py --topic "<topic>" --limit 30 --since 2021 --sort relevance --dry-run
```

## Safety and quality rules

- Always run a dry run first unless the user explicitly asks to import immediately.
- Do not scrape Google Scholar.
- Do not download paywalled PDFs.
- Do not bypass publisher access controls.
- Prefer official public APIs.
- Do not create duplicate Zotero items.
- If metadata confidence is low, print the candidate but do not import it automatically.
