"""The ``dt`` command."""

from __future__ import annotations

import contextlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from pydantic import ValidationError

from decisiontrace import __version__
from decisiontrace.config import Config, default_home, init_home, load_config
from decisiontrace.ids import new_ulid
from decisiontrace.model import SCHEMA_VERSION, DecisionTrace, parse_record, to_json_dict
from decisiontrace.schema import schema_errors, schema_path
from decisiontrace.store import Store, StoreError
from decisiontrace.views import current_outcome, render_trace, short

app = typer.Typer(
    help="DecisionTrace: record why your AI made a decision, and recall it later.",
    no_args_is_help=True,
    add_completion=False,
)

HomeOption = Annotated[
    Path | None,
    typer.Option("--home", envvar="DT_HOME", help="Store directory [default: ~/.decisiontrace]"),
]


class _State:
    home: Path | None = None


state = _State()


@app.callback()
def main(home: HomeOption = None) -> None:
    state.home = home


def _config() -> Config:
    return load_config(state.home or default_home())


def _open_store(drain_first: bool = False) -> Store:
    config = _config()
    if not config.db_path.exists():
        typer.echo(f"No store at {config.home}. Run: dt init", err=True)
        raise typer.Exit(code=2)
    if drain_first:
        from decisiontrace.adapters.claude_code.drain import drain

        drain(config.home)
    return Store.open(config)


def _fail(message: str) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code=1)


VERIFICATION_METHODS = ("human", "automated", "outcome_signal", "precedent", "sample")


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _messages(exc: ValidationError) -> list[str]:
    return [str(e["msg"]).removeprefix("Value error, ") for e in exc.errors()]


@app.command()
def version() -> None:
    """Show the package and schema versions."""
    typer.echo(f"decisiontrace {__version__} (schema {SCHEMA_VERSION})")


@app.command()
def schema() -> None:
    """Print the path of the DecisionTrace JSON Schema."""
    typer.echo(str(schema_path()))


@app.command()
def init() -> None:
    """Create the local store (safe to run again)."""
    config = init_home(state.home or default_home())
    with Store.open(config) as store:
        count = store.count()
    typer.echo(f"DecisionTrace store ready at {config.db_path} ({count} records)")
    typer.echo(f"Config: {config.config_path}  (bodies stored: {str(config.store_bodies).lower()})")


@app.command()
def validate(
    paths: Annotated[list[Path], typer.Argument(help=".json or .jsonl files of records")],
) -> None:
    """Check records against the schema and the Python models (without storing them)."""
    failures = 0
    count = 0
    for path in paths:
        for label, data in _read_records(path):
            count += 1
            problems = _problems(data)
            if problems:
                failures += 1
                typer.echo(f"FAIL {label}", err=True)
                for problem in problems:
                    typer.echo(f"  {problem}", err=True)
    typer.echo(f"{count - failures}/{count} records valid")
    if failures:
        raise typer.Exit(code=1)


@app.command()
def append(
    paths: Annotated[list[Path], typer.Argument(help=".json or .jsonl files of records")],
) -> None:
    """Validate, redact and append records to the store (all or nothing)."""
    batch: list[dict[str, Any]] = []
    for path in paths:
        for label, data in _read_records(path):
            problems = _problems(data)
            if problems:
                _fail(f"{label}: {problems[0]}")
            batch.append(data)
    with _open_store() as store:
        try:
            results = store.append_many(batch)
        except StoreError as exc:
            _fail(str(exc))
    redacted = sum(r.redactions for r in results)
    note = f" ({redacted} values redacted)" if redacted else ""
    typer.echo(f"Appended {len(results)} records{note}")


@app.command()
def log(
    limit: Annotated[int, typer.Option("--limit", "-n", help="How many decisions")] = 20,
    kind: Annotated[str | None, typer.Option(help="Filter by decision kind prefix")] = None,
    since: Annotated[str | None, typer.Option(help="Only after this date (YYYY-MM-DD)")] = None,
) -> None:
    """List recent decisions, newest first."""
    with _open_store(drain_first=True) as store:
        rows = list(
            store.records(record_type="decision", decision_kind=kind, since=since, limit=limit)
        )
        if not rows:
            typer.echo("No decisions recorded yet.")
            return
        for rec in rows:
            assert isinstance(rec, DecisionTrace)
            outcome = current_outcome(rec, store.related(rec.id))
            when = rec.actor_time.started_at.strftime("%Y-%m-%d %H:%M")
            intent = rec.intent if len(rec.intent) <= 60 else rec.intent[:59] + "…"
            typer.echo(f"{when}  {short(rec.id)}  {rec.decision_kind:<22} {intent}  [{outcome}]")


@app.command()
def show(
    record_id: Annotated[str, typer.Argument(help="Record id or unique prefix")],
    as_json: Annotated[bool, typer.Option("--json", help="Raw records as JSON")] = False,
) -> None:
    """Show one decision with its rules, exceptions, alternatives, approvals and outcome."""
    with _open_store(drain_first=True) as store:
        try:
            rec = store.get(record_id)
        except StoreError as exc:
            _fail(str(exc))
        if not isinstance(rec, DecisionTrace):
            rec = store.get(rec.trace_id)
        assert isinstance(rec, DecisionTrace)
        related = store.related(rec.id)
        if as_json:
            out = [to_json_dict(rec), *(to_json_dict(r) for r in related)]
            typer.echo(json.dumps(out, indent=2, ensure_ascii=False))
            return
        typer.echo(render_trace(rec, related, store.links_to(rec.id)))


@app.command()
def outcome(
    record_id: Annotated[str, typer.Argument(help="Decision id or unique prefix")],
    accepted: Annotated[bool, typer.Option("--accepted", help="It worked")] = False,
    reverted: Annotated[bool, typer.Option("--reverted", help="It was undone")] = False,
    overridden: Annotated[bool, typer.Option("--overridden", help="A human overrode it")] = False,
    escalated: Annotated[bool, typer.Option("--escalated", help="It had to go up a level")] = False,
    failed: Annotated[bool, typer.Option("--failed", help="It failed")] = False,
    complained: Annotated[bool, typer.Option("--complained", help="Someone complained")] = False,
    note: Annotated[str | None, typer.Option("--note", help="What happened")] = None,
    value_usd: Annotated[float | None, typer.Option(help="Money gained (+) or lost (-)")] = None,
    by: Annotated[str, typer.Option(help="Who is recording this")] = "user:local",
    vwu: Annotated[
        str | None,
        typer.Option(
            "--vwu",
            help="Also record a verified work unit of this kind (e.g. code.change); needs --accepted",
        ),
    ] = None,
    verified_by: Annotated[
        str | None,
        typer.Option(help="How the unit was verified: " + ", ".join(VERIFICATION_METHODS)),
    ] = None,
    reversal_days: Annotated[
        float | None, typer.Option(help="Days the unit can still be reversed [default: 7]", min=0)
    ] = None,
    reversal_cost: Annotated[
        float | None, typer.Option(help="Most it would cost to reverse the unit, in USD", min=0)
    ] = None,
    quantity: Annotated[
        float | None, typer.Option(help="Units delivered [default: 1]", min=0)
    ] = None,
    quality_metric: Annotated[
        str | None, typer.Option(help="Metric definition the unit was measured on")
    ] = None,
    quality_threshold: Annotated[
        float | None, typer.Option(help="Threshold the unit had to meet")
    ] = None,
    quality_value: Annotated[float | None, typer.Option(help="What the unit achieved")] = None,
    quality_direction: Annotated[
        str | None, typer.Option(help="higher (default) or lower is better")
    ] = None,
) -> None:
    """Record what happened after a decision (appended; the decision is never edited)."""
    unit_options = (
        verified_by,
        reversal_days,
        reversal_cost,
        quantity,
        quality_metric,
        quality_threshold,
        quality_value,
        quality_direction,
    )
    if vwu is None and any(o is not None for o in unit_options):
        _fail("--verified-by, --reversal-*, --quantity and --quality-* describe a unit: add --vwu")
    if vwu is not None and not accepted:
        _fail("--vwu needs --accepted: a unit counts only once its work is accepted")
    flags = {
        "accepted": accepted,
        "reverted": reverted,
        "overridden": overridden,
        "escalated": escalated,
        "failed": failed,
        "complained": complained,
    }
    chosen = [k for k, v in flags.items() if v]
    if len(chosen) > 1:
        _fail("choose one outcome flag")
    status = chosen[0] if chosen else ("other" if note else None)
    if status is None:
        _fail("give an outcome flag (e.g. --accepted) or --note")
    with _open_store() as store:
        try:
            trace = store.get(record_id)
        except StoreError as exc:
            _fail(str(exc))
        if not isinstance(trace, DecisionTrace):
            _fail(f"{record_id} is not a decision")
        now = datetime.now(UTC).replace(microsecond=0)
        record: dict[str, Any] = {
            "record_type": "outcome",
            "schema_version": SCHEMA_VERSION,
            "id": new_ulid(),
            "namespace": trace.namespace,
            "trace_id": trace.id,
            "status": status,
            "recorded_by": {"type": "human", "id": by},
            "recorded_at": _iso(now),
        }
        if note:
            record["note"] = note
        if value_usd is not None:
            record["value_usd"] = value_usd
        if vwu is not None:
            record["vwu"] = _unit_block(
                vwu,
                now,
                by,
                method=verified_by or "human",
                reversal_days=7.0 if reversal_days is None else reversal_days,
                reversal_cost=reversal_cost,
                quantity=quantity,
                quality=(quality_metric, quality_threshold, quality_value, quality_direction),
            )
        try:
            store.append(record)
        except ValidationError as exc:
            _fail("; ".join(_messages(exc)))
    typer.echo(f"Recorded outcome '{status}' for {short(trace.id)}: {trace.intent}")
    if vwu is not None:
        until = record["vwu"]["reversal"]["window_ends_at"][:10]
        typer.echo(
            f"Verified work unit: {vwu} x{quantity if quantity is not None else 1:g},"
            f" verified by {verified_by or 'human'}; reversible until {until}"
        )


def _unit_block(
    unit: str,
    now: datetime,
    by: str,
    *,
    method: str,
    reversal_days: float,
    reversal_cost: float | None,
    quantity: float | None,
    quality: tuple[str | None, float | None, float | None, str | None],
) -> dict[str, Any]:
    """The ``vwu`` block of an outcome record, from ``dt outcome`` options."""
    if method not in VERIFICATION_METHODS:
        _fail(f"--verified-by must be one of: {', '.join(VERIFICATION_METHODS)}")
    metric, threshold, value, direction = quality
    if metric is None and (threshold is not None or value is not None or direction is not None):
        _fail("--quality-threshold, --quality-value and --quality-direction need --quality-metric")
    if direction not in (None, "higher", "lower"):
        _fail("--quality-direction must be higher or lower")
    verification: dict[str, Any] = {"method": method, "at": _iso(now)}
    if method == "human":
        verification["verifier"] = {"type": "human", "id": by}
    block: dict[str, Any] = {
        "unit": unit,
        "verification": verification,
        "reversal": {"window_ends_at": _iso(now + timedelta(days=reversal_days))},
    }
    if reversal_cost is not None:
        block["reversal"]["max_cost_usd"] = reversal_cost
    if quantity is not None:
        block["quantity"] = quantity
    if metric is not None:
        q: dict[str, Any] = {"metric": metric}
        for key, val in (("threshold", threshold), ("value", value), ("direction", direction)):
            if val is not None:
                q[key] = val
        block["quality"] = q
    return block


@app.command(name="vwu")
def vwu_list(
    since: Annotated[
        str | None, typer.Option(help="Only units recorded on or after this date (YYYY-MM-DD)")
    ] = None,
    state_filter: Annotated[
        str | None, typer.Option("--state", help="provisional, final or reverted")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="One JSON object per unit")] = False,
) -> None:
    """List verified work units: work delivered, accepted, and still reversible or final."""
    from decisiontrace import vwu as vwu_mod

    if state_filter is not None and state_filter not in vwu_mod.STATES:
        _fail(f"--state must be one of: {', '.join(vwu_mod.STATES)}")
    with _open_store() as store:
        found = [
            u
            for u in vwu_mod.units(store, since=since)
            if state_filter is None or u.state == state_filter
        ]
    if as_json:
        typer.echo(json.dumps([u.to_json() for u in found], indent=2))
        return
    if not found:
        typer.echo("No verified work units yet. Record one with:")
        typer.echo("  dt outcome <id> --accepted --vwu <unit>   or   dt outcomes detect --vwu")
        return
    for u in found:
        who = (u.executor.name or u.executor.id) if u.executor else "-"
        if u.executor and u.executor.org:
            who += f" ({u.executor.org})"
        value = f"${u.value_usd:,.2f}" if u.value_usd is not None else ""
        typer.echo(
            f"{short(u.trace_id)}  {u.unit:<22} x{u.quantity:<5g} {who[:28]:<28}"
            f" {u.method:<14} {u.state:<11} {value}"
        )
    s = vwu_mod.summary(found)
    typer.echo(
        f"\n{s['units']:g} unit(s): {s['final']:g} final, {s['provisional']:g} provisional,"
        f" {s['reverted']:g} reverted. Verified without a person:"
        f" {s['verified_without_a_person']:.0%}"
    )


@app.command()
def verify() -> None:
    """Recompute the hash chain and report any tampering."""
    with _open_store() as store:
        result = store.verify()
    if result.ok:
        typer.echo(f"OK: {result.count} records, chain intact")
        typer.echo(f"head {result.head}")
        return
    typer.echo(f"TAMPERED: {len(result.problems)} problem(s) in {result.count} records", err=True)
    for problem in result.problems[:50]:
        typer.echo(f"  {problem}", err=True)
    raise typer.Exit(code=1)


@app.command()
def export(
    jsonl: Annotated[
        bool, typer.Option("--jsonl", help="JSON Lines (the only format for now)")
    ] = True,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="File (default stdout)")
    ] = None,
) -> None:
    """Export every record, oldest first, with its hash-chain fields."""
    del jsonl
    with _open_store() as store:
        if output:
            with output.open("w", encoding="utf-8") as fh:
                n = store.export_jsonl(fh)
            typer.echo(f"Exported {n} records to {output}", err=True)
        else:
            store.export_jsonl(sys.stdout)


def _embedder(config: Config) -> Any:
    from decisiontrace.recall.embeddings import get_embedder

    try:
        return get_embedder(config.home)
    except Exception as exc:  # optional dependency missing or model unavailable
        typer.echo(f"(embeddings unavailable: {exc}; using full-text search)", err=True)
        return None


@app.command()
def why(
    target: Annotated[str, typer.Argument(help="Decision id/prefix, file path, or git commit")],
    precedents: Annotated[int, typer.Option(help="How many similar decisions to list")] = 3,
) -> None:
    """Explain, in plain English, why a decision was made."""
    from decisiontrace.recall.why import explain, resolve_target

    with _open_store(drain_first=True) as store:
        try:
            trace = resolve_target(store, target, Path.cwd())
        except StoreError as exc:
            _fail(str(exc))
        typer.echo(explain(store, trace, precedents=precedents))


@app.command()
def similar(
    query: Annotated[str, typer.Argument(help="Decision id/prefix, or a description")],
    limit: Annotated[int, typer.Option("--limit", "-n")] = 5,
) -> None:
    """Rank past decisions by similarity, with the score breakdown (P, X, C, A, T, Δt)."""
    from decisiontrace.recall.precedent import search
    from decisiontrace.recall.precedent import similar as rank_similar

    with _open_store(drain_first=True) as store:
        embedder = _embedder(store.config)
        base = None
        with contextlib.suppress(StoreError):
            base = store.get(query)
        if isinstance(base, DecisionTrace):
            hits = rank_similar(store, base, limit=limit, embedder=embedder)
            typer.echo(f"Precedents for {short(base.id)}: {base.intent}")
        else:
            hits = search(store, query, limit=limit, embedder=embedder)
            typer.echo(f"Decisions matching: {query}")
        if not hits:
            typer.echo("  none found")
            return
        for h in hits:
            when = h.trace.actor_time.started_at.strftime("%Y-%m-%d")
            label = f"{h.strength} {h.score:.2f}" if h.components else f"{h.score:.2f}"
            typer.echo(f"  {when}  {short(h.trace.id)}  [{label}]  {h.trace.intent[:70]}")
            if h.components:
                c = h.components
                typer.echo(
                    f"      P {c['P']:.2f}  X {c['X']:.2f}  C {c['C']:.2f}  A {c['A']:.2f}"
                    f"  T {c['T']:.2f}  Δt {c['dt']:.2f}y"
                )


@app.command()
def ask(
    question: Annotated[
        str, typer.Argument(help="e.g. 'which refunds needed an exception last week?'")
    ],
    llm: Annotated[
        bool,
        typer.Option(
            "--llm", help="Have Claude write the answer (sends matching redacted records)"
        ),
    ] = False,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 10,
) -> None:
    """Ask a question about your decisions. Works offline; --llm uses Claude."""
    from decisiontrace.recall.ask import answer_llm, answer_offline

    with _open_store(drain_first=True) as store:
        if llm:
            try:
                typer.echo(answer_llm(store, question, limit))
                return
            except ImportError:
                _fail("--llm needs: pip install 'liquicent-decisiontrace[llm]'")
            except Exception as exc:  # no credentials, network, API error
                typer.echo(
                    f"(Claude unavailable: {type(exc).__name__}; answering offline)", err=True
                )
        typer.echo(answer_offline(store, question, limit))


@app.command()
def reindex() -> None:
    """Rebuild search indexes and compute missing embeddings (if enabled)."""
    from decisiontrace.recall.embeddings import embed_missing

    config = _config()
    with _open_store() as store:
        store._conn.execute("DELETE FROM meta WHERE key = 'index_version'")
    with _open_store() as store:  # reopening rebuilds the full-text and file/commit index
        embedder = _embedder(config)
        added = embed_missing(store, embedder) if embedder else 0
        typer.echo(
            f"Indexed {store.count()} records"
            + (f"; {added} new embeddings ({embedder.name})" if embedder else "")
        )


@app.command(name="eval")
def eval_golden(
    golden: Annotated[Path | None, typer.Argument(help="Golden set (.jsonl)")] = None,
    sample_n: Annotated[
        int, typer.Option("--sample", help="Draft a golden set from N real decisions instead")
    ] = 0,
    output: Annotated[Path | None, typer.Option("--output", "-o")] = None,
) -> None:
    """Score `dt why` against a hand-checked golden set (or draft one with --sample)."""
    from decisiontrace.recall.golden import evaluate, load, sample

    with _open_store(drain_first=True) as store:
        if sample_n:
            cases = sample(store, sample_n)
            text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases)
            if output:
                output.write_text(text, encoding="utf-8")
                typer.echo(f"Drafted {len(cases)} cases in {output}; fill in must_mention by hand.")
            else:
                typer.echo(text, nl=False)
            return
        if golden is None:
            _fail("give a golden .jsonl file, or --sample N to draft one")
        results = evaluate(store, load(golden))
    passed = sum(r.passed for r in results)
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        typer.echo(f"{mark}  {r.target}" + ("" if r.passed else "  — " + "; ".join(r.problems)))
    score = passed / len(results) if results else 0.0
    typer.echo(f"\n{passed}/{len(results)} correct ({score:.0%}); target 80%")
    if score < 0.8:
        raise typer.Exit(code=1)


@app.command(name="ingest-otel")
def ingest_otel(
    port: Annotated[int, typer.Option(help="OTLP/HTTP port to listen on")] = 4318,
    host: Annotated[
        str, typer.Option(help="Loopback address to listen on (127.0.0.1, ::1, localhost)")
    ] = "127.0.0.1",
    file: Annotated[
        list[Path] | None, typer.Option("--file", "-f", help="Ingest OTLP JSON file(s) and exit")
    ] = None,
    settle: Annotated[
        float, typer.Option(help="Seconds a trace must be quiet before it's stored")
    ] = 2.0,
) -> None:
    """Receive OpenTelemetry GenAI spans (OTLP/HTTP) and store them as decisions."""
    import threading
    import time

    from decisiontrace.adapters.otel.ingest import (
        Buffer,
        decisions_from_spans,
        make_server,
        parse_otlp_json,
        store_decisions,
    )

    config = _config()
    if not config.db_path.exists():
        config = init_home(config.home)
    if file:
        spans = []
        for path in file:
            text = path.read_text(encoding="utf-8").strip()
            payloads = (
                [json.loads(line) for line in text.splitlines() if line.strip()]
                if path.suffix == ".jsonl"
                else [json.loads(text)]
            )
            for payload in payloads:
                spans += parse_otlp_json(payload)
        with Store.open(config) as store:
            added = store_decisions(store, decisions_from_spans(spans, config.namespace))
        typer.echo(f"{added} decisions from {len(spans)} spans")
        return
    from decisiontrace.local import require_loopback

    try:
        require_loopback(host)
    except ValueError as exc:
        _fail(str(exc))
    buffer = Buffer(lambda: Store.open(config), config.namespace, settle)
    server = make_server(buffer, host, port)
    stop = threading.Event()

    def flusher() -> None:
        while not stop.is_set():
            time.sleep(0.5)
            try:
                if n := buffer.flush():
                    typer.echo(f"stored {n} decision(s)", err=True)
            except Exception as exc:
                typer.echo(f"flush failed: {exc}", err=True)

    threading.Thread(target=flusher, daemon=True).start()
    typer.echo(
        f"Listening for OTLP/HTTP on http://{host}:{port}/v1/traces  (Ctrl-C to stop)", err=True
    )
    typer.echo(
        "Point your exporter at it: OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318", err=True
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        buffer.flush(force=True)
        typer.echo(f"{buffer.added} decisions stored", err=True)


TARGETS = ("claude-code", "claude-desktop", "cursor")
MCP_TARGETS = ("claude-desktop", "cursor")
ScopeOption = Annotated[
    str, typer.Option("--scope", help="user (all projects), project, or local (not committed)")
]


@app.command()
def install(
    target: Annotated[str, typer.Argument(help="What to hook into: claude-code")],
    scope: ScopeOption = "user",
    with_mcp: Annotated[
        bool,
        typer.Option(
            "--mcp/--no-mcp",
            help="claude-code: also add the MCP server (record, recall, outcome)",
        ),
    ] = True,
) -> None:
    """Start recording: claude-code (hooks + MCP server), or claude-desktop / cursor (MCP).

    Decisions are logged automatically from the first session, with no prompt to add.
    Turn the automatic part off with `dt auto off`."""
    if target not in TARGETS:
        _fail(f"unknown target {target!r}; choose from: {', '.join(TARGETS)}")
    config = init_home(state.home or default_home())
    Store.open(config).close()
    custom_home = config.home if config.home != default_home() else None
    if target in MCP_TARGETS:
        from decisiontrace.adapters.mcp.clients import install as mcp_install

        path = mcp_install(target, custom_home)
        typer.echo(f"DecisionTrace MCP server added to {path}")
        typer.echo("Restart the app; it will show tools record, recall and outcome.")
        typer.echo(_auto_line(config))
        return
    from decisiontrace.adapters.claude_code.install import install as do_install
    from decisiontrace.adapters.claude_code.install import mcp_config_path

    try:
        path = do_install(scope, mcp=with_mcp, home=custom_home)
    except (ValueError, json.JSONDecodeError) as exc:
        _fail(str(exc))
    typer.echo(f"Claude Code hooks installed in {path}")
    if with_mcp:
        typer.echo(f"DecisionTrace MCP server added to {mcp_config_path(scope)}")
        typer.echo("Restart Claude Code (or start a new session) to pick it up.")
    typer.echo(_auto_line(config))
    typer.echo(f"Decisions go to {config.db_path}. Remove with: dt uninstall claude-code")
    if config.home != default_home():
        typer.echo(f"Note: set DT_HOME={config.home} in the environment Claude Code runs in.")


def _auto_line(config: Config) -> str:
    if config.auto_record:
        return "Automatic decision logging is on: no prompt needed. Turn off with: dt auto off"
    return "Automatic decision logging is off; decisions are logged when asked. dt auto on"


@app.command()
def auto(
    switch: Annotated[
        str | None, typer.Argument(help="on or off; leave out to show the current setting")
    ] = None,
) -> None:
    """Turn automatic decision logging on or off (on by default).

    When on, Claude Code, Claude Desktop, Cursor and other MCP clients are asked to log
    decisions with rules, exceptions and approvals on their own. Hooks keep recording tool
    calls either way; DT_AUTO_RECORD=0 or 1 in the environment wins over this setting."""
    from decisiontrace import autolog

    home = state.home or default_home()
    if switch is not None:
        if switch.lower() not in ("on", "off"):
            _fail(f"expected on or off, not {switch!r}")
        init_home(home)
        path = autolog.set_enabled(home, switch.lower() == "on")
        typer.echo(f"Saved in {path}. Takes effect in new sessions (restart the app).")
    typer.echo(_auto_line(load_config(home)))
    override = autolog.env_override()
    if override is not None:
        typer.echo(
            f"Note: {autolog.ENV} in this environment sets it {'on' if override else 'off'}."
        )


@app.command()
def uninstall(
    target: Annotated[str, typer.Argument(help="What to unhook: claude-code")],
    scope: ScopeOption = "user",
) -> None:
    """Stop recording (recorded decisions are kept)."""
    if target not in TARGETS:
        _fail(f"unknown target {target!r}; choose from: {', '.join(TARGETS)}")
    if target in MCP_TARGETS:
        from decisiontrace.adapters.mcp.clients import uninstall as mcp_uninstall

        mcp_path, found = mcp_uninstall(target)
        typer.echo(
            f"Removed DecisionTrace from {mcp_path}" if found else f"Not configured in {mcp_path}"
        )
        return
    from decisiontrace.adapters.claude_code.install import has_mcp_server, mcp_config_path
    from decisiontrace.adapters.claude_code.install import uninstall as do_uninstall

    try:
        had_mcp = has_mcp_server(scope)
        path, removed = do_uninstall(scope)
    except (ValueError, json.JSONDecodeError) as exc:
        _fail(str(exc))
    if removed:
        typer.echo(f"Removed {removed} DecisionTrace hooks from {path}")
    else:
        typer.echo(f"No DecisionTrace hooks found in {path}")
    if had_mcp:
        typer.echo(f"Removed the DecisionTrace MCP server from {mcp_config_path(scope)}")


@app.command()
def mcp(
    config_for: Annotated[
        str | None,
        typer.Option(
            "--config", help="Print setup for a client instead: claude-desktop, cursor, claude-code"
        ),
    ] = None,
    http: Annotated[
        bool, typer.Option("--http", help="Serve over HTTP on this machine (localhost only)")
    ] = False,
    host: Annotated[
        str, typer.Option(help="HTTP: loopback address to listen on (127.0.0.1, ::1, localhost)")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="HTTP: port")] = 8765,
    tools: Annotated[
        str, typer.Option(help="HTTP: tools to expose, comma-separated")
    ] = "record,recall,outcome",
    client_name: Annotated[
        str, typer.Option(help="HTTP: client name stored on each decision")
    ] = "mcp-http",
    # Removed in 0.2.0 with the shared server; kept hidden so old commands fail with a reason.
    token: Annotated[str | None, typer.Option(hidden=True)] = None,
    allowed_host: Annotated[list[str] | None, typer.Option(hidden=True)] = None,
    access_log: Annotated[bool, typer.Option(hidden=True)] = False,
    new_token: Annotated[bool, typer.Option("--new-token", hidden=True)] = False,
) -> None:
    """Run the MCP server: local (stdio), or over HTTP on this machine with --http."""
    from decisiontrace.local import TEAMS_HINT

    if new_token or token or allowed_host or access_log:
        _fail(
            "--token, --new-token, --allowed-host and --access-log were removed with the shared "
            f"server. {TEAMS_HINT}"
        )
    if http:
        from decisiontrace.mcp_http import build_app
        from decisiontrace.mcp_http import serve as serve_http

        chosen = [t.strip() for t in tools.split(",") if t.strip()]
        try:
            build_app(chosen, client_name, host)  # validate before binding
        except ValueError as exc:
            _fail(str(exc))
        typer.echo(
            f"DecisionTrace MCP on http://{host}:{port}/mcp · tools: {', '.join(chosen)} · "
            "this machine only",
            err=True,
        )
        serve_http(host, port, chosen, client_name)
        return
    if config_for:
        from decisiontrace.adapters.mcp.clients import snippet

        cfg = _config()
        try:
            typer.echo(snippet(config_for, cfg.home if cfg.home != default_home() else None))
        except ValueError as exc:
            _fail(str(exc))
        return
    from decisiontrace.mcp_server import main as serve

    serve()


@app.command()
def drain() -> None:
    """Move queued hook events into the store now (normally automatic)."""
    from decisiontrace.adapters.claude_code.drain import drain as do_drain

    config = _config()
    result = do_drain(config.home)
    if result.skipped_locked:
        typer.echo("Another drain is running.")
        return
    typer.echo(
        f"{result.added} decisions added from {result.events} events"
        + (f"; {result.kept} events wait for their turn to finish" if result.kept else "")
        + (f"; {result.failed} events kept in queue/failed" if result.failed else "")
    )


# -- DecisionTrace Cloud (optional) ----------------------------------------------------------

ServerOption = Annotated[
    str | None,
    typer.Option(
        "--server",
        help="DecisionTrace Cloud address, e.g. https://cloud.example.com "
        "[default: DT_CLOUD_SERVER, then [cloud] server in config.toml]",
    ),
]


@app.command()
def login(server: ServerOption = None) -> None:
    """Optional: sign this machine in to DecisionTrace Cloud, the Liquicent team version.

    Shows a short code to approve in the browser, then keeps a token in the store directory,
    readable by you only. Nothing is sent until you run `dt sync`."""
    from decisiontrace import cloud

    config = _config()
    address = server or cloud.configured_server(config.home)
    if not address:
        _fail(
            "no DecisionTrace Cloud address set. Use dt login --server <address> "
            f"(your team admin has it), or set {cloud.SERVER_ENV}. "
            f"About the team version: {cloud.TEAMS_URL}"
        )
    try:
        creds = cloud.login(config.home, address, printer=typer.echo)
    except cloud.CloudError as exc:
        _fail(str(exc))
    typer.echo(f"Signed in to {creds.team or creds.server}. Send your records with: dt sync")


@app.command()
def logout() -> None:
    """Sign this machine out of DecisionTrace Cloud and delete its token. Local records stay."""
    from decisiontrace import cloud

    try:
        _, message = cloud.logout(_config().home)
    except cloud.CloudError as exc:
        _fail(str(exc))
    typer.echo(message)


@app.command()
def sync(
    show_status: Annotated[
        bool,
        typer.Option("--status", help="Show what the server has and what is waiting; send nothing"),
    ] = False,
    batch_size: Annotated[
        int, typer.Option("--batch-size", min=1, max=1000, help="Records per upload")
    ] = 1000,
) -> None:
    """Send this store's records to DecisionTrace Cloud (after `dt login`).

    Sends only what the server doesn't have, oldest first, with the hash chain, so it is safe
    to run again at any time. Records stay on this machine either way."""
    from decisiontrace import cloud

    config = _config()
    try:
        creds = cloud.require_credentials(config.home)
    except cloud.CloudError as exc:
        _fail(str(exc))
    with _open_store(drain_first=True) as store:
        try:
            if show_status:
                head = cloud.status(creds)
                seq = cloud.start_position(store, str(head.get("chain_head") or ""))
                typer.echo(f"Team:    {head.get('team') or creds.team}")
                typer.echo(f"Server:  {creds.server}")
                typer.echo(f"On the server from this machine: {head.get('records', '?')} records")
                typer.echo(f"Waiting to send: {store.count_after(seq)} records")
                for line in cloud.describe_limits(
                    head.get("usage") or {}, head.get("limits") or {}
                ):
                    typer.echo(f"  {line}")
                if head.get("notice"):
                    typer.echo(f"Note: {head['notice']}")
                return
            result = cloud.sync(store, creds, batch_size=batch_size, printer=typer.echo)
        except cloud.CloudError as exc:
            _fail(str(exc))
    team = creds.team or creds.server
    if result.sent == 0 and not result.paused:
        typer.echo(f"Up to date: {team} has every record from this store.")
    else:
        typer.echo(
            f"Sent {result.accepted} records to {team}"
            + (f" ({result.skipped} it already had)" if result.skipped else "")
            + "."
        )
    if result.notice:
        typer.echo(f"Note: {result.notice}")
    if result.paused:
        why = cloud.PAUSE_HELP.get(result.reason or "", "Your team is past its plan.")
        typer.echo(
            f"Paused: {why} {result.waiting} records wait on this machine and go up in order "
            "the next time you run dt sync after the team pays or removes an agent.",
            err=True,
        )
        if result.message:
            typer.echo(result.message, err=True)
        raise typer.Exit(code=3)


def _problems(data: Any) -> list[str]:
    problems = schema_errors(data)
    if not problems:
        try:
            parse_record(data)
        except ValidationError as exc:
            problems = [f"model: {e['msg']} at {e['loc']}" for e in exc.errors()]
    return problems


def _read_records(path: Path) -> list[tuple[str, Any]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [
            (f"{path}:{n}", json.loads(line))
            for n, line in enumerate(text.splitlines(), start=1)
            if line.strip()
        ]
    data = json.loads(text)
    if isinstance(data, list):
        return [(f"{path}[{i}]", item) for i, item in enumerate(data)]
    return [(str(path), data)]


outcomes_app = typer.Typer(
    help="Fill in outcomes from signals that already exist.", no_args_is_help=True
)
app.add_typer(outcomes_app, name="outcomes")


@outcomes_app.command("detect")
def outcomes_detect(
    git: Annotated[
        list[Path] | None,
        typer.Option("--git", help="Git repository to read reverts and merges from (repeatable)"),
    ] = None,
    events: Annotated[
        list[Path] | None,
        typer.Option("--events", help="JSON Lines of business-system events (repeatable)"),
    ] = None,
    preset: Annotated[
        str, typer.Option(help="Event format: generic, stripe, zendesk, jira, github, pagerduty")
    ] = "generic",
    assume_accepted_after: Annotated[
        float | None,
        typer.Option(
            help="Opt-in: take a decision with no negative signal after N days as accepted"
        ),
    ] = None,
    settle_days: Annotated[
        float, typer.Option(help="Days a merged commit must survive to count as accepted")
    ] = 3.0,
    since: Annotated[
        str | None, typer.Option(help="Only decisions after this date (YYYY-MM-DD)")
    ] = None,
    no_chain: Annotated[
        bool, typer.Option("--no-chain", help="Skip signals inside the store itself")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would be recorded; write nothing")
    ] = False,
    vwu: Annotated[
        bool,
        typer.Option(
            "--vwu",
            help="Record accepted delivery signals (git merges, business events) as verified"
            " work units",
        ),
    ] = False,
    vwu_window_days: Annotated[
        float,
        typer.Option(
            help="Reversal window for units from business events, in days (git uses --settle-days)",
            min=0,
        ),
    ] = 7.0,
) -> None:
    """Detect outcomes: overrides and reversals in the store, git reverts/merges, business events.

    Never overrides an outcome a person recorded; safe to run repeatedly (e.g. daily from cron).
    """
    from decisiontrace.outcomes import apply, plan
    from decisiontrace.outcomes import base as ob
    from decisiontrace.outcomes import chain as chain_mod
    from decisiontrace.outcomes import events as events_mod
    from decisiontrace.outcomes import git as git_mod
    from decisiontrace.outcomes import silence as silence_mod

    if preset not in events_mod.PRESETS:
        _fail(f"unknown preset {preset!r}: choose from {', '.join(events_mod.PRESETS)}")
    with _open_store(drain_first=True) as store:
        traces = ob.decisions(store, since)
        signals: list[ob.Signal] = []
        if not no_chain:
            signals += chain_mod.detect(traces)
        for repo in git or []:
            try:
                signals += git_mod.detect(traces, repo, settle_days=settle_days)
            except git_mod.GitError as exc:
                _fail(f"{repo}: {exc}")
        if events:
            evs, skipped = events_mod.read(events, preset)
            signals += events_mod.detect(traces, evs, preset)
            if skipped:
                typer.echo(
                    f"({skipped} event line(s) not understood by the {preset} preset were skipped)",
                    err=True,
                )
        if assume_accepted_after is not None:
            signals += silence_mod.detect(traces, assume_accepted_after)
        todo = plan(store, signals)
        for s in todo:
            unit = f" [vwu {s.unit.unit}]" if s.unit and ob.records_unit(s, vwu) else ""
            typer.echo(f"{short(s.trace_id)}  {s.status:<11} {s.source:<16} {s.note[:90]}{unit}")
        if not todo:
            typer.echo("No new outcomes.")
            return
        if dry_run:
            typer.echo(f"\n{len(todo)} outcome(s) would be recorded (dry run).")
            return
        n = apply(store, todo, vwu=vwu, vwu_window_days=vwu_window_days)
        units = sum(ob.records_unit(s, vwu) for s in todo)
        made = f", {units} of them verified work units" if units else ""
        typer.echo(
            f"\nRecorded {n} outcome(s){made}. Human-recorded outcomes were left as they are."
        )
