"""
Web page read tool -- fetches a URL, extracts text content, and analyzes it
with a specific focus using the LLM.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
import urllib.error

from app.services.llm import call_nova_pro, estimate_tokens


_MAX_PAGE_CHARS = 100_000
_STRIP_TAGS_RE = re.compile(r"<script[^>]*>.*?</script>", re.DOTALL | re.IGNORECASE)
_STYLE_RE = re.compile(r"<style[^>]*>.*?</style>", re.DOTALL | re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\n{3,}")


def _html_to_text(html: str) -> str:
    text = _STRIP_TAGS_RE.sub("", html)
    text = _STYLE_RE.sub("", text)
    text = _TAG_RE.sub(" ", text)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&nbsp;", " ").replace("&quot;", '"')
    text = _WHITESPACE_RE.sub("\n\n", text)
    return text.strip()


def web_page_read(tool_input: dict) -> str:
    """Fetch a web page and analyze its content with a specific focus."""
    url = tool_input.get("url", "")
    if not url:
        return json.dumps({"error": "url is required"})

    focus = tool_input.get("focus", "key findings and main content")

    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; DecipherBot/1.0)",
            "Accept": "text/html,application/xhtml+xml,text/plain",
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read()

            for encoding in ("utf-8", "latin-1", "ascii"):
                try:
                    html = raw.decode(encoding)
                    break
                except (UnicodeDecodeError, Exception):
                    continue
            else:
                html = raw.decode("utf-8", errors="replace")

    except urllib.error.HTTPError as e:
        return json.dumps({"error": f"HTTP {e.code}: {e.reason}", "url": url})
    except urllib.error.URLError as e:
        return json.dumps({"error": f"Could not reach URL: {e.reason}", "url": url})
    except Exception as e:
        sys.stderr.write(f"web_page_read error for {url}: {e}\n")
        return json.dumps({"error": f"Failed to fetch page: {e}", "url": url})

    if "html" in content_type.lower():
        page_text = _html_to_text(html)
    else:
        page_text = html

    if len(page_text) > _MAX_PAGE_CHARS:
        page_text = page_text[:_MAX_PAGE_CHARS]

    if len(page_text.strip()) < 100:
        return json.dumps({
            "url": url,
            "error": "Page content too short or could not be extracted",
            "content_length": len(page_text),
        })

    token_est = estimate_tokens(page_text)

    analysis_prompt = f"""Analyze this web page with focus on: {focus}

URL: {url}

Page content:
{page_text}

Provide a structured analysis:
1. **Page Overview**: What this page is about, publisher/author if identifiable
2. **Key Findings** relevant to "{focus}"
3. **Evidence & Data**: Specific data points, statistics, outcomes mentioned
4. **Conclusions**: Main takeaways
5. **Limitations**: Any caveats about the information

Be specific and thorough."""

    try:
        analysis = call_nova_pro(
            analysis_prompt,
            system_prompt=(
                "You are an expert analyst specializing in international development "
                "and public health research. Extract and structure the most relevant "
                "information from this web page."
            ),
            max_tokens=3000,
            temperature=0.3,
        )
    except Exception as e:
        return json.dumps({
            "error": f"Analysis failed: {e}",
            "url": url,
            "content_length": len(page_text),
        })

    return json.dumps({
        "url": url,
        "content_length": len(page_text),
        "estimated_tokens": token_est,
        "analysis": analysis,
    })
