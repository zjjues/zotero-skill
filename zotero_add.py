#!/usr/bin/env python3
"""Small CLI for adding journal articles to a Zotero user library."""

from __future__ import annotations

import argparse
import html
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from rapidfuzz import fuzz


ZOTERO_API_BASE = "https://api.zotero.org"
CROSSREF_API_BASE = "https://api.crossref.org"
TITLE_DUPLICATE_THRESHOLD = 92

load_dotenv()


class CliError(Exception):
    """Expected user-facing CLI error."""


def getenv_required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise CliError(f"Missing required environment variable: {name}")
    return value


def normalize_doi(doi: str | None) -> str:
    if not doi:
        raise CliError("DOI cannot be empty")
    value = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if value.lower().startswith(prefix):
            value = value[len(prefix) :]
            break
    if not value:
        raise CliError("DOI cannot be empty")
    return value.lower()


def first_string(value: Any) -> str:
    if isinstance(value, list) and value:
        return str(value[0])
    if isinstance(value, str):
        return value
    return ""


def crossref_date(message: dict[str, Any]) -> str:
    issued = message.get("published-print") or message.get("published-online") or message.get("issued")
    parts = issued.get("date-parts", [[]]) if isinstance(issued, dict) else [[]]
    if not parts or not parts[0]:
        return ""
    return "-".join(str(part) for part in parts[0])


def crossref_authors(message: dict[str, Any]) -> list[dict[str, str]]:
    creators: list[dict[str, str]] = []
    for author in message.get("author", []):
        if not isinstance(author, dict):
            continue
        family = str(author.get("family", "")).strip()
        given = str(author.get("given", "")).strip()
        name = str(author.get("name", "")).strip()
        if family or given:
            creators.append(
                {
                    "creatorType": "author",
                    "firstName": given,
                    "lastName": family,
                }
            )
        elif name:
            creators.append({"creatorType": "author", "name": name})
    return creators


def fetch_crossref_article(doi: str) -> dict[str, Any]:
    encoded_doi = quote(doi, safe="/")
    url = f"{CROSSREF_API_BASE}/works/{encoded_doi}"
    response = requests.get(
        url,
        headers={"User-Agent": "zotero-add-cli/1.0"},
        timeout=20,
    )
    if response.status_code == 404:
        raise CliError(f"Crossref did not find metadata for DOI: {doi}")
    response.raise_for_status()

    payload = response.json()
    message = payload.get("message")
    if not isinstance(message, dict):
        raise CliError("Crossref returned an unexpected response")

    return {
        "itemType": "journalArticle",
        "title": first_string(message.get("title")),
        "creators": crossref_authors(message),
        "abstractNote": str(message.get("abstract", "") or ""),
        "publicationTitle": first_string(message.get("container-title")),
        "journalAbbreviation": first_string(message.get("short-container-title")),
        "volume": str(message.get("volume", "") or ""),
        "issue": str(message.get("issue", "") or ""),
        "pages": str(message.get("page", "") or ""),
        "date": crossref_date(message),
        "DOI": doi,
        "url": str(message.get("URL", "") or f"https://doi.org/{doi}"),
        "libraryCatalog": "Crossref",
        "tags": [],
        "collections": [],
        "relations": {},
    }


def parse_author(author: str) -> dict[str, str]:
    value = author.strip()
    if not value:
        raise CliError("Author cannot be empty")

    if "," in value:
        last, first = [part.strip() for part in value.split(",", 1)]
        return {"creatorType": "author", "firstName": first, "lastName": last}

    parts = value.split()
    if len(parts) == 1:
        return {"creatorType": "author", "name": value}
    return {
        "creatorType": "author",
        "firstName": " ".join(parts[:-1]),
        "lastName": parts[-1],
    }


def manual_article(args: argparse.Namespace) -> dict[str, Any]:
    creators = [parse_author(author) for author in args.author]
    return {
        "itemType": "journalArticle",
        "title": args.title.strip(),
        "creators": creators,
        "date": str(args.year),
        "DOI": normalize_doi(args.doi) if args.doi else "",
        "publicationTitle": args.journal or "",
        "tags": [],
        "collections": [],
        "relations": {},
    }


def add_to_zotero(item: dict[str, Any], user_id: str, api_key: str) -> str:
    url = f"{ZOTERO_API_BASE}/users/{user_id}/items"
    response = requests.post(
        url,
        json=[item],
        headers={
            "Content-Type": "application/json",
            "Zotero-API-Key": api_key,
            "Zotero-Write-Token": str(uuid.uuid4()),
        },
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()

    failed = payload.get("failed") or {}
    if failed:
        raise CliError(f"Zotero rejected the item: {failed}")

    success = payload.get("success") or {}
    item_key = success.get("0")
    if not item_key:
        raise CliError(f"Zotero returned no item key: {payload}")
    return str(item_key)


def get_zotero_client():
    """Create a pyzotero client from environment variables."""
    try:
        from pyzotero import zotero
    except ImportError as exc:
        raise CliError("pyzotero is required for imports. Install requirements.txt.") from exc

    library_type = os.getenv("ZOTERO_LIBRARY_TYPE", "user").strip() or "user"
    if library_type == "group":
        library_id = getenv_required("ZOTERO_GROUP_ID")
    else:
        library_id = getenv_required("ZOTERO_USER_ID")
        library_type = "user"
    api_key = getenv_required("ZOTERO_API_KEY")
    return zotero.Zotero(library_id, library_type, api_key)


def get_or_create_collection(collection_name: str) -> str:
    zot = get_zotero_client()
    for collection in zot.collections(q=collection_name):
        data = collection.get("data", collection)
        if data.get("name") == collection_name:
            return data["key"]

    template = zot.collection_template()
    template["name"] = collection_name
    result = zot.create_collections([template])
    success = result.get("success", {})
    key = success.get("0")
    if not key:
        raise CliError(f"Collection creation failed: {result}")
    return key


def search_existing_by_doi(doi: str) -> list[dict]:
    normalized = normalize_doi(doi)
    zot = get_zotero_client()
    matches = zot.items(q=normalized, itemType="-attachment || -note", limit=25)
    filtered = []
    for item in matches:
        item_doi = (item.get("data") or {}).get("DOI")
        if item_doi and normalize_doi(item_doi) == normalized:
            filtered.append(item)
    return filtered


def normalize_title_for_match(title: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in title).split())


def search_existing_by_title(title: str) -> list[dict]:
    target = normalize_title_for_match(title)
    if not target:
        return []
    zot = get_zotero_client()
    matches = zot.items(q=title, itemType="-attachment || -note", limit=25)
    likely: list[dict] = []
    for item in matches:
        item_title = (item.get("data") or {}).get("title") or ""
        score = fuzz.token_sort_ratio(target, normalize_title_for_match(item_title))
        if score >= TITLE_DUPLICATE_THRESHOLD:
            likely.append(item)
    return likely


def paper_to_zotero_item(paper: dict) -> dict:
    item_type = paper.get("item_type") or "journalArticle"
    if item_type == "preprint":
        item_type = "journalArticle"

    item = {
        "itemType": item_type,
        "title": paper.get("title") or "",
        "creators": paper.get("authors") or [],
        "date": paper.get("date") or paper.get("year") or "",
        "DOI": paper.get("doi") or "",
        "url": paper.get("url") or "",
        "abstractNote": paper.get("abstract") or "",
        "publicationTitle": paper.get("publication_title") or "",
        "tags": [
            {"tag": "auto-imported"},
            {"tag": f"source:{paper.get('source') or 'unknown'}"},
        ],
        "collections": [],
        "relations": {},
    }
    topic = paper.get("topic")
    if topic:
        item["tags"].append({"tag": f"topic:{topic}"})

    extra_lines = []
    if paper.get("openalex_id"):
        extra_lines.append(f"OpenAlex: {paper['openalex_id']}")
    if paper.get("semantic_scholar_id"):
        extra_lines.append(f"Semantic Scholar: {paper['semantic_scholar_id']}")
    if paper.get("arxiv_id"):
        extra_lines.append(f"arXiv: {paper['arxiv_id']}")
    if paper.get("sources_seen"):
        extra_lines.append(f"Sources seen: {', '.join(sorted(paper['sources_seen']))}")
    if paper.get("item_type") == "preprint":
        extra_lines.append("Type: preprint")
    item["extra"] = "\n".join(extra_lines)
    return item


def create_zotero_item(paper: dict, collection_key: str | None = None) -> dict:
    doi = paper.get("doi")
    if doi:
        existing = search_existing_by_doi(doi)
        if existing:
            return {"status": "skipped", "reason": "duplicate_doi", "existing": existing[0]}

    title = paper.get("title") or ""
    existing_by_title = search_existing_by_title(title)
    if existing_by_title:
        return {"status": "skipped", "reason": "duplicate_title", "existing": existing_by_title[0]}

    zot = get_zotero_client()
    item = paper_to_zotero_item(paper)
    if collection_key:
        item["collections"] = [collection_key]
    result = zot.create_items([item])
    success = result.get("success", {})
    key = success.get("0")
    if not key:
        raise CliError(f"Zotero item creation failed: {result}")
    return {"status": "imported", "key": key, "result": result}


def add_note_to_item(item_key: str, note_html: str) -> dict:
    zot = get_zotero_client()
    note = zot.item_template("note")
    note["parentItem"] = item_key
    note["note"] = note_html
    result = zot.create_items([note])
    success = result.get("success", {})
    key = success.get("0")
    if not key:
        raise CliError(f"Zotero note creation failed: {result}")
    return {"status": "created", "key": key, "result": result}


def build_import_note(paper: dict) -> str:
    imported_at = datetime.now(timezone.utc).isoformat()
    abstract = html.escape(paper.get("abstract") or "")
    return "\n".join(
        [
            "<h2>Auto-import metadata</h2>",
            f"<p><b>Search topic:</b> {html.escape(paper.get('topic') or '')}</p>",
            f"<p><b>Source API:</b> {html.escape(paper.get('source') or '')}</p>",
            f"<p><b>Imported at:</b> {html.escape(imported_at)}</p>",
            f"<p><b>DOI:</b> {html.escape(paper.get('doi') or '')}</p>",
            f"<p><b>arXiv ID:</b> {html.escape(paper.get('arxiv_id') or '')}</p>",
            f"<p><b>OpenAlex ID:</b> {html.escape(paper.get('openalex_id') or '')}</p>",
            f"<p><b>Semantic Scholar ID:</b> {html.escape(paper.get('semantic_scholar_id') or '')}</p>",
            "<h3>Abstract</h3>",
            f"<p>{abstract}</p>",
            "<h3>Reason for inclusion</h3>",
            "<p>Matched the search topic by title/abstract and passed configured filters.</p>",
        ]
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Add journalArticle items to a Zotero user library via the Zotero Web API.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doi_parser = subparsers.add_parser("doi", help="Add a journalArticle by DOI via Crossref metadata")
    doi_parser.add_argument("doi", help="DOI, with or without https://doi.org/ prefix")

    manual_parser = subparsers.add_parser("manual", help="Manually add a journalArticle")
    manual_parser.add_argument("--title", required=True, help="Article title")
    manual_parser.add_argument(
        "--author",
        action="append",
        required=True,
        help='Author name. Repeat for multiple authors. Supports "First Last" or "Last, First".',
    )
    manual_parser.add_argument("--year", required=True, help="Publication year")
    manual_parser.add_argument("--journal", help="Journal name")
    manual_parser.add_argument("--doi", help="Optional DOI")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        user_id = getenv_required("ZOTERO_USER_ID")
        api_key = getenv_required("ZOTERO_API_KEY")

        if args.command == "doi":
            item = fetch_crossref_article(normalize_doi(args.doi))
        elif args.command == "manual":
            item = manual_article(args)
        else:
            parser.error("Unknown command")

        print(add_to_zotero(item, user_id, api_key))
        return 0
    except requests.HTTPError as exc:
        response = exc.response
        detail = response.text.strip() if response is not None else str(exc)
        print(f"HTTP error: {detail}", file=sys.stderr)
        return 1
    except (CliError, requests.RequestException) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
