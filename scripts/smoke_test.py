#!/usr/bin/env python3
"""End-to-end smoke test for a running NEXUS deployment. Standard library only.

It drives the public HTTP API the way a user would, and checks the results:

1. Readiness: database, vector store and (with Celery) Redis all report healthy.
2. Two fresh accounts, A and B.
3. A uploads a two-page PDF, built here byte by byte, and waits for the background
   worker to index it. This proves the job queue and the worker work.
4. Hybrid search finds the passage.
5. A research run is followed live over Server-Sent Events. Its answer must contain
   the fact from page 2. Every citation must point at the uploaded document and an
   existing chunk, quote that chunk verbatim, and cover the page the fact is on.
6. A report is saved and exported as Markdown and PDF.
7. Isolation: B gets 404 for every one of A's resources, cannot search, cite or
   delete them, and cannot continue A's conversation, both before and after B has
   documents of its own.
8. Optional: the public demo (--demo). A workspace starts without sign-up, the worker
   indexes its sample documents, a question they cannot answer gets a clear not-found
   (extractive engine), and other accounts cannot see the demo's documents.
9. Optional: security headers and the SPA fallback through the web server (--web),
   and the rate limiter (--rate-limit).

Afterwards it deletes what it created, unless --keep is given. The accounts remain,
because the API has no account deletion. Exits 1 if any check fails.

    python scripts/smoke_test.py --base-url http://localhost:8000
    python scripts/smoke_test.py --base-url http://localhost:8080 --demo --web --rate-limit
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

FACT_PAGE = 2
FACT = "The Larkspur facility installed 312 MWh of battery storage in 2025."
QUESTION = "How much battery storage did the Larkspur facility install in 2025?"

PAGE_ONE = [
    "Larkspur Test Facility - Operations Report",
    "",
    "Section 1: Overview",
    "The Larkspur test facility opened in March 2024 and serves the northern grid region.",
    "Staff numbers grew to 46 engineers during the first full year of operation.",
    "The site covers 18 hectares next to the Larkspur river substation.",
    "Grid operators use the facility to qualify new inverters before deployment.",
    "Every inverter type completes a 30 day soak test under controlled load.",
    "Weather data is logged every five minutes by two independent stations.",
    "The control room is staffed around the clock by two operators per shift.",
    "Maintenance windows are scheduled on the first Tuesday of each month.",
    "Safety drills take place every quarter with the regional fire service.",
    "Visitor access requires an induction and an escort at all times.",
    "The facility publishes a public summary of its test results each year.",
]
PAGE_TWO = [
    "Section 2: Storage",
    FACT,
    "Its battery cells use lithium iron phosphate chemistry for thermal stability.",
    "Round trip efficiency averaged 88 percent across the first six months.",
]
B_NOTES = b"Notes on Larkspur: our own team visited the facility and discussed battery storage plans.\n"


# --------------------------------------------------------------------------- PDF


def build_pdf(pages: list[list[str]]) -> bytes:
    """A minimal valid PDF with one Helvetica text block per page."""
    page_ids = [4 + 2 * i for i in range(len(pages))]
    bodies: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for page_id, lines in zip(page_ids, pages, strict=True):
        ops = ["BT", "/F1 11 Tf", "15 TL", "72 740 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({escaped}) Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        bodies.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                      f"/Contents {page_id + 1} 0 R >>".encode())
        bodies.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(bodies, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(bodies) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# --------------------------------------------------------------------------- HTTP


class Response:
    def __init__(self, status: int, headers: Any, body: bytes) -> None:
        self.status, self.headers, self.body = status, headers, body

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class Client:
    def __init__(self, base_url: str, token: str | None = None) -> None:
        self.base_url, self.token = base_url.rstrip("/"), token

    def request(self, method: str, path: str, *, body: Any = None, raw: bytes | None = None,
                content_type: str | None = None, timeout: float = 60) -> Response:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = raw
        if body is not None:
            data, content_type = json.dumps(body).encode(), "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        try:
            with urlopen(Request(url, data=data, method=method, headers=headers), timeout=timeout) as resp:
                return Response(resp.status, resp.headers, resp.read())
        except HTTPError as err:
            return Response(err.code, err.headers, err.read())

    def get(self, path: str, **kw: Any) -> Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, body: Any = None, **kw: Any) -> Response:
        return self.request("POST", path, body=body, **kw)

    def delete(self, path: str) -> Response:
        return self.request("DELETE", path)

    def upload(self, filename: str, content: bytes, mime: str) -> Response:
        boundary = f"nexus-smoke-{uuid.uuid4().hex}"
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
                   f"Content-Type: {mime}\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
        return self.request("POST", "/api/v1/documents", raw=payload,
                            content_type=f"multipart/form-data; boundary={boundary}")

    def stream_events(self, path: str, timeout: float) -> tuple[str, list[tuple[str, Any, float]]]:
        """Read a Server-Sent Events stream until its ``done`` event. Returns (content type, events)."""
        headers = {"Accept": "text/event-stream", "Authorization": f"Bearer {self.token}"}
        events: list[tuple[str, Any, float]] = []
        started = time.monotonic()
        with urlopen(Request(f"{self.base_url}{path}", headers=headers), timeout=timeout) as resp:
            content_type = resp.headers.get("Content-Type", "")
            name, data = "", []
            for raw_line in resp:
                line = raw_line.decode("utf-8").rstrip("\r\n")
                if line == "":
                    if data:
                        events.append((name or "message", json.loads("\n".join(data)), time.monotonic() - started))
                    if name in {"done", "error", "timeout"}:
                        break
                    name, data = "", []
                elif not line.startswith(":"):
                    field, _, value = line.partition(":")
                    value = value[1:] if value.startswith(" ") else value
                    if field == "event":
                        name = value
                    elif field == "data":
                        data.append(value)
        return content_type, events


# --------------------------------------------------------------------------- checks


class Checks:
    def __init__(self) -> None:
        self.failed: list[str] = []
        self.passed = 0

    def __call__(self, name: str, ok: bool, detail: str = "") -> bool:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{f'  ({detail})' if detail else ''}", flush=True)
        if ok:
            self.passed += 1
        else:
            self.failed.append(name)
            annotate(f"{name} ({detail})" if detail else name)
        return ok


def annotate(message: str) -> None:
    """On GitHub Actions, also report a failure as an annotation: job logs need a sign-in to read,
    annotations are shown to everyone on the run's page."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=Smoke test::{escaped}", flush=True)


class Abort(Exception):
    """A prerequisite failed; later checks would only repeat the failure."""


def section(title: str) -> None:
    print(f"\n== {title}", flush=True)


def wait_until_ready(api: Client, timeout: float) -> Response:
    deadline = time.monotonic() + timeout
    last: Response | str = "no response"
    while time.monotonic() < deadline:
        try:
            last = api.get("/api/v1/health/ready", timeout=10)
            if last.status == 200:
                return last
        except (URLError, ConnectionError, TimeoutError) as exc:
            last = str(exc)
        time.sleep(2)
    raise Abort(f"not ready after {timeout:.0f}s: {last.body[:300]!r}" if isinstance(last, Response) else str(last))


def register(api: Client, label: str) -> Client:
    email = f"smoke-{uuid.uuid4().hex[:10]}-{label}@example.com"
    response = api.post("/api/v1/auth/register", {"email": email, "password": f"{secrets.token_urlsafe(12)}a7",
                                                  "full_name": f"Smoke test {label.upper()}"})
    if response.status != 201:
        raise Abort(f"register {label}: HTTP {response.status} {response.body[:300]!r}")
    return Client(api.base_url, response.json()["access_token"])


def wait_for_document(user: Client, doc_id: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    doc: dict = {}
    while time.monotonic() < deadline:
        doc = user.get(f"/api/v1/documents/{doc_id}").json()
        if doc.get("status") in {"indexed", "failed"}:
            return doc
        time.sleep(1)
    raise Abort(f"document {doc_id} still {doc.get('status')!r} after {timeout:.0f}s - is a worker running?")


def check_demo(api: Client, outsider: Client, check: Checks, timeout: float, *, extractive: bool) -> None:
    section("Public demo")
    info = api.get("/api/v1/auth/demo").json()
    expected = len(info.get("documents", []))
    if not check("the demo is offered", info.get("enabled") is True and expected > 0, f"{expected} sample documents"):
        return
    started = api.post("/api/v1/auth/demo")
    user = started.json().get("user", {}) if started.status == 201 else {}
    if not check("a demo workspace starts without sign-up",
                 bool(user.get("is_demo")) and bool(user.get("demo_expires_at")), f"HTTP {started.status}"):
        return
    visitor = Client(api.base_url, started.json()["access_token"])
    deadline, docs = time.monotonic() + timeout, []
    while time.monotonic() < deadline:
        docs = visitor.get("/api/v1/documents?limit=100").json()["items"]
        if len(docs) == expected and all(d["status"] in {"indexed", "failed"} for d in docs):
            break
        time.sleep(1)
    indexed = sum(d["status"] == "indexed" for d in docs)
    check("the worker indexed every sample document", indexed == expected, f"{indexed}/{expected}")
    own = {d["id"] for d in docs}
    suggestion = next((q for q in info["suggested_questions"] if q["label"] == "Not in the documents"), None)
    if suggestion is not None:
        run = visitor.post("/api/v1/research/runs", {"question": suggestion["question"], "mode": suggestion["mode"]})
        result = run.json() if run.status == 202 else {}
        while result.get("status") in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(1)
            result = visitor.get(f"/api/v1/research/runs/{result['id']}").json()
        answer = result.get("answer_markdown") or ""
        check("a demo question completes", result.get("status") == "completed", str(result.get("status")))
        if extractive:
            check("a question the samples cannot answer gets a clear not-found",
                  "No direct answer in the documents" in answer and result.get("confidence") == "low",
                  f"confidence={result.get('confidence')}")
        cited = result.get("citations", [])
        check("demo citations point at the workspace's own documents",
              all(c["document_id"] in own for c in cited), f"{len(cited)} citations")
    check("other accounts cannot see the demo's documents",
          bool(docs) and all(outsider.get(f"/api/v1/documents/{d['id']}").status == 404 for d in docs[:3]))


def run_smoke(args: argparse.Namespace) -> Checks:
    check = Checks()
    api = Client(args.base_url)
    created: dict[str, Any] = {}

    section("Readiness")
    ready = wait_until_ready(api, args.timeout).json()
    check("GET /health/ready is ready", ready.get("status") == "ready",
          ", ".join(f"{k}={v}" for k, v in ready.get("checks", {}).items()))
    print(f"        llm_provider={ready.get('llm_provider')}  embedding_model={ready.get('embedding_model')}")

    section("Accounts")
    alice, bob = register(api, "a"), register(api, "b")
    check("two fresh accounts registered", True)
    check("GET /auth/me without a token is 401", api.get("/api/v1/auth/me").status == 401)

    section("Ingestion through the background worker")
    upload = alice.upload("larkspur_report.pdf", build_pdf([PAGE_ONE, PAGE_TWO]), "application/pdf")
    if not check("upload accepted with 202", upload.status == 202, f"HTTP {upload.status}"):
        raise Abort(upload.body[:300].decode(errors="replace"))
    doc_id = upload.json()["id"]
    created["alice_doc"] = doc_id
    started = time.monotonic()
    doc = wait_for_document(alice, doc_id, args.timeout)
    error = f", error: {doc['error_message']}" if doc.get("error_message") else ""
    check("document indexed", doc["status"] == "indexed",
          f"{doc['status']} in {time.monotonic() - started:.1f}s, {doc.get('page_count')} pages, "
          f"{doc.get('chunk_count')} chunks{error}")
    if doc["status"] != "indexed":
        raise Abort("indexing failed")
    check("both PDF pages extracted", doc.get("page_count") == 2, f"page_count={doc.get('page_count')}")
    chunks = {c["id"]: c for c in alice.get(f"/api/v1/documents/{doc_id}/chunks?limit=200").json()["items"]}
    check("chunks are inspectable", len(chunks) == doc.get("chunk_count"), f"{len(chunks)} chunks")

    section("Search")
    for mode in ("semantic", "keyword", "hybrid"):
        hits = alice.post("/api/v1/search", {"query": "Larkspur battery storage installed", "mode": mode}).json()
        top = hits["results"][0] if hits["results"] else {}
        check(f"{mode} search finds the fact on page {FACT_PAGE}", "312 MWh" in top.get("text", "")
              and top.get("page_start", 0) <= FACT_PAGE <= top.get("page_end", 0),
              f"{len(hits['results'])} results, top on pages {top.get('page_start')}-{top.get('page_end')}")

    section("Research run, followed live over SSE")
    run = alice.post("/api/v1/research/runs", {"question": QUESTION, "mode": "answer"})
    if not check("run accepted with 202", run.status == 202, f"HTTP {run.status}"):
        raise Abort(run.body[:300].decode(errors="replace"))
    run_id, conversation_id = run.json()["id"], run.json()["conversation_id"]
    created["conversation"] = conversation_id
    content_type, events = alice.stream_events(f"/api/v1/research/runs/{run_id}/events", timeout=args.timeout)
    steps = [e for e in events if e[0] == "step"]
    done = next((e for e in events if e[0] == "done"), None)
    check("event stream is text/event-stream", content_type.startswith("text/event-stream"), content_type)
    check("stream delivered agent steps in order", len(steps) >= 4
          and [s[1]["seq"] for s in steps] == sorted({s[1]["seq"] for s in steps}),
          f"{len(steps)} steps; phases: {', '.join(dict.fromkeys(s[1]['phase'] for s in steps))}")
    check("stream ended with done/completed", bool(done) and done[1].get("status") == "completed",
          f"first step after {steps[0][2]:.2f}s, done after {done[2]:.2f}s" if steps and done else str(events[-1:]))

    result = alice.get(f"/api/v1/research/runs/{run_id}").json()
    answer = result.get("answer_markdown") or ""
    print(f"        engine: provider={result.get('provider')} model={result.get('model')} "
          f"llm_calls={result.get('llm_calls')} confidence={result.get('confidence')}")
    check("run completed", result.get("status") == "completed", str(result.get("error_message") or ""))
    check("answer states the fact (312 MWh)", "312" in answer, answer[-200:].replace("\n", " "))
    if result.get("provider") == "demo":
        check("demo answers are labelled as demo", "Demo mode" in answer[:200])
    citations = result.get("citations") or []
    check("answer has citations", bool(citations), f"{len(citations)} citations")
    for c in citations:
        chunk = chunks.get(c["chunk_id"])
        quote = (c.get("quote") or "").strip("… ").replace("…", "").strip()
        check(f"citation [{c['ref']}] resolves to a real chunk of the uploaded document",
              c["document_id"] == doc_id and chunk is not None and f"[{c['ref']}]" in answer)
        check(f"citation [{c['ref']}] quotes its chunk verbatim",
              bool(chunk) and all(part.strip() in chunk["text"] for part in quote.split("\n") if part.strip()))
    fact_citations = [c for c in citations if "312 MWh" in (c.get("quote") or "")]
    check(f"the citation for the fact covers page {FACT_PAGE}", bool(fact_citations) and all(
        c["page_start"] <= FACT_PAGE <= c["page_end"] for c in fact_citations),
        ", ".join(f"[{c['ref']}] pages {c['page_start']}-{c['page_end']}" for c in fact_citations))

    section("Reports")
    report = alice.post("/api/v1/reports", {"run_id": run_id})
    check("report saved with 201", report.status == 201, f"HTTP {report.status}")
    report_id = report.json()["id"]
    created["report"] = report_id
    md = alice.get(f"/api/v1/reports/{report_id}/export?format=md")
    check("Markdown export", md.status == 200 and "312" in md.body.decode("utf-8", "replace")
          and md.headers.get("Content-Type", "").startswith("text/markdown"), md.headers.get("Content-Type", ""))
    pdf = alice.get(f"/api/v1/reports/{report_id}/export?format=pdf")
    check("PDF export", pdf.status == 200 and pdf.body.startswith(b"%PDF-"), f"{len(pdf.body)} bytes")

    section("Isolation: B against A's resources")
    foreign = [f"/api/v1/documents/{doc_id}", f"/api/v1/documents/{doc_id}/chunks", f"/api/v1/documents/{doc_id}/file",
               f"/api/v1/research/runs/{run_id}", f"/api/v1/research/runs/{run_id}/events",
               f"/api/v1/conversations/{conversation_id}", f"/api/v1/reports/{report_id}",
               f"/api/v1/reports/{report_id}/export?format=md", f"/api/v1/reports/{report_id}/export?format=pdf"]
    statuses = {path: bob.get(path).status for path in foreign}
    check("every read of A's resources is 404", all(s == 404 for s in statuses.values()),
          ", ".join(f"{p.split('/api/v1')[1]}={s}" for p, s in statuses.items() if s != 404))
    check("B's lists are empty", bob.get("/api/v1/documents").json()["total"] == 0
          and bob.get("/api/v1/research/runs").json() == [] and bob.get("/api/v1/reports").json() == [])
    check("B cannot scope a search to A's document",
          bob.post("/api/v1/search", {"query": "Larkspur", "document_ids": [doc_id]}).status in {400, 404})
    follow_up = {"question": "And what chemistry do the cells use?", "conversation_id": conversation_id}
    status = bob.post("/api/v1/research/runs", follow_up).status
    check("B cannot continue A's conversation (B has no documents)", status == 404, f"HTTP {status}")

    own = bob.upload("bob_notes.txt", B_NOTES, "text/plain")
    created["bob_doc"] = own.json().get("id") if own.status == 202 else None
    if created["bob_doc"]:
        wait_for_document(bob, created["bob_doc"], args.timeout)
    status = bob.post("/api/v1/research/runs", follow_up).status
    check("B cannot continue A's conversation (B has documents)", status == 404, f"HTTP {status}")
    hits = bob.post("/api/v1/search", {"query": "Larkspur battery storage installed 312 MWh", "mode": "hybrid"}).json()
    leaked = [h for h in hits["results"] if h["document_id"] != created["bob_doc"]]
    check("B's search returns only B's own document", not leaked,
          f"{len(hits['results'])} results, {len(leaked)} foreign")
    check("B cannot delete A's document or report", bob.delete(f"/api/v1/documents/{doc_id}").status == 404
          and bob.delete(f"/api/v1/reports/{report_id}").status == 404)
    check("A's document is untouched", alice.get(f"/api/v1/documents/{doc_id}").status == 200)

    if args.demo:
        check_demo(api, alice, check, args.timeout, extractive=ready.get("llm_provider") == "demo")

    if args.web:
        section("Web server")
        page = api.get("/", timeout=15)
        csp = page.headers.get("Content-Security-Policy", "")
        check("SPA served as HTML", page.status == 200 and b"<div id=\"root\"" in page.body,
              page.headers.get("Content-Type", ""))
        expected = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}
        missing = [k for k, v in expected.items() if page.headers.get(k, "") != v]
        check("security headers on the app", "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
              and not missing, f"missing: {missing}" if missing else "CSP, nosniff, DENY, no-referrer")
        deep = api.get("/library", timeout=15)
        check("client-side routes fall back to index.html", deep.status == 200 and b"<div id=\"root\"" in deep.body)
        api_type = api.get("/api/v1/health").headers.get("Content-Type", "")
        check("API proxied as JSON", api_type.startswith("application/json"), api_type)

    if not args.keep:
        section("Cleanup")
        results = [alice.delete(f"/api/v1/reports/{report_id}").status,
                   alice.delete(f"/api/v1/conversations/{conversation_id}").status,
                   alice.delete(f"/api/v1/documents/{doc_id}").status]
        if created.get("bob_doc"):
            results.append(bob.delete(f"/api/v1/documents/{created['bob_doc']}").status)
        check("created data deleted", all(s in {200, 204} for s in results), str(results))

    if args.rate_limit:  # last: it uses up this client's auth budget for the current minute
        section("Rate limiting")
        statuses_seen = []
        for _ in range(40):
            response = api.post("/api/v1/auth/login", {"email": "nobody@example.com", "password": "wrong-password-1"})
            statuses_seen.append(response.status)
            if response.status == 429:
                break
        check("repeated logins are throttled with 429 and Retry-After", statuses_seen[-1] == 429
              and response.headers.get("Retry-After", "").isdigit(), f"429 after {len(statuses_seen)} attempts")
    return check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://localhost:8000", help="API or web server origin")
    parser.add_argument("--timeout", type=float, default=600, help="seconds to wait for readiness, indexing and runs")
    parser.add_argument("--web", action="store_true", help="also check the web server: SPA, headers, proxy")
    parser.add_argument("--demo", action="store_true", help="also start a public demo workspace and query it")
    parser.add_argument("--rate-limit", action="store_true", help="also check that logins get throttled (run last)")
    parser.add_argument("--keep", action="store_true", help="keep the documents, run and report it created")
    args = parser.parse_args()
    print(f"NEXUS smoke test against {args.base_url}")
    try:
        check = run_smoke(args)
    except Abort as exc:
        print(f"\nABORTED: {exc}")
        annotate(f"aborted: {exc}")
        return 1
    print(f"\n{check.passed} passed, {len(check.failed)} failed")
    for name in check.failed:
        print(f"  failed: {name}")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
