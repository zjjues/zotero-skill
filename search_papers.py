"""Search public scholarly metadata APIs and normalize paper records."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import quote

import requests
from dotenv import load_dotenv


load_dotenv()

OPENALEX_API = "https://api.openalex.org/works"
CROSSREF_API = "https://api.crossref.org/works"
ARXIV_API = "http://export.arxiv.org/api/query"
SEMANTIC_SCHOLAR_API = "https://api.semanticscholar.org/graph/v1/paper/search"


def normalize_doi_value(doi: str | None) -> str | None:
    if not doi:
        return None
    value = doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if value.lower().startswith(prefix):
            value = value[len(prefix) :]
            break
    return value.lower() or None


def parse_person_name(name: str) -> dict[str, str]:
    value = " ".join((name or "").strip().split())
    if not value:
        return {"firstName": "", "lastName": ""}
    if "," in value:
        last, first = [part.strip() for part in value.split(",", 1)]
        return {"firstName": first, "lastName": last}
    parts = value.split()
    if len(parts) == 1:
        return {"firstName": "", "lastName": value}
    return {"firstName": " ".join(parts[:-1]), "lastName": parts[-1]}


def first_string(value: Any) -> str | None:
    if isinstance(value, list) and value:
        return str(value[0]).strip() or None
    if isinstance(value, str):
        return value.strip() or None
    return None


def date_from_parts(message: dict[str, Any]) -> str | None:
    issued = message.get("published-print") or message.get("published-online") or message.get("issued")
    parts = issued.get("date-parts", [[]]) if isinstance(issued, dict) else [[]]
    if not parts or not parts[0]:
        return None
    return "-".join(str(part) for part in parts[0])


def restore_openalex_abstract(inverted_index: dict | None) -> str | None:
    if not inverted_index:
        return None
    words: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        for position in positions:
            words.append((int(position), word))
    return " ".join(word for _, word in sorted(words)) or None


def infer_item_type(raw_type: str | None) -> str:
    value = (raw_type or "").lower()
    if "book" in value and "chapter" in value:
        return "bookSection"
    if "book" in value:
        return "book"
    if "proceed" in value or "conference" in value:
        return "conferencePaper"
    if "preprint" in value:
        return "preprint"
    return "journalArticle"


def normalize_paper(raw: dict, source: str) -> dict:
    if source == "openalex":
        location = raw.get("primary_location") or {}
        source_info = location.get("source") or {}
        authors = [
            parse_person_name((authorship.get("author") or {}).get("display_name", ""))
            for authorship in raw.get("authorships", [])
            if isinstance(authorship, dict)
        ]
        doi = normalize_doi_value(raw.get("doi"))
        return {
            "title": (raw.get("display_name") or "").strip(),
            "authors": authors,
            "year": str(raw.get("publication_year")) if raw.get("publication_year") else None,
            "date": raw.get("publication_date"),
            "doi": doi,
            "url": (location.get("landing_page_url") or raw.get("doi") or raw.get("id")),
            "abstract": restore_openalex_abstract(raw.get("abstract_inverted_index")),
            "publication_title": source_info.get("display_name") or raw.get("host_venue", {}).get("display_name"),
            "source": "openalex",
            "source_id": raw.get("id"),
            "arxiv_id": None,
            "openalex_id": raw.get("id"),
            "semantic_scholar_id": None,
            "citation_count": raw.get("cited_by_count"),
            "item_type": infer_item_type(raw.get("type")),
        }

    if source == "crossref":
        authors = [
            {
                "firstName": str(author.get("given", "")).strip(),
                "lastName": str(author.get("family") or author.get("name") or "").strip(),
            }
            for author in raw.get("author", [])
            if isinstance(author, dict)
        ]
        date = date_from_parts(raw)
        year = date.split("-", 1)[0] if date else None
        doi = normalize_doi_value(raw.get("DOI"))
        return {
            "title": first_string(raw.get("title")) or "",
            "authors": authors,
            "year": year,
            "date": date,
            "doi": doi,
            "url": raw.get("URL") or (f"https://doi.org/{doi}" if doi else None),
            "abstract": raw.get("abstract"),
            "publication_title": first_string(raw.get("container-title")),
            "source": "crossref",
            "source_id": doi,
            "arxiv_id": None,
            "openalex_id": None,
            "semantic_scholar_id": None,
            "citation_count": raw.get("is-referenced-by-count"),
            "item_type": infer_item_type(raw.get("type")),
        }

    if source == "arxiv":
        arxiv_id = raw.get("id", "").rsplit("/", 1)[-1]
        year = raw.get("published", "")[:4] or None
        pdf_url = None
        for link in raw.get("links", []):
            if getattr(link, "type", "") == "application/pdf":
                pdf_url = getattr(link, "href", None)
        return {
            "title": re.sub(r"\s+", " ", raw.get("title", "")).strip(),
            "authors": [parse_person_name(author.name) for author in raw.get("authors", [])],
            "year": year,
            "date": raw.get("published"),
            "doi": normalize_doi_value(getattr(raw, "arxiv_doi", None)),
            "url": raw.get("link") or pdf_url,
            "abstract": re.sub(r"\s+", " ", raw.get("summary", "")).strip() or None,
            "publication_title": "arXiv",
            "source": "arxiv",
            "source_id": arxiv_id,
            "arxiv_id": arxiv_id,
            "openalex_id": None,
            "semantic_scholar_id": None,
            "citation_count": None,
            "item_type": "preprint",
        }

    if source == "semantic_scholar":
        external_ids = raw.get("externalIds") or {}
        doi = normalize_doi_value(external_ids.get("DOI"))
        return {
            "title": (raw.get("title") or "").strip(),
            "authors": [parse_person_name(author.get("name", "")) for author in raw.get("authors", [])],
            "year": str(raw.get("year")) if raw.get("year") else None,
            "date": str(raw.get("year")) if raw.get("year") else None,
            "doi": doi,
            "url": raw.get("url") or (f"https://doi.org/{doi}" if doi else None),
            "abstract": raw.get("abstract"),
            "publication_title": raw.get("venue"),
            "source": "semantic_scholar",
            "source_id": raw.get("paperId"),
            "arxiv_id": external_ids.get("ArXiv"),
            "openalex_id": external_ids.get("OpenAlex"),
            "semantic_scholar_id": raw.get("paperId"),
            "citation_count": raw.get("citationCount"),
            "item_type": "journalArticle",
        }

    raise ValueError(f"Unsupported source: {source}")


def search_openalex(topic: str, limit: int = 20, since: int | None = None) -> list[dict]:
    params: dict[str, Any] = {"search": topic, "per-page": limit}
    filters = []
    if since:
        filters.append(f"from_publication_date:{since}-01-01")
    if filters:
        params["filter"] = ",".join(filters)
    if os.getenv("OPENALEX_MAILTO"):
        params["mailto"] = os.getenv("OPENALEX_MAILTO")
    response = requests.get(OPENALEX_API, params=params, timeout=25)
    response.raise_for_status()
    return [normalize_paper(item, "openalex") for item in response.json().get("results", [])]


def search_crossref(topic: str, limit: int = 20, since: int | None = None) -> list[dict]:
    params: dict[str, Any] = {"query.bibliographic": topic, "rows": limit}
    if since:
        params["filter"] = f"from-pub-date:{since}-01-01"
    response = requests.get(CROSSREF_API, params=params, headers={"User-Agent": "zotero-research-cli/1.0"}, timeout=25)
    response.raise_for_status()
    return [normalize_paper(item, "crossref") for item in response.json().get("message", {}).get("items", [])]


def search_arxiv(topic: str, limit: int = 20, since: int | None = None) -> list[dict]:
    try:
        import feedparser
    except ImportError as exc:
        raise RuntimeError("feedparser is required for arXiv searches. Install requirements.txt.") from exc

    params = f"search_query=all:{quote(topic)}&start=0&max_results={limit}&sortBy=relevance&sortOrder=descending"
    feed = feedparser.parse(f"{ARXIV_API}?{params}")
    papers = [normalize_paper(entry, "arxiv") for entry in feed.entries]
    if since:
        papers = [paper for paper in papers if paper.get("year") and int(paper["year"]) >= since]
    return papers


def search_semantic_scholar(topic: str, limit: int = 20, since: int | None = None) -> list[dict]:
    fields = "paperId,title,authors,year,abstract,venue,citationCount,externalIds,url"
    params: dict[str, Any] = {"query": topic, "limit": min(limit, 100), "fields": fields}
    if since:
        params["year"] = f"{since}-"
    headers = {}
    if os.getenv("SEMANTIC_SCHOLAR_API_KEY"):
        headers["x-api-key"] = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")
    response = requests.get(SEMANTIC_SCHOLAR_API, params=params, headers=headers, timeout=25)
    response.raise_for_status()
    return [normalize_paper(item, "semantic_scholar") for item in response.json().get("data", [])]


def enrich_with_crossref_by_doi(paper: dict) -> dict:
    doi = normalize_doi_value(paper.get("doi"))
    if not doi:
        return paper
    response = requests.get(f"{CROSSREF_API}/{quote(doi, safe='/')}", headers={"User-Agent": "zotero-research-cli/1.0"}, timeout=25)
    if response.status_code == 404:
        return paper
    response.raise_for_status()
    enriched = normalize_paper(response.json().get("message", {}), "crossref")
    merged = dict(enriched)
    for key, value in paper.items():
        if value not in (None, "", []):
            merged[key] = value
    merged["source"] = paper.get("source", enriched.get("source"))
    return merged


def search_sources(topic: str, sources: list[str], limit: int, since: int | None = None) -> list[dict]:
    handlers = {
        "openalex": search_openalex,
        "crossref": search_crossref,
        "arxiv": search_arxiv,
        "semantic_scholar": search_semantic_scholar,
    }
    results: list[dict] = []
    per_source_limit = max(limit, 1)
    for source in sources:
        if source not in handlers:
            raise ValueError(f"Unknown source: {source}")
        results.extend(handlers[source](topic, per_source_limit, since))
    return [paper for paper in results if paper.get("title")]
