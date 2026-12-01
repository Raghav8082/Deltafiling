from datetime import date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

import main
import pipeline
from Parser import run as parser_run
from edgar_client import filing as filing_mod
from edgar_client import ingest_worker, storage
from models.filings import Filings, Paragraphs, Section


def run_coro(coro):
    """Drive an async coroutine to completion without spawning an OS event loop."""
    try:
        while True:
            coro.send(None)
    except StopIteration as stop:
        return stop.value


class ScalarListResult:
    def __init__(self, items):
        self._items = list(items)

    def all(self):
        return list(self._items)

    def first(self):
        return self._items[0] if self._items else None


class ExecuteResult:
    def __init__(self, rows=None, scalar_value=None, rowcount=0):
        self._rows = list(rows or [])
        self._scalar = scalar_value
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._scalar

    def scalars(self):
        return ScalarListResult(self._rows)

    def all(self):
        return list(self._rows)


class FakeAsyncSession:
    def __init__(self, execute_results=None, scalar_results=None, scalars_results=None, gets=None):
        self._exec = iter(execute_results or [])
        self._scalar = iter(scalar_results or [])
        self._scalars = iter(scalars_results or [])
        self._gets = dict(gets or {})
        self.added = []
        self.executed = []
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, stmt):
        self.executed.append(stmt)
        return next(self._exec, ExecuteResult())

    async def scalar(self, stmt):
        self.executed.append(stmt)
        return next(self._scalar, 0)

    async def scalars(self, stmt):
        self.executed.append(stmt)
        return ScalarListResult(next(self._scalars, []))

    async def get(self, model, key):
        return self._gets.get((model, key))

    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        self.added.append(obj)

    async def flush(self):
        self.flushes += 1

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def test_fetch_filings_applies_limits_when_include_older_is_false(monkeypatch):
    company = SimpleNamespace(id=uuid4(), cik="0000320193", ticker="AAPL", last_polled=None)
    session = FakeAsyncSession(execute_results=[ExecuteResult(scalar_value=company)])

    recent = {
        "accessionNumber": [
            "0001-26-000001",
            "0001-25-000002",
            "0001-25-000001",
            "0001-24-000001",
            "0001-26-000010",
            "0001-26-000011",
            "0001-25-000012",
        ],
        "form": ["10-K", "10-K", "10-K", "8-K", "10-Q", "10-Q", "10-Q"],
        "filingDate": [
            "2026-01-30",
            "2025-01-30",
            "2024-01-30",
            "2024-01-15",
            "2026-05-01",
            "2026-02-01",
            "2025-11-01",
        ],
        "reportDate": [
            "2025-12-31",
            "2024-12-31",
            "2023-12-31",
            "2024-01-15",
            "2026-03-31",
            "2025-12-31",
            "2025-09-30",
        ],
        "primaryDocument": [f"doc{i}.htm" for i in range(7)],
    }

    monkeypatch.setattr(
        filing_mod,
        "get_json",
        lambda url: {"filings": {"recent": recent, "files": []}},
    )

    matched = run_coro(
        filing_mod.fetch_filings(session, "aapl", include_older=False, n_10k=2, n_10q=1)
    )

    assert matched == 3
    assert company.last_polled is not None
    assert session.commits == 1


def test_storage_save_text_anchors_to_api_data_regardless_of_cwd(tmp_path, monkeypatch):
    fake_api_root = tmp_path / "api_root"
    monkeypatch.setattr(storage, "API_ROOT", fake_api_root)
    monkeypatch.setattr(storage, "ROOT", fake_api_root / "data")

    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    rel_path = storage.save_text("filings/0000320193/acc/doc.htm", "hello")

    assert rel_path == "data/filings/0000320193/acc/doc.htm"
    assert (fake_api_root / rel_path).read_text(encoding="utf-8") == "hello"


def test_ingest_worker_fetches_and_handles_failure_without_crashing(monkeypatch, tmp_path):
    company_id = uuid4()
    company = SimpleNamespace(id=company_id, cik="0000320193")

    good_filing = SimpleNamespace(
        id=uuid4(),
        company_id=company_id,
        accession_number="0000320193-26-000001",
        form_type="10-K",
        primary_document="aapl.htm",
        raw_html_path=None,
        xbrl_path=None,
        status="detected",
        error=None,
        updated_at=None,
    )
    bad_filing = SimpleNamespace(
        id=uuid4(),
        company_id=company_id,
        accession_number="0000320193-26-000002",
        form_type="10-Q",
        primary_document="bad.htm",
        raw_html_path=None,
        xbrl_path=None,
        status="detected",
        error=None,
        updated_at=None,
    )

    session = FakeAsyncSession(
        execute_results=[
            ExecuteResult(rowcount=0),  # requeue stale
            ExecuteResult(scalar_value=good_filing),
            ExecuteResult(scalar_value=bad_filing),
            ExecuteResult(rowcount=1),  # mark_filing_failed update
            ExecuteResult(scalar_value=None),  # no more filings
        ],
        gets={(ingest_worker.Company, company_id): company},
    )

    monkeypatch.setattr(storage, "API_ROOT", tmp_path)
    monkeypatch.setattr(storage, "ROOT", tmp_path / "data")

    def fake_get_text(url):
        if "bad.htm" in url:
            raise RuntimeError("SEC 503")
        return "<html><body><p>Item 1. Business</p><p>Text.</p></body></html>"

    monkeypatch.setattr(ingest_worker, "get_text", fake_get_text)
    monkeypatch.setattr(ingest_worker, "get_json", lambda url: {"facts": {}})

    report = run_coro(ingest_worker.run(session_factory=lambda: session))

    assert report["fetched"] == 1
    assert report["failed"] == 1
    assert report["errors"] == [
        {"accession_number": "0000320193-26-000002", "error": "SEC 503"}
    ]
    assert good_filing.status == "fetched"
    assert good_filing.raw_html_path == "data/filings/0000320193/0000320193-26-000001/aapl.htm"
    assert good_filing.xbrl_path == "data/facts/0000320193.json"
    assert session.rollbacks == 1


def test_parser_run_persists_sections_and_paragraphs(tmp_path, monkeypatch):
    html_file = tmp_path / "filing.htm"
    html_file.write_text(
        """
        <html><body>
          <p>PART I</p>
          <p>Item 1. Business</p>
          <p>First paragraph.</p>
          <p>Second paragraph.</p>
        </body></html>
        """,
        encoding="utf-8",
    )

    filing = SimpleNamespace(
        id=uuid4(),
        accession_number="0000320193-26-000001",
        form_type="10-K",
        raw_html_path=str(html_file),
        status="fetched",
        error=None,
        updated_at=None,
    )

    session = FakeAsyncSession(
        execute_results=[
            ExecuteResult(rowcount=0),  # requeue stale
            ExecuteResult(scalar_value=filing),
            ExecuteResult(),  # delete paragraphs
            ExecuteResult(),  # delete sections
            ExecuteResult(scalar_value=None),  # no more fetched
        ]
    )

    report = run_coro(parser_run.run(session_factory=lambda: session))

    assert report["parsed"] == 1
    assert report["failed"] == 0
    assert report["sections"] == 1
    assert report["paragraphs"] == 2
    assert filing.status == "parsed"

    sections = [obj for obj in session.added if isinstance(obj, Section)]
    paragraphs = [obj for obj in session.added if isinstance(obj, Paragraphs)]
    assert [s.name for s in sections] == ["Part I Item 1. Business"]
    assert [p.text for p in paragraphs] == ["First paragraph.", "Second paragraph."]
    assert [p.position for p in paragraphs] == [0, 1]


def test_run_pipeline_chains_detect_fetch_parse_and_handles_ticker_error(monkeypatch):
    session = FakeAsyncSession(scalar_results=[10])  # companies table non-empty

    async def fake_fetch_filings(sess, ticker, **kwargs):
        if ticker == "BAD":
            raise ValueError("Ticker BAD not found in companies table")
        return 2

    async def fake_ingest_run(**kwargs):
        return {"fetched": 2, "failed": 0, "requeued": 0, "errors": []}

    async def fake_parser_run(**kwargs):
        return {
            "parsed": 2,
            "failed": 0,
            "requeued": 0,
            "sections": 6,
            "paragraphs": 24,
            "errors": [],
        }

    monkeypatch.setattr(pipeline, "fetch_filings", fake_fetch_filings)
    monkeypatch.setattr(pipeline.ingest_worker, "run", fake_ingest_run)
    monkeypatch.setattr(pipeline.parser_run, "run", fake_parser_run)

    report = run_coro(
        pipeline.run_pipeline(
            tickers=["aapl", "BAD", "AAPL"],
            session_factory=lambda: session,
        )
    )

    assert report["detect"]["tickers"] == ["AAPL", "BAD"]
    assert report["detect"]["filings_matched"] == 2
    assert report["detect"]["errors"] == [
        {"ticker": "BAD", "error": "Ticker BAD not found in companies table"}
    ]
    assert report["fetch"]["fetched"] == 2
    assert report["parse"]["parsed"] == 2


def test_fastapi_endpoints_status_filings_sections_and_trigger(monkeypatch):
    assert main.root() == {"message": "DeltaFiling API is now running"}

    status_session = FakeAsyncSession(
        execute_results=[ExecuteResult(rows=[("detected", 2), ("parsed", 5)])],
        scalar_results=[12, 140],
    )
    status = run_coro(main.pipeline_status(db=status_session))
    assert status == {
        "by_status": {"detected": 2, "parsed": 5},
        "total_filings": 7,
        "total_sections": 12,
        "total_paragraphs": 140,
    }

    filing_id = uuid4()
    filing = SimpleNamespace(
        id=filing_id,
        accession_number="0000320193-26-000001",
        form_type="10-K",
        filing_date=date(2026, 1, 30),
        report_date=date(2025, 12, 31),
        status="parsed",
        raw_html_path="data/filings/0000320193/0000320193-26-000001/aapl.htm",
        xbrl_path="data/facts/0000320193.json",
        error=None,
    )
    list_session = FakeAsyncSession(
        execute_results=[ExecuteResult(rows=[(filing, "AAPL", "Apple Inc.")])]
    )
    listed = run_coro(main.list_filings(ticker="aapl", db=list_session))
    assert len(listed) == 1
    assert listed[0]["ticker"] == "AAPL"
    assert listed[0]["status"] == "parsed"

    p1 = SimpleNamespace(position=1, text="Second", text_hash="h2")
    p0 = SimpleNamespace(position=0, text="First", text_hash="h1")
    sec = SimpleNamespace(id=uuid4(), name="Part I Item 1. Business", paragraphs=[p1, p0])
    sec_session = FakeAsyncSession(
        gets={(Filings, filing_id): filing},
        scalars_results=[[sec]],
    )
    sections_resp = run_coro(
        main.get_filing_sections(filing_id, include_paragraphs=True, db=sec_session)
    )
    assert sections_resp["sections"][0]["paragraph_count"] == 2
    assert [p["text"] for p in sections_resp["sections"][0]["paragraphs"]] == [
        "First",
        "Second",
    ]

    missing_session = FakeAsyncSession()
    with pytest.raises(HTTPException) as exc:
        run_coro(main.get_filing_sections(uuid4(), db=missing_session))
    assert exc.value.status_code == 404

    called_with = {}

    async def fake_run_pipeline(**kwargs):
        called_with.update(kwargs)
        return {"detect": {"filings_matched": 1}, "fetch": {"fetched": 1}, "parse": {"parsed": 1}}

    monkeypatch.setattr(main, "run_pipeline", fake_run_pipeline)
    trigger_resp = run_coro(
        main.trigger_pipeline(
            main.PipelineRunRequest(tickers=["MSFT"], retry_failed=True),
            session_factory="sentinel-factory",
        )
    )
    assert trigger_resp["parse"]["parsed"] == 1
    assert called_with["tickers"] == ["MSFT"]
    assert called_with["retry_failed"] is True
    assert called_with["session_factory"] == "sentinel-factory"
