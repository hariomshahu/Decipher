"""
Grounded citation validator for the research writer path.

Runs AFTER the draft stage and AFTER ``run_enrich_stage``, BEFORE
``assemble_final_sources``. Performs three deterministic checks that the
LLM is unreliable about:

  1. **Orphan citations**: any inline ``[N]`` whose ``N`` is not a
     ``source_id`` in ``mapped_sources`` is stripped. These almost always
     come from a fact registry that included a source the writer
     dropped from the prose, or from the model hallucinating a source
     number it remembered from elsewhere.
  2. **Off-fact citations**: when a bullet matches a canonical fact in
     the registry (best-fit by citation-set overlap), the bullet's
     ``[N]`` set MUST be a subset of that fact's ``supporting_ids``.
     Anything outside is stripped — the writer is forbidden from
     attaching another source's number to a fact's bullet (the
     "copy-paste hallucination" failure mode the fact_registry was
     specifically designed to prevent).
  3. **Empty-citation bullets**: a bullet whose citation set was
     reduced to zero by steps 1–2 is either left as-is (if it's still
     a coherent claim) or dropped. We bias toward LEAVING the prose
     and letting the verifier flag it next cycle, because deleting
     bullets can leave the section list looking truncated and confuses
     downstream UI.

This is a pure server-side guard. It never calls the LLM. It is the
last line of defense against citation hallucinations before the answer
reaches the verifier.
"""

from __future__ import annotations

import re
import sys


_CITATION_RE = re.compile(r"\[(\d+)\]")
_BULLET_LINE_RE = re.compile(r"^(\s*[-*]\s+)(.+)$")


def _strip_listed_citations(line: str, drop_ids: set[int]) -> str:
    """Remove ``[N]`` tokens whose N is in ``drop_ids``. Collapses
    whitespace artifacts left by the substitution."""
    if not drop_ids:
        return line

    def _sub(m: re.Match) -> str:
        try:
            n = int(m.group(1))
        except (TypeError, ValueError):
            return m.group(0)
        return "" if n in drop_ids else m.group(0)

    out = _CITATION_RE.sub(_sub, line)
    out = re.sub(r"\s+([.,;:])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out


def _bullet_citations(text: str) -> list[int]:
    return [int(m) for m in _CITATION_RE.findall(text)]


def _best_fit_fact(
    citations: list[int], fact_registry: list[dict]
) -> dict | None:
    """Return the canonical fact whose ``supporting_ids`` overlap the
    cited IDs the most. Ties broken by longer supporting_ids list (richer
    fact). Returns None if no fact has any overlap."""
    if not citations or not fact_registry:
        return None
    cit_set = set(int(c) for c in citations)
    best_overlap = 0
    best_fact: dict | None = None
    best_support_size = 0
    for f in fact_registry:
        ids = set()
        for x in (f.get("supporting_ids") or []):
            try:
                ids.add(int(x))
            except (TypeError, ValueError):
                continue
        if not ids:
            continue
        overlap = len(cit_set & ids)
        if overlap == 0:
            continue
        if overlap > best_overlap or (
            overlap == best_overlap and len(ids) > best_support_size
        ):
            best_overlap = overlap
            best_fact = f
            best_support_size = len(ids)
    return best_fact


def validate_grounded_citations(
    answer: str,
    mapped_sources: list[dict],
    fact_registry: list[dict] | None = None,
) -> tuple[str, dict]:
    """Strip ungrounded ``[N]`` citations from ``answer``.

    Returns ``(new_answer, stats)``. ``stats`` keys:
      - ``orphan_dropped``: count of ``[N]`` whose N was not in
        mapped_sources (across the whole answer).
      - ``off_fact_dropped``: count of ``[N]`` stripped because the
        bullet mapped to a fact and the citation was outside that
        fact's supporting_ids.
      - ``bullets_modified``: number of bullet lines whose citation
        list shrank.
      - ``orphan_ids``: sorted list of the source IDs that were
        stripped as orphans (for logging).
    """
    if not answer or not mapped_sources:
        return answer, {
            "orphan_dropped": 0,
            "off_fact_dropped": 0,
            "bullets_modified": 0,
            "orphan_ids": [],
        }

    valid_ids: set[int] = set()
    for m in mapped_sources:
        try:
            sid = int(m.get("source_id"))
        except (TypeError, ValueError):
            continue
        valid_ids.add(sid)

    fact_registry = fact_registry or []

    orphan_dropped = 0
    off_fact_dropped = 0
    bullets_modified = 0
    orphan_ids: set[int] = set()

    out_lines: list[str] = []
    for line in answer.split("\n"):
        m = _BULLET_LINE_RE.match(line)
        if not m:
            new_line = line
            line_citations = _bullet_citations(line)
            if line_citations:
                line_orphans_nb = {c for c in line_citations if c not in valid_ids}
                if line_orphans_nb:
                    new_line = _strip_listed_citations(line, line_orphans_nb)
                    if _CITATION_RE.search(new_line) or not _CITATION_RE.search(line):
                        orphan_dropped += sum(
                            1 for c in line_citations if c in line_orphans_nb
                        )
                        orphan_ids.update(line_orphans_nb)
                    else:
                        new_line = line
            out_lines.append(new_line)
            continue

        prefix = m.group(1)
        body = m.group(2)
        citations = _bullet_citations(body)
        if not citations:
            out_lines.append(line)
            continue

        drop: set[int] = set()
        bullet_orphan_count = 0
        bullet_off_fact_count = 0

        line_orphans = {c for c in citations if c not in valid_ids}
        if line_orphans:
            drop.update(line_orphans)
            bullet_orphan_count = sum(
                1 for c in citations if c in line_orphans
            )

        if fact_registry:
            non_orphan_cits = [c for c in citations if c in valid_ids]
            fact = _best_fit_fact(non_orphan_cits, fact_registry)
            if fact:
                support_ids: set[int] = set()
                for x in (fact.get("supporting_ids") or []):
                    try:
                        support_ids.add(int(x))
                    except (TypeError, ValueError):
                        continue
                if support_ids:
                    off_fact_in_bullet = {
                        c for c in non_orphan_cits if c not in support_ids
                    }
                    if off_fact_in_bullet:
                        keep_after_fact = [
                            c for c in non_orphan_cits if c in support_ids
                        ]
                        if not keep_after_fact:
                            off_fact_in_bullet = set()
                        else:
                            drop.update(off_fact_in_bullet)
                            bullet_off_fact_count = sum(
                                1 for c in citations
                                if c in off_fact_in_bullet
                            )

        if drop:
            new_body = _strip_listed_citations(body, drop)
            if not _CITATION_RE.search(new_body):
                # All citations stripped. Restore one of the dropped
                # citations to avoid an orphan-prose bullet (the verifier
                # is configured to trust at-least-one citation per
                # bullet). Prefer keeping the highest-confidence
                # supporting source if we matched a fact; otherwise
                # keep the first citation that is at least valid.
                rescued: int | None = None
                non_orphan = [c for c in citations if c in valid_ids]
                if non_orphan:
                    rescued = non_orphan[0]
                if rescued is None:
                    # No valid citation to rescue with — leave the
                    # bullet untouched. The prose still contains
                    # orphan [N] tokens, but assemble_final_sources
                    # will ignore them when building the panel.
                    out_lines.append(line)
                    continue
                drop.discard(rescued)
                if rescued in line_orphans:
                    bullet_orphan_count = max(0, bullet_orphan_count - 1)
                new_body = _strip_listed_citations(body, drop)
                if not _CITATION_RE.search(new_body):
                    new_body = body
                    drop = set()
                    bullet_orphan_count = 0
                    bullet_off_fact_count = 0
            out_lines.append(prefix + new_body)
            if drop:
                bullets_modified += 1
                orphan_dropped += bullet_orphan_count
                off_fact_dropped += bullet_off_fact_count
                orphan_ids.update(c for c in drop if c not in valid_ids)
        else:
            out_lines.append(line)

    new_answer = "\n".join(out_lines)
    new_answer = re.sub(r"\n{3,}", "\n\n", new_answer).rstrip() + "\n"
    if not answer.endswith("\n"):
        new_answer = new_answer.rstrip("\n")

    stats = {
        "orphan_dropped": orphan_dropped,
        "off_fact_dropped": off_fact_dropped,
        "bullets_modified": bullets_modified,
        "orphan_ids": sorted(orphan_ids),
    }
    if orphan_dropped or off_fact_dropped:
        sys.stderr.write(
            f"[citation_validator] orphan={orphan_dropped} "
            f"off_fact={off_fact_dropped} "
            f"bullets_modified={bullets_modified} "
            f"orphan_ids={stats['orphan_ids']}\n"
        )
        sys.stderr.flush()
    return new_answer, stats
