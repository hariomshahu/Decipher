## How Decipher Generates Its Answers

*A plain-English explanation of the output generation architecture — written for a non-technical reader.*

---

### 1. What problem are we solving?

When a user asks Decipher a question like *"How to improve malnutrition in children under 5"*, we want the answer to be:

- **Comprehensive** — cover every angle the knowledge base and the web can support.
- **Trustworthy** — every sentence backed by a citation to a real source.
- **Readable** — organized into clear sections, not a wall of text.
- **Responsive** — the user sees progress on screen, not a silent spinner.
- **Smart across a conversation** — the third question should understand what the first and second were about.

A single call to a language model cannot reliably do all of this. So instead of one "big brain", Decipher works like a **small editorial team** with specialized roles, and each role is run by an AI model.

---

### 2. The team (who does what)

Think of the system as a newsroom:

| Role | Human analogy | What it does |
| --- | --- | --- |
| **Planner** | Managing editor | Reads the question, decides what the user really means, breaks it into sub-questions, and picks a writing style (concise vs. deep-dive vs. proposal). |
| **Clarifier** | Desk editor | Only runs when the question is ambiguous — asks the user a short clarifying question instead of guessing. |
| **Memory** | Note-taker | Remembers what was already discussed in the conversation so follow-up questions are understood in context. |
| **Researcher** | Reporter | Searches the internal knowledge base, the open web, documents, and specific web pages. Uses tools, reads results, decides if more searching is needed. |
| **Writer** | Staff writer | Takes the researcher's evidence and drafts a structured answer with inline citations `[23]`, `[15]`, etc. |
| **Verifier** | Fact-checker / copy editor | Re-reads the draft, flags shallow bullets, duplicated numbers, unsupported claims, repetitive phrasing. Sends specific problems back for a rewrite. |
| **Follow-ups generator** | Assignment desk | Proposes three good next questions the user might want to ask. |

Each role hands its work to the next one. If the Verifier is unhappy, the draft goes back to the Writer (or even back to the Researcher for more evidence) — up to a fixed budget of retries, then the best available answer ships.

---

### 3. The workflow, end-to-end

```mermaid
flowchart TD
    U([User question]) --> P[Prepare<br/>clean up query]
    P --> M[Memory<br/>load prior turns]
    M --> PL[Planner<br/>intent + sub-questions + style]
    PL -->|ambiguous| C[Clarifier<br/>ask user back]
    PL -->|clear| R[Researcher<br/>search KB + web + docs]
    R --> T{Need more<br/>searches?}
    T -->|yes| R
    T -->|no| W[Writer<br/>draft with citations]
    W --> V[Verifier<br/>quality checks]
    V -->|needs rewrite| W
    V -->|needs more evidence| R
    V -->|approved| F[Follow-up<br/>generator]
    C --> F
    F --> OUT([Final answer<br/>+ sources<br/>+ suggested follow-ups])

    classDef role fill:#eef4ff,stroke:#3b78d8,stroke-width:1px,color:#111
    classDef endpoint fill:#f3f8ee,stroke:#6aa84f,stroke-width:1px,color:#111
    class P,M,PL,C,R,W,V,F role
    class U,OUT endpoint
```

The **arrows that loop back** (Verifier → Writer, Verifier → Researcher) are why the output keeps improving turn after turn instead of being "one and done".

---

### 4. System components — where the information comes from

The diagram above showed the *roles*. This one shows the *systems* underneath them: which external services each role talks to when it does its job.

```mermaid
flowchart LR
    subgraph CLIENT["User's browser"]
        UI[Chat UI<br/>React frontend]
    end

    subgraph API["Backend API (FastAPI)"]
        CHAT[Chat endpoint<br/>/api/chat/stream]
        ORCH[Decipher Agent Orchestrator<br/>LangGraph pipeline]
    end

    subgraph ROLES["Agent roles"]
        PL2[Planner]
        R2[Researcher]
        W2[Writer]
        V2[Verifier]
        F2[Follow-ups]
    end

    subgraph BEDROCK["Amazon Bedrock"]
        LLM[Nova Pro LLM<br/>reasoning + writing]
        EMB[Titan Embeddings<br/>vectorize queries]
    end

    subgraph KB["Knowledge Base (internal library)"]
        VDB[(Pinecone<br/>vector index)]
        BM25[(BM25 keyword<br/>index)]
        S3[(Amazon S3<br/>original documents)]
    end

    subgraph WEB["Public web"]
        SEARX[SearXNG<br/>meta-search API]
        SITES[[Live web pages<br/>WHO, UNICEF, PubMed, …]]
    end

    UI -- question --> CHAT
    CHAT --> ORCH
    ORCH --> PL2
    ORCH --> R2
    ORCH --> W2
    ORCH --> V2
    ORCH --> F2

    PL2 -->|classify intent, plan sub-questions| LLM
    W2 -->|draft answer with citations| LLM
    V2 -->|quality review| LLM
    F2 -->|suggest follow-ups| LLM

    R2 -->|KB search| EMB
    EMB --> VDB
    R2 -->|keyword fallback| BM25
    VDB -- chunk IDs --> R2
    BM25 -- chunk IDs --> R2
    R2 -->|fetch full document| S3
    R2 -->|web search query| SEARX
    SEARX -->|result URLs + snippets| R2
    R2 -->|read specific web page| SITES

    CHAT -. SSE progress events .-> UI
    CHAT -. final answer + sources + follow-ups .-> UI

    classDef ext fill:#fff4e6,stroke:#d08030,stroke-width:1px,color:#111
    classDef internal fill:#eef4ff,stroke:#3b78d8,stroke-width:1px,color:#111
    classDef store fill:#f3eaff,stroke:#8a4fd8,stroke-width:1px,color:#111
    class UI,CHAT,ORCH,PL2,R2,W2,V2,F2 internal
    class LLM,EMB,SEARX,SITES ext
    class VDB,BM25,S3 store
```

**Component responsibilities in plain words:**

| Component | What it is | Why we need it |
| --- | --- | --- |
| **React chat UI** (`frontend-v2`) | What the user actually sees in the browser. | Sends the question, streams progress events, renders the final answer and source chips. |
| **Chat streaming endpoint** (`/api/chat/stream`) | The backend door the UI talks to. | Uses Server-Sent Events (SSE) so progress messages arrive as soon as they happen. |
| **Decipher Agent Orchestrator** (LangGraph) | The traffic controller inside the backend. | Decides which role runs next, passes state between roles, handles the retry loops. |
| **Amazon Bedrock — Nova Pro** | The large language model. | Every role that "thinks" or "writes" calls Nova Pro. Planner calls it once; Writer calls it per draft; Verifier calls it per review; Follow-ups calls it once. |
| **Amazon Bedrock — Titan Embeddings** | A second, smaller model. | Converts a question into a numeric vector so the Pinecone index can find semantically similar document chunks. |
| **Pinecone vector index** | Managed vector database. | Stores an embedding for every chunk of every document in our library. Lets us find documents by *meaning*, not just keywords. |
| **BM25 keyword index** | Classic lexical search. | Runs in parallel with Pinecone as a keyword fallback. Results from both are merged ("hybrid search"). |
| **Amazon S3** | Object storage. | Holds the original PDF / DOCX / HTML files. The vector index stores the `s3_key` for each chunk so the Researcher can pull the full text when a chunk looks promising. |
| **SearXNG** | Self-hosted meta-search API (runs in its own container). | Queries public search engines without us needing a paid API key. Returns result URLs and snippets. |
| **Live web pages** | WHO, UNICEF, PubMed, news sites, etc. | Fetched on demand by the `web_page_read` tool when the Researcher needs the full text of a specific link. |

**What a single question physically does:**

1. Browser → Chat endpoint (one HTTPS request, kept open for streaming).
2. Planner calls **Bedrock Nova Pro** once (~3 s) to classify the question and build a plan.
3. Researcher, per sub-question:
   a. Calls **Titan Embeddings** to turn the sub-question into a vector.
   b. Queries **Pinecone + BM25** in parallel, merges the top ~80 chunks.
   c. If a chunk looks high-value, pulls the full document from **S3**.
   d. Runs a **SearXNG** query, picks a few result URLs, fetches the live pages.
4. Writer calls **Nova Pro** to draft the answer (sometimes again to surgically rewrite flagged bullets).
5. Verifier calls **Nova Pro** once to review.
6. Follow-ups generator calls **Nova Pro** once.
7. Stream is closed; UI renders final answer + sources.

Every one of those calls is logged with timing, so we can see where the seconds go.

---

### 5. Walking through the real conversation you saw

The screenshot in your query is a three-turn conversation. Here is what each role did on each turn.

#### Turn 1 — *"how to improve malnutrition in children under 5"*

1. **Planner** recognized this as a broad policy-style question → chose the **"comprehensive proposal"** style and broke it into 4–5 sub-questions (treatment, prevention, community-level, implementation, …).
2. **Researcher** ran ~6 steps of knowledge-base + web search and gathered roughly 27 candidate sources.
3. **Writer** drafted the answer with the four top-level sections you see:
   - *Acute malnutrition treatment (CMAM, RUTF, …)*
   - *Preventive nutrition (breastfeeding, micronutrients, …)*
   - *Community-based and multisectoral interventions (BCC, WASH, …)*
   - *Implementation, coverage, and scaling evidence*
   - *Bottom line*
4. **Verifier** checked for shallow bullets, duplicate numbers, hedged findings, repetitive phrasing. Approved the draft.
5. **Follow-ups generator** produced the three suggested questions at the bottom — each one deliberately picks a different thread from the answer (RUTF composition, breastfeeding context, long-term outcomes of WASH/BCC).

The answer the user saw has the key properties we wanted:
- Every factual claim has a numbered citation like `[23]`, `[15]`, `[5][8]` — so any reviewer can trace it back to the original document listed in the *Sources* block.
- It cites **14 distinct sources** (1, 3, 4, 5, 8, 11, 13, 14, 15, 23, 24, 25, 26, 27), not just the top 3 or 4.
- Both **quantitative** evidence ("149 million stunted", "US$26–53 per DALY averted", "recovery rates 80–90%") and **qualitative** caveats ("borderline significant, P = 0.076", "retrospective study", "not generalizable") are surfaced.

#### Turn 2 — *"What are the specific components and nutritional contents of RUTFs…"*

This is the **first suggested follow-up** from turn 1 being clicked. Here the pipeline does something important:

1. **Memory** remembered that the conversation is about malnutrition in under-5s and that RUTF was defined in turn 1.
2. **Planner** classified this as a **narrowing / deep-dive** question (not a brand-new topic). It chose a more focused writing style with three tighter sections: *Components*, *Nutritional contents*, *Effectiveness in SAM*.
3. **Researcher** re-ran search with the RUTF-specific sub-questions and pulled a new set of sources (the numbers `[2], [3], [4], [5], [7], [14], [16], [20]…` are a different citation universe because it is a different sub-search).
4. **Writer** produced the deep-dive you see, with its own *Bottom line* and its own three suggested follow-ups.

This is why the follow-up chips feel useful — they are written with knowledge of what was already said, and clicking one gives a focused answer rather than re-answering the big question.

#### Turn 3 — *"How do different formulations of RUTFs… without peanuts or milk compare…"*

Another follow-up, and even more focused than turn 2:

1. **Planner** detected a **comparison** question and a **narrowed sub-topic** (peanut-free / milk-free RUTF).
2. **Researcher** pulled clinical-trial papers specifically on alternative formulations (sources `[21], [22], [23], [24], [25], [26], [27], [28]`).
3. **Writer** chose a shorter format — a one-sentence headline answer, then three comparison sections (effectiveness, nutritional content, clinical trial outcomes). No forced "bottom line" block, because at this depth the headline *is* the bottom line.
4. **Follow-ups generator** proposed three natural next questions (macro/micro-nutrient specifics, cost-effectiveness, long-term outcomes) — all forward-pointing, none repeating turn 2.

The progression **broad → narrower → narrowest** is a design goal, not an accident. The Planner explicitly tracks "scope signal" (widen, narrow, reset) across turns.

---

### 6. How we keep the answer high-quality

The Verifier is the least-glamorous but most-important role. On every draft it runs a battery of checks:

- **Citation coverage** — does every claim have a source? Are we using enough of the sources we retrieved?
- **Shallow-bullet detector** — "X is important for Y" with no number, no mechanism, no setting → flagged.
- **Duplicate-number detector** — the same statistic reused in two sections with different framing → flagged.
- **Hedged-finding detector** — phrases like *"could potentially contribute to…"* that say nothing → flagged.
- **Repetition / novelty check** — if two bullets in the same answer say the same thing, one gets flagged.
- **Heading whitelist** — the Writer is only allowed to use the section headings approved for that answer style; hallucinated section titles are stripped.

When the Verifier flags bullets specifically, the Writer uses a **surgical rewrite** — it rewrites only the flagged bullets with the original evidence in context, instead of throwing away the whole draft. This is how we improved the answer quality without blowing up the latency.

If the retry budget is exhausted, the current best draft is shipped with a log entry — we never loop forever.

---

### 7. What the user sees while this is happening

Because all of this takes several seconds, the backend streams **progress events** to the UI so the screen is never silent:

```
Analyzing your question...
Loading conversation context...                (turn 2 and 3 only)
Planned 4 sub-questions — targeting a comprehensive proposal.
Searching knowledge base…
Searching the web…
Reading document: "Management of Severe and Moderate Acute Malnutrition…"
Synthesizing answer…
Rewriting 3 flagged bullet(s)…                 (if Verifier found issues)
Reviewing answer quality…
Answer approved — generating suggested follow-ups...
[answer appears on screen]
[three follow-up chips appear]
```

The small "Searched knowledge base and web and documents and web page · 6 steps" line under each answer is a compact summary of those events.

---

### 8. Why this design, in one paragraph

A single AI call forced to be planner, researcher, writer, and fact-checker at once is mediocre at all four — it drops citations, it over-summarizes, and it cannot self-correct. By splitting the work into specialized roles with a Verifier that can send drafts back, Decipher produces answers that are more comprehensive (uses 10–15+ sources instead of 3–4), better structured (always in sections with a bottom line), better cited (every claim traceable), and more conversationally aware (understands follow-up questions in context) — while still responding in seconds, not minutes.

---

### 9. Glossary

- **RUTF** — Ready-to-use therapeutic food. Used in the example content, not part of our architecture.
- **Knowledge base (KB)** — our curated internal library of research documents, stored as PDFs/DOCX/HTML in S3 and indexed in Pinecone + BM25.
- **Citation** — the bracketed number like `[23]` in the answer, which maps to an entry in the *Sources* block.
- **Streaming events (SSE)** — Server-Sent Events. Short progress messages the backend sends to the UI over a kept-open HTTP connection while the answer is being built.
- **LLM** — Large Language Model. The AI that reads, reasons, and writes natural-language text. We use **Amazon Nova Pro** hosted on **Amazon Bedrock**.
- **Embedding** — a numeric "fingerprint" of a piece of text. Two texts about the same topic get similar fingerprints, which is how semantic search works. We use **Amazon Titan** embeddings.
- **Vector database** — a database optimized for finding nearest-neighbor embeddings. We use **Pinecone**.
- **BM25** — a classic keyword-based ranking formula from search engines. We run it alongside Pinecone as a fallback.
- **Hybrid search** — the merged results of Pinecone (meaning-based) + BM25 (keyword-based). Gives better recall than either alone.
- **SearXNG** — a self-hosted, open-source meta-search engine. Lets us query public search engines without a paid API key.
- **LangGraph** — the open-source framework we use to wire the agent roles together into a graph with conditional edges and retry loops.
