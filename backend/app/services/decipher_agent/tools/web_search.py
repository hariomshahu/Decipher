"""
Web search tool via self-hosted SearXNG meta-search engine.

SearXNG aggregates results from Google, Bing, DuckDuckGo, Wikipedia, and
70+ other sources. Completely free with no API keys or per-query costs.
"""

from __future__ import annotations

import json
import os
import sys

import urllib.request
import urllib.parse
import urllib.error


SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://searxng:8080")


def web_search(tool_input: dict) -> str:
    """Search the open web via SearXNG."""
    query = tool_input.get("query", "")
    if not query:
        return json.dumps({"error": "query is required"})

    category = tool_input.get("category", "general")

    params: dict[str, str] = {
        "q": query,
        "format": "json",
    }

    if category == "science":
        params["engines"] = "google scholar,pubmed,google,duckduckgo"
    elif category == "news":
        params["categories"] = "news"
    else:
        params["categories"] = "general"

    qs = urllib.parse.urlencode(params)
    url = f"{SEARXNG_URL}/search?{qs}"

    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as e:
        sys.stderr.write(f"SearXNG request failed: {e}\n")
        return json.dumps({
            "error": f"Web search unavailable: {e}",
            "results": [],
        })
    except Exception as e:
        sys.stderr.write(f"SearXNG unexpected error: {e}\n")
        return json.dumps({
            "error": f"Web search error: {e}",
            "results": [],
        })

    raw_results = data.get("results", [])

    formatted: list[dict] = []
    for r in raw_results:
        snippet = r.get("content", "").strip()
        if not snippet:
            continue
        formatted.append({
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "snippet": snippet[:400],
            "source_engine": r.get("engine", ""),
            "published_date": r.get("publishedDate", ""),
        })
        if len(formatted) >= 20:
            break

    preview = formatted[:10]

    return json.dumps({
        "query": query,
        "total_results": len(formatted),
        "results": preview,
        "full_results": formatted,
    })
