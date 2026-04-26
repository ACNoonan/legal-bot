"""Typer CLI entry points."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .extraction import events as event_extraction
from .ingest import text as text_ingest
from .llm.client import MissingAPIKey
from .llm.extract import ExtractionError
from .matters import manager as matters
from .retrieval import lexical
from .storage import db

app = typer.Typer(help="Personal legal research agent.", no_args_is_help=True)
matter_app = typer.Typer(help="Matter lifecycle.", no_args_is_help=True)
intake_app = typer.Typer(help="Ingest user evidence into the active matter.", no_args_is_help=True)
timeline_app = typer.Typer(help="Build and review the event timeline.", no_args_is_help=True)
app.add_typer(matter_app, name="matter")
app.add_typer(intake_app, name="intake")
app.add_typer(timeline_app, name="timeline")

console = Console()
err_console = Console(stderr=True)


@matter_app.command("create")
def matter_create(
    name: str = typer.Argument(..., help="Human-readable matter name"),
    activate: bool = typer.Option(
        True, "--activate/--no-activate", help="Set as active matter"
    ),
) -> None:
    """Create a new matter."""
    matter = matters.create(name=name)
    if activate:
        matters.set_active(matter.id)
    console.print(f"Created matter [bold]{matter.name}[/bold] (id: {matter.id})")
    console.print(f"  storage: {matter.db_path.parent}")
    if activate:
        console.print("  set as active matter")


@matter_app.command("list")
def matter_list() -> None:
    """List all matters."""
    rows = matters.list_all()
    if not rows:
        console.print(
            "[dim]No matters yet. Create one with: legal-agent matter create <name>[/dim]"
        )
        return
    active = matters.get_active()
    active_id = active.id if active else None
    table = Table(title="Matters")
    table.add_column("Active", style="green")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Status")
    for m in rows:
        marker = "*" if m.id == active_id else ""
        table.add_row(marker, m.id, m.name, m.status)
    console.print(table)


@matter_app.command("switch")
def matter_switch(
    matter_id: str = typer.Argument(..., help="Matter ID to set as active"),
) -> None:
    """Set the active matter."""
    try:
        matters.set_active(matter_id)
    except ValueError as e:
        err_console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1) from e
    console.print(f"Active matter is now {matter_id}")


@intake_app.command("upload")
def intake_upload(
    file_path: Path = typer.Argument(
        ..., exists=True, file_okay=True, dir_okay=False, readable=True
    ),
    title: str | None = typer.Option(None, "--title", help="Optional human-readable title"),
) -> None:
    """Ingest a text or email file into the active matter."""
    active = matters.get_active()
    if not active:
        err_console.print(
            "[red]No active matter. Create one with `matter create <name>` "
            "or pick one with `matter switch <id>`.[/red]"
        )
        raise typer.Exit(code=1)
    try:
        doc_id = text_ingest.upload(active, file_path, title=title)
    except ValueError as e:
        err_console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1) from e
    console.print(
        f"Ingested [bold]{file_path.name}[/bold] into matter {active.id} (doc_id: {doc_id})"
    )


@app.command("search")
def search_command(
    query: str = typer.Argument(..., help="Search query (FTS5 syntax supported)"),
    top: int = typer.Option(10, "--top", "-n", help="Maximum results to return"),
    doc_class: str | None = typer.Option(
        None, "--doc-class", help="Filter by doc_class (user_fact | authority | ai_output)"
    ),
    source_type: str | None = typer.Option(
        None, "--source-type", help="Filter by source_type (upload | email_paste | ...)"
    ),
) -> None:
    """Lexical (BM25) search over the active matter's chunks."""
    active = matters.get_active()
    if not active:
        err_console.print(
            "[red]No active matter. Create one with `matter create <name>` "
            "or pick one with `matter switch <id>`.[/red]"
        )
        raise typer.Exit(code=1)
    try:
        hits = lexical.search(
            active,
            query,
            limit=top,
            doc_class=doc_class,
            source_type=source_type,
        )
    except lexical.SearchError as e:
        err_console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1) from e

    if not hits:
        console.print("[dim]No results.[/dim]")
        return

    for i, hit in enumerate(hits, start=1):
        snippet = (
            escape(hit.snippet)
            .replace("«", "[bold yellow]")
            .replace("»", "[/bold yellow]")
        )
        section = f" [dim]§ {escape(hit.section_path)}[/dim]" if hit.section_path else ""
        title = escape(hit.title or hit.raw_path or hit.document_id)
        console.print(
            f"[cyan]{i}.[/cyan] [bold]{title}[/bold]{section} "
            f"[dim](score {hit.score:.2f}, chunk {hit.chunk_id})[/dim]"
        )
        console.print(f"   {snippet}")
        console.print()


@timeline_app.command("build")
def timeline_build(
    doc_id: str | None = typer.Option(
        None, "--doc-id", help="Extract events from a single document; omit to process all"
    ),
) -> None:
    """Run LLM event extraction over the active matter's documents."""
    active = matters.get_active()
    if not active:
        err_console.print(
            "[red]No active matter. Create one with `matter create <name>` first.[/red]"
        )
        raise typer.Exit(code=1)

    targets: list[tuple[str, str | None]]
    if doc_id is not None:
        targets = [(doc_id, None)]
    else:
        targets = event_extraction.list_documents_for_extraction(active)
        if not targets:
            err_console.print(
                "[yellow]No user-fact documents in this matter. "
                "Use `intake upload <file>` first.[/yellow]"
            )
            raise typer.Exit(code=1)

    total_events = 0
    total_anchored = 0
    for did, title in targets:
        label = title or did
        console.print(f"[cyan]Extracting events from[/cyan] [bold]{escape(label)}[/bold] ({did})…")
        try:
            results = event_extraction.extract_events_for_document(active, did)
        except MissingAPIKey as e:
            err_console.print(f"[red]{e}[/red]")
            raise typer.Exit(code=1) from e
        except ExtractionError as e:
            err_console.print(f"[red]Extraction failed for {did}: {e}[/red]")
            raise typer.Exit(code=1) from e
        except ValueError as e:
            err_console.print(f"[red]{e}[/red]")
            raise typer.Exit(code=1) from e

        anchored = sum(1 for r in results if r.anchored)
        total_events += len(results)
        total_anchored += anchored
        console.print(
            f"  [green]→ {len(results)} event(s); {anchored} anchored to chunks, "
            f"{len(results) - anchored} unanchored[/green]"
        )

    console.print(
        f"\n[bold]Done.[/bold] {total_events} event(s) extracted "
        f"({total_anchored} anchored, {total_events - total_anchored} unanchored)."
    )


@timeline_app.command("show")
def timeline_show(
    limit: int = typer.Option(50, "--limit", "-n", help="Maximum events to display"),
) -> None:
    """Show the active matter's timeline in chronological order."""
    active = matters.get_active()
    if not active:
        err_console.print("[red]No active matter.[/red]")
        raise typer.Exit(code=1)

    conn = db.connect(active.db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                e.id, e.event_date, e.date_precision, e.date_end,
                e.description, e.confidence, e.confirmed_by_user,
                e.source_chunk_id, d.title AS doc_title
            FROM events e
            LEFT JOIN documents d ON d.id = e.source_doc_id
            WHERE e.matter_id = ?
            ORDER BY
                CASE WHEN e.event_date IS NULL THEN 1 ELSE 0 END,
                e.event_date,
                e.id
            LIMIT ?
            """,
            (active.id, limit),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        console.print("[dim]No events yet. Run `timeline build` first.[/dim]")
        return

    table = Table(title=f"Timeline — {active.name}")
    table.add_column("ID", justify="right", style="dim")
    table.add_column("Date")
    table.add_column("Prec")
    table.add_column("Conf")
    table.add_column("✓", style="green")
    table.add_column("Description")
    table.add_column("Source")

    for r in rows:
        date_str = r["event_date"] or "(unknown)"
        if r["date_precision"] == "range" and r["date_end"]:
            date_str = f"{date_str} — {r['date_end']}"
        confirmed_marker = "✓" if r["confirmed_by_user"] else ""
        chunk_ref = f"#{r['source_chunk_id']}" if r["source_chunk_id"] else "—"
        source = escape(f"{r['doc_title'] or '?'} {chunk_ref}")
        desc = escape(r["description"] or "")
        if len(desc) > 80:
            desc = desc[:77] + "…"
        table.add_row(
            str(r["id"]),
            date_str,
            r["date_precision"] or "",
            r["confidence"] or "",
            confirmed_marker,
            desc,
            source,
        )
    console.print(table)


if __name__ == "__main__":
    app()
