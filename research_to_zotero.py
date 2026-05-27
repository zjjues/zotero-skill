#!/usr/bin/env python3
"""Search papers by topic, deduplicate them, and optionally import into Zotero."""

from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Any

from dotenv import load_dotenv
from rapidfuzz import fuzz

from search_papers import search_sources
from zotero_add import (
    CliError,
    add_note_to_item,
    build_import_note,
    create_zotero_item,
    get_or_create_collection,
)


load_dotenv()

FUZZY_TITLE_THRESHOLD = 92


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    value = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if value.lower().startswith(prefix):
            value = value[len(prefix) :]
            break
    return value.lower() or None


def normalize_title(title: str) -> str:
    return re.sub(r"\s+", " ", "".join(ch.lower() if ch.isalnum() else " " for ch in title)).strip()


def richer_value(current: Any, incoming: Any) -> Any:
    if current in (None, "", []):
        return incoming
    if incoming in (None, "", []):
        return current
    if isinstance(current, str) and isinstance(incoming, str):
        return incoming if len(incoming) > len(current) else current
    if isinstance(current, int) and isinstance(incoming, int):
        return max(current, incoming)
    return current


def merge_papers(existing: dict, incoming: dict) -> dict:
    merged = dict(existing)
    for key, value in incoming.items():
        if key == "source":
            continue
        merged[key] = richer_value(merged.get(key), value)

    sources_seen = set(existing.get("sources_seen") or [])
    sources_seen.add(existing.get("source"))
    sources_seen.add(incoming.get("source"))
    merged["sources_seen"] = {source for source in sources_seen if source}
    if incoming.get("citation_count") and (
        not existing.get("citation_count") or incoming["citation_count"] > existing["citation_count"]
    ):
        merged["citation_count"] = incoming["citation_count"]
    return merged


def deduplicate_papers(papers: list[dict]) -> list[dict]:
    unique: list[dict] = []
    doi_index: dict[str, int] = {}
    arxiv_index: dict[str, int] = {}
    openalex_index: dict[str, int] = {}
    semantic_index: dict[str, int] = {}

    for paper in papers:
        paper = dict(paper)
        paper["doi"] = normalize_doi(paper.get("doi"))
        paper.setdefault("sources_seen", {paper.get("source")} if paper.get("source") else set())

        match_index = None
        for key, index in (
            (paper.get("doi"), doi_index),
            (paper.get("arxiv_id"), arxiv_index),
            (paper.get("openalex_id"), openalex_index),
            (paper.get("semantic_scholar_id"), semantic_index),
        ):
            if key and key in index:
                match_index = index[key]
                break

        title = normalize_title(paper.get("title") or "")
        if match_index is None and title:
            for idx, existing in enumerate(unique):
                score = fuzz.token_sort_ratio(title, normalize_title(existing.get("title") or ""))
                if score >= FUZZY_TITLE_THRESHOLD:
                    match_index = idx
                    break

        if match_index is None:
            unique.append(paper)
            idx = len(unique) - 1
        else:
            unique[match_index] = merge_papers(unique[match_index], paper)
            idx = match_index

        current = unique[idx]
        if current.get("doi"):
            doi_index[current["doi"]] = idx
        if current.get("arxiv_id"):
            arxiv_index[current["arxiv_id"]] = idx
        if current.get("openalex_id"):
            openalex_index[current["openalex_id"]] = idx
        if current.get("semantic_scholar_id"):
            semantic_index[current["semantic_scholar_id"]] = idx

    return unique


def rank_score(paper: dict, topic: str) -> tuple[float, int, int, int, int]:
    haystack = " ".join([paper.get("title") or "", paper.get("abstract") or ""])
    relevance = fuzz.token_set_ratio(topic, haystack)
    year = int(paper["year"]) if str(paper.get("year") or "").isdigit() else 0
    citations = int(paper.get("citation_count") or 0)
    has_identifier = 1 if paper.get("doi") or paper.get("arxiv_id") else 0
    completeness = sum(
        1
        for key in ("title", "authors", "abstract", "publication_title", "url")
        if paper.get(key)
    )
    return (relevance, year, citations, has_identifier, completeness)


def rank_papers(papers: list[dict], topic: str) -> list[dict]:
    return sorted(papers, key=lambda paper: rank_score(paper, topic), reverse=True)


def render_table(papers: list[dict], topic: str) -> None:
    try:
        from rich.console import Console
        from rich.table import Table
    except ImportError:
        for idx, paper in enumerate(papers, start=1):
            identifier = paper.get("doi") or paper.get("arxiv_id") or ""
            print(f"{idx}. {paper.get('title')} | {paper.get('year') or ''} | {identifier}")
        return

    table = Table(title=f"Candidate papers for: {topic}")
    table.add_column("#", justify="right")
    table.add_column("Title", overflow="fold", max_width=60)
    table.add_column("Year", justify="right")
    table.add_column("DOI/arXiv", overflow="fold", max_width=28)
    table.add_column("Source")
    table.add_column("Cites", justify="right")
    table.add_column("URL", overflow="fold", max_width=36)
    for idx, paper in enumerate(papers, start=1):
        identifier = paper.get("doi") or paper.get("arxiv_id") or ""
        table.add_row(
            str(idx),
            paper.get("title") or "",
            paper.get("year") or "",
            identifier,
            paper.get("source") or "",
            str(paper.get("citation_count") or ""),
            paper.get("url") or "",
        )
    Console().print(table)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search papers by topic and import selected references into Zotero.")
    parser.add_argument("--topic", required=True, help="Research topic to search")
    parser.add_argument("--limit", type=int, default=20, help="Maximum number of ranked candidates to show/import")
    parser.add_argument("--since", type=int, help="Only include papers published since this year")
    parser.add_argument("--collection", help="Zotero collection name")
    parser.add_argument("--sources", nargs="+", default=["openalex"], help="Sources: openalex crossref arxiv semantic_scholar")
    parser.add_argument("--min-citations", type=int, default=0, help="Minimum citation count")
    parser.add_argument("--dry-run", action="store_true", help="Search and display candidates without importing")
    parser.add_argument("--yes", action="store_true", help="Actually import candidates into Zotero")
    parser.add_argument("--sort", choices=["relevance"], default="relevance")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    dry_run = True if not args.yes else bool(args.dry_run)

    if args.limit < 1:
        print("Error: --limit must be at least 1", file=sys.stderr)
        return 1

    try:
        papers = search_sources(args.topic, args.sources, max(args.limit, 1), args.since)
        papers = [paper for paper in papers if int(paper.get("citation_count") or 0) >= args.min_citations]
        papers = deduplicate_papers(papers)
        papers = rank_papers(papers, args.topic)[: args.limit]
        for paper in papers:
            paper["topic"] = args.topic

        if not papers:
            print("No papers found.")
            return 0

        render_table(papers, args.topic)

        if dry_run:
            print("\nDry run only. No Zotero items were created. Use --yes to import.")
            return 0

        collection_name = args.collection or os.getenv("ZOTERO_COLLECTION_NAME") or args.topic
        collection_key = get_or_create_collection(collection_name)
        print(f"\nImporting into Zotero collection: {collection_name}")
        for paper in papers:
            result = create_zotero_item(paper, collection_key)
            if result["status"] == "skipped":
                existing = result.get("existing", {}).get("data", {})
                print(f"SKIP duplicate ({result['reason']}): {existing.get('key') or existing.get('title')}")
                continue
            item_key = result["key"]
            add_note_to_item(item_key, build_import_note(paper))
            print(f"IMPORTED {item_key}: {paper.get('title')}")
        return 0
    except (CliError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
