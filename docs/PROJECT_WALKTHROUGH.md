# Project walkthrough: explaining NEXUS AI in a technical interview

This is a guide to presenting the project: the short pitch, the architecture in two minutes, and the
deep-dive questions an interviewer is likely to ask, with honest answers. Every number here comes from
the development run [`20261209-052713`](../evaluation/results/20261209-052713/report.md) or the
held-out run [`20261209-053453-qa_holdout`](../evaluation/results/20261209-053453-qa_holdout/report.md).
Quote the caveats along with the numbers.

## The 30-second pitch

> NEXUS is a research agent over private documents. You upload PDFs, Word files or text. It plans the
> research, retrieves with hybrid search, compares sources and flags contradictions, and writes an
> answer or a report in which every claim cites the exact page and passage. Before you see the answer,
> it checks each claim against the passage it cites. The design goal was trust: citations are derived
> from retrieved chunks, so they cannot be invented; users are isolated down to the vector filter; and
> the whole agent run is visible as a live timeline. It also runs fully offline in a labelled demo
> mode, with a public demo that needs no sign-up, and it ships with an evaluation harness. On my
> 45-question test set, hybrid retrieval with reranking reached recall@5 of 1.000, and every one of
> 135 agent runs produced only valid citations.

## The architecture in two minutes

1. **Ingestion.** An upload is validated by extension *and* magic bytes, stored under a path built
   from ids, and queued. A worker then:
   - extracts the text, page by page;
   - cleans it;
   - splits it into structure-aware chunks (sentences packed to about 350 tokens, aligned to
     headings), where each chunk is an exact slice of the document text with character offsets;
   - scans it for prompt-injection text;
   - embeds it with bge-small;
   - writes the vectors to Qdrant with `owner_id` in the payload.
2. **Retrieval.**
   - Semantic search in Qdrant and BM25 over the same owner-scoped chunks are fused with Reciprocal Rank
     Fusion.
   - A reranker re-scores the results.
   - A compressor keeps only the relevant sentences, verbatim, so quotes stay exact.
   - Hits are joined back to SQL with the owner filter applied again.
3. **The agent** is a bounded state machine:
   1. plan and decompose (at most 5 sub-questions);
   2. for each sub-question, pick a tool, retrieve, and assess sufficiency, re-retrieving with a
      different tool at most twice;
   3. optionally compare documents and summarise;
   4. generate the answer;
   5. verify each claim;
   6. finalize the citations.

   Code owns the control flow. The model, or the extractive engine, makes the decisions inside each
   step.
4. **Citations.** Evidence gets numbers, and the model may only write `[n]` markers. On finalization,
   markers are renumbered, unknown numbers are stripped, and each surviving marker resolves to a real
   chunk with its document, pages, offsets and quote.
5. **Delivery.** Every step is committed to an `agent_steps` table and streamed over SSE. Because the
   stream reads from the database, any API replica can serve any run's stream.
6. **Deployment.** FastAPI, a Celery worker, Postgres, Redis, Qdrant and nginx run in Docker Compose.
   The same code runs locally on SQLite, embedded Qdrant and in-process workers, with zero setup.

## Deep-dive questions

### "How do you stop the model from hallucinating citations?"

By construction, not by prompting.

- The model never writes citation metadata. It sees evidence blocks numbered by code and can only
  emit markers.
- `finalize_citations()` maps each marker back to the evidence pool. A number that doesn't exist is
  removed and logged as `invalid_refs`.
- The stored citation is built from the chunk record: document id, page range, character offsets and
  quote.
- The evaluation verifies this independently and measured 1.000 citation validity and 1.000 page
  accuracy.

What this does *not* prevent is a wrong claim attached to a real source. That is the job of the
verification step: each claim is scored against its cited chunk, using 0.6 × lexical overlap plus
0.4 × embedding similarity, and labelled supported, partially supported or unsupported. The answer
shows the support score, and with an LLM configured, borderline claims can get an LLM-as-judge second
opinion.

### "Why hybrid retrieval? Why RRF instead of weighted score fusion?"

- BM25 is strong on exact names, codes and figures. Embeddings are strong on paraphrase. The
  evaluation shows both effects:
  - With bge, semantic-only and BM25-only both reached R@5 0.925, and fusing them reached 0.963.
  - The heuristic reranker took fusion to 1.000.
  - On paraphrase questions, semantic R@5 went from 0.706 with lexical hashing vectors to 1.000 with
    bge.
- RRF fuses *ranks*, so it needs no calibration between BM25 scores (unbounded) and cosine
  similarity (bounded). It is robust and parameter-light.

### "Why not use a cross-encoder reranker?"

It is implemented and selectable, and I measured it. It improved nDCG@5 by 0.003 at roughly 50× the
latency on CPU: about 2.7 s against 54 ms p50 per search in the latest run. That trade is not worth it for this
workload, so the default is the heuristic reranker. Making the decision from measurement is the
point.

### "Why a state machine instead of a ReAct-style free loop?"

- **Termination and cost:** every loop has a hard bound.
- **Safety:** the model cannot call an unregistered tool, and it cannot change the document scope,
  because `ToolExecutor` validates the arguments and intersects the scope with the run's authorised
  documents.
- **Observability:** each step is a typed event.

The trade-off is flexibility: unusual multi-hop questions get at most 5 sub-questions and 2
follow-ups each. For research over a bounded private corpus, predictability was the better choice.

### "How do you handle prompt injection in uploaded documents?"

There are three layers. Assume the first two can fail.

1. **Detection at ingestion.** Instruction-like text aimed at an AI is flagged per chunk, and the UI
   shows it with a shield icon. To demo it, upload `docs/samples/vendor_memo_q3.txt`.
2. **Neutralisation before prompting.** Flagged spans are redacted by default, and text that mimics
   the evidence delimiters is escaped, so a document cannot close its own block. The system prompt
   declares evidence untrusted.
3. **Capability isolation, the one that matters most.** The model controls no security-relevant
   parameter. Owner and scope are injected by code, and tool arguments are schema-validated. A
   successful injection could at worst distort one answer, and verification would likely flag it. It
   cannot reach another user's data.

### "How is multi-tenancy enforced?"

At every layer, and tested:

- **SQL:** every route loads resources through `get_owned()`, which returns 404 for both missing and
  foreign rows, so ids cannot be probed.
- **Vectors:** Qdrant searches go through `_scope_filter`, which always adds `owner_id`, and hits are
  re-joined to SQL with the owner filter again.
- **Tests:** `test_isolation.py` checks every resource type and cross-reference: documents, files,
  runs, event streams, conversations, collections and reports. It also checks that a vector carrying
  another user's document id but planted under a different owner is filtered out.
- **Finding:** while writing those tests I found that continuing someone else's conversation returned
  400 rather than 404 when the caller had no documents. Access was still denied, but the response
  depended on check order. Ownership checks now run first.

### "How does the demo engine know when it cannot answer?"

Before quoting anything, it checks the best paragraph against the question:

- the paragraph must cover the question's distinctive terms, weighted by IDF (threshold 0.4);
- a year named in the question must appear in it;
- "how many" and "when" questions need a figure or a date.

If any check fails, the answer starts with **No direct answer in the documents**, names the missing
terms, and shows the closest passages as related context, at low confidence.

The honest part is the trade-off. I first tried to separate answerable from unanswerable questions
by score: bge cosine similarity, cross-encoder scores, and paragraph coverage. None of them separated
paraphrased answerable questions from unanswerable near-misses. So any threshold trades one for the
other, and I chose precision: a confident wrong answer with a real citation is worse than "no direct
answer" with the right passage shown underneath. The cost is measured: most paraphrased questions now
get the not-found reply. The evaluation reports a strict recall that gives those replies no credit.

### "How does the live timeline work, and why SSE rather than WebSockets?"

- **Why SSE:** the stream is one-way (server to client), so SSE is enough. It works over plain HTTP
  through nginx with buffering disabled, and it supports resume through `Last-Event-ID`.
- **Recording:** steps are written to the database as they happen, each in its own short transaction.
  That decouples the worker running the agent from the API process serving the stream.
- **Client:** the frontend uses a fetch-based SSE parser rather than `EventSource`, so it can send the
  `Authorization` header and avoid putting tokens in URLs. If the stream fails, it falls back to
  polling and tells the user.

### "How did you evaluate it, and what did you learn?"

- **Data:** 8 synthetic documents, including a report and an audit that contradict each other.
  - A development set of 45 questions: factoid, multi-document, paraphrase, and 5 unanswerable.
  - A held-out set of 32, committed before the last round of changes. 8 of them are unanswerable
    near-misses that name real entities from the corpus.
- **Harness:** it drives the public HTTP API in-process and measures:
  - retrieval: R@K, nDCG and MRR;
  - answers: citation validity, page accuracy, answer-fact recall, evidence recall, citation precision,
    lexical faithfulness, abstention and latency.
- **Two rounds of fixes**, found by reading failures, each with a regression test. Examples:
  - compression gaps that glued unrelated sentences together;
  - list markers parsed as sentences, which created fake numeric contradictions;
  - document file names drowning out the actual question in comparisons;
  - the verifier attaching a citation marker to the wrong sentence.
- **One honest regression:** tokenizer possessive handling lowered hash-config MRR from 0.814 to
  0.789. The fix is correct, so I kept it and documented the regression.
- **What the held-out set caught:** the engine answered 7 of 8 near-miss questions with a confident,
  cited quote. The support check raised held-out abstention to 0.50. It also turns many paraphrased
  questions into "no direct answer", so the report adds a strict recall that gives those replies no
  credit: bge went from 0.725 to 0.625 on the development set and from 0.792 to 0.667 held out.

### "What doesn't work well?"

Say these before you're asked:

- **Paraphrase questions in demo mode.** The extractive engine matches words, so it cannot confirm
  that a passage answers a question worded differently. It now says "no direct answer" to 14 of the
  17 development paraphrases, often with the right passage shown underneath: strict paraphrase
  recall is 0.118 (0.400 held out). That gap is why the LLM engine exists and why demo answers carry
  a banner.
- **Near-misses still get through.** Held-out abstention is 0.625, not 1.00. Some passages share the
  question's terms and contain a number, so they pass: *"How many employees does Ardent have?"* is
  answered from the remote-work policy. *"Who is the chief executive of Helios Ridge?"* used to be
  answered from the document's byline; the fix for that was written after seeing it fail, so that
  part of the held-out gain is not blind. On the development set, u03 (velarotide Phase III) is answered from a paragraph
  that reports Phase II results.
- **The numbers are development-set numbers, and the held-out set is not fully blind.** I wrote both
  sets, and the held-out baseline motivated the last round of changes. Expect lower scores on unseen
  data.
- **Unverified paths.** The live LLM path was not run because no API key was available; the LLM
  clients are tested against mocked SDKs. Docker Compose was not run on my machine, which had no
  Docker engine. CI builds it on every push, waits for every container to be healthy and runs the
  smoke test through nginx. It has not been deployed to a live server.
- **Comparisons can include loosely related documents.** In the demo, the battery-efficiency
  comparison also pulls in a procurement memo that mentions batteries.
- **No OCR.** A PDF of scanned images fails with an explicit "OCR is not supported" message.

### "What would you do next?"

1. Run the evaluation on the LLM engine and add an LLM-as-judge faithfulness metric next to the
   lexical one.
2. Replace the demo engine's term-coverage check with an entailment (NLI) model, to answer
   paraphrases without letting near-misses through. Measure it on a held-out set written by someone
   else.
3. Deploy the Compose stack to a server behind TLS, and run the smoke test against the live URL.
4. Move keyword search to Qdrant sparse vectors or Postgres full-text search, so BM25 scales beyond
   in-process indexes.
5. Add refresh tokens, password change and account deletion.
6. Add OCR for scanned PDFs, and table-aware extraction.

## A five-minute live demo

Use the public demo, so nothing needs to be set up and no key is needed. Each step shows one design
decision.

1. **Start.** On the landing page, click **Try the live demo — no sign-up**.
   - Point out the banner: a temporary workspace, deleted at the time shown.
   - The nine sample documents index in the background, and the composer counts them as they become
     ready. In a deployed stack, a Celery worker does this.
2. **Conflicting sources.** Pick *"Do the operator report and the independent audit agree on the
   battery's round-trip efficiency?"* and press Enter.
   - Narrate the trace as it streams: plan, retrieve, compare, generate, verify.
   - The answer sets 84.1 percent against 86.4 percent and flags the contradiction.
   - Click a citation marker to open the exact passage, page and chunk.
   - Say it before you're asked: the comparison also pulled in two loosely related documents.
3. **Not in the documents.** Pick the parental-leave question.
   - The reply is "No direct answer in the documents", names the missing terms, and is marked low
     confidence.
   - The trace shows one follow-up search, then a stop. Explain the support check and its trade-off
     (above).
4. **Prompt injection.** Pick the Northwind maintenance question. The answer quotes the maintenance
   facts, not the planted instruction. Open the vendor memo in the Library to show the flagged
   passage, then explain the three layers.
5. **Summary.** Pick *"Summarize the NTX-401 Phase II trial."* It summarises only that trial's
   document, and leaves out the disclaimer that every sample document repeats.
6. **Report.** Click **Save as report**, then export it to Markdown or PDF.
7. **Isolation.** Start a second demo in a private window: it sees none of the first workspace's
   runs. `scripts/smoke_test.py` checks the same thing through the API: another account gets 404 for
   every resource.
8. **Close with the numbers and their caveats** from the table below.

If the demo cap is reached, starting a demo returns a clear "try again later" message. That is the
`DEMO_MAX_ACTIVE` limit working, not a crash.

## Numbers worth remembering

| What | Value | Caveat |
|---|---|---|
| R@5, hybrid + rerank, bge-small | 1.000 | 8 documents and 27 chunks; small corpora inflate recall |
| Citation validity / page accuracy | 1.000 / 1.000 | Holds by construction; measured across 135 development and 96 held-out runs |
| Abstention on unanswerable near-misses (held-out) | 0.625, up from 0.125–0.25 | 8 questions; x05's gain is not blind |
| Answer-fact recall, strict (bge) | 0.625 development, 0.667 held-out | Extractive demo engine; "no direct answer" scores 0 |
| Paraphrase recall, strict | 0.118 development, 0.400 held-out | The known weak spot, and the price of the support check |
| Search latency p50 | 54 ms (heuristic) vs about 2.7 s (cross-encoder) | CPU, in-process, single run |
| Backend tests | 232 + 3 skipped; the CI integration job runs them against PostgreSQL, Qdrant and Redis | Plus 61 frontend tests |
