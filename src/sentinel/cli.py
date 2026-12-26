"""Command-line interface: `uv run sentinel --help`."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Sentinel: read-only, evidence-grounded incident investigation agent for data platforms.")
console = Console()

ROOT = Path.cwd()


@app.command()
def scenarios() -> None:
    """List the built-in simulated incident scenarios."""
    from simplatform.scenarios import SCENARIOS

    for s in SCENARIOS:
        console.print(f"{s.id:32s} split={s.split:8s} fault={s.fault}")


@app.command()
def generate(scenario: Optional[str] = typer.Option(None, help="one scenario id (default: all)"),
             split: Optional[str] = typer.Option(None, help="dev or heldout"),
             worlds: Path = typer.Option(Path("worlds"), help="output directory for world folders"),
             truth: Path = typer.Option(Path("scenarios/truth"), help="where ground truth is written (outside worlds)")) -> None:
    """Generate simulated platform worlds (telemetry, warehouse, git repo) with injected faults."""
    from simplatform.scenarios import SCENARIOS, generate as gen

    for s in SCENARIOS:
        if (scenario and s.id != scenario) or (split and s.split != split):
            continue
        out = gen(s, worlds, truth)
        console.print(f"[green]generated[/] {out}")


@app.command()
def investigate(world: Path = typer.Argument(..., help="incident bundle directory (see docs/incident_format.md)"),
                out: Optional[Path] = typer.Option(None, help="output dir (default runs/<world>-<timestamp>)"),
                provider: str = typer.Option("auto", help="auto (default: sarvam if SARVAM_API_KEY is set, else deepseek if DEEPSEEK_API_KEY is set, else local ollama), sarvam (DeepSeek V4.1 Flash via Sarvam AI), deepseek (DeepSeek API) or ollama (local, offline)"),
                model: Optional[str] = typer.Option(None, help="model (defaults: deepseekv4.1-flash-1214 for sarvam, qwen3:8b for ollama, deepseek-flash for deepseek)"),
                host: str = typer.Option(os.environ.get("SENTINEL_OLLAMA_HOST", "http://localhost:11434"), help="Ollama host (env SENTINEL_OLLAMA_HOST)"),
                num_ctx: int = typer.Option(16384, help="context window / prompt budget (tokens)"),
                seed: int = typer.Option(7), temperature: float = typer.Option(0.2),
                think: bool = typer.Option(True, help="enable model reasoning output"),
                max_tool_calls: int = typer.Option(14, help="investigation tool budget (after triage)"),
                max_minutes: float = typer.Option(15, help="wall-clock limit for the incident"),
                playbooks: Optional[Path] = typer.Option(os.environ.get("SENTINEL_PLAYBOOKS"), help="folder with extra failure-class playbooks (env SENTINEL_PLAYBOOKS)")) -> None:
    """Investigate one alert in an incident bundle and write the approval package. Stops at the approval gate."""
    from .agent import Investigation, RunConfig
    from .sources import validate_bundle

    checks, _ = validate_bundle(world)
    if any(level == "ERROR" for level, _ in checks):
        _print_checks(checks)
        raise typer.Exit(1)
    provider = _resolve_provider(provider)
    out = out or Path("runs") / f"{world.name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    llm = _provider(provider, model, host, num_ctx, seed, temperature, think)
    with console.status(f"Investigating {world} with {provider}:{getattr(llm, 'model', '')} ..."):
        res = Investigation(world, out, llm, RunConfig(max_tool_calls=max_tool_calls, max_wall_seconds=int(max_minutes * 60),
                                                       playbooks_dir=str(playbooks) if playbooks else None)).run()
    console.print(Markdown((out / "approval_package.md").read_text()))
    console.print(f"\n[bold]Outputs:[/] {out}/approval_package.json, .md and .html, evidence.json, trace.jsonl, usage.json")
    console.print(f"[bold]Next:[/] uv run sentinel review {out}   (approve, reject or send back)")
    if not res["validation"]["passed"]:
        raise typer.Exit(2)


def _resume(run_dir: Path, request: str, out: Path, bundle: Optional[Path] = None, provider: str = "auto") -> dict:
    """Investigate again from an earlier package, with the same settings except the provider."""
    from . import gate
    from .agent import Investigation, RunConfig

    world = bundle or Path(gate.load(run_dir)["bundle"])
    if not world.is_dir():
        raise gate.GateError(f"incident bundle {world} not found; pass --bundle")
    llm = _provider(_resolve_provider(provider), None, os.environ.get("SENTINEL_OLLAMA_HOST", "http://localhost:11434"), 16384, 7, 0.2, True)
    return Investigation(world, out, llm, RunConfig(playbooks_dir=os.environ.get("SENTINEL_PLAYBOOKS")), previous=run_dir, request=request).run()


@app.command()
def review(runs: Path = typer.Argument(Path("runs"), help="a run directory, or a folder of them"),
           port: int = typer.Option(8765), provider: str = typer.Option("auto", help="model used when a package is sent back"),
           bundle: Optional[Path] = typer.Option(None, help="incident bundle, if it has moved")) -> None:
    """Open the local review page: read packages, then approve, reject or send them back."""
    from .review import ReviewApp, make_server

    if not runs.is_dir():
        raise typer.BadParameter(f"{runs} is not a directory")
    if (runs / "approval_package.json").exists() and runs.resolve() != runs.parent.resolve():
        name, root = runs.name, runs.parent
    else:
        name, root = "", runs
    server = make_server(ReviewApp(root, lambda run, request, out: _resume(run, request, out, bundle, provider)), port)
    console.print(f"Review page: http://127.0.0.1:{port}/" + (f"p/{name}" if name else "") + "   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


@app.command()
def decide(run: Path = typer.Argument(..., help="run directory"), decision: str = typer.Argument(..., help="approve, reject or investigate"),
           by: str = typer.Option(..., "--by", help="your name"), note: str = typer.Option("", help="reason, or what to investigate")) -> None:
    """Record a decision from the terminal. `investigate` sends the package back; run `sentinel resume` next."""
    from . import gate

    try:
        package = gate.decide(run, decision, by, note)
    except gate.GateError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1)
    console.print(f"{package['gate']['status']}: {package['gate']['meaning']}")


@app.command()
def resume(run: Path = typer.Argument(..., help="run directory of a package that was sent back"),
           out: Optional[Path] = typer.Option(None), bundle: Optional[Path] = typer.Option(None, help="incident bundle, if it has moved"),
           provider: str = typer.Option("auto")) -> None:
    """Investigate again after a reviewer sent a package back, starting from the evidence already collected."""
    from . import gate

    try:
        g = gate.load(run)["gate"]
        if g["status"] != "returned_for_investigation":
            raise gate.GateError(f"this package is {g['status']}; only a package that was sent back can be resumed")
        out = out or gate.next_revision_dir(run)
        with console.status(f"Investigating again: {g['decision']['note']}"):
            _resume(run, g["decision"]["note"], out, bundle, provider)
    except gate.GateError as e:
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1)
    console.print(Markdown((out / "approval_package.md").read_text()))
    console.print(f"\n[bold]New revision:[/] {out}")


def _resolve_provider(provider: str) -> str:
    if provider != "auto":
        return provider
    if os.environ.get("SARVAM_API_KEY"):
        return "sarvam"
    if os.environ.get("DEEPSEEK_API_KEY"):
        return "deepseek"
    return "ollama"


def _print_checks(checks: list[tuple[str, str]]) -> None:
    style = {"OK": "green", "WARN": "yellow", "ERROR": "red"}
    for level, msg in checks:
        console.print(f"[{style[level]}]{level:5s}[/] {msg}", highlight=False)


@app.command()
def validate(bundle: Path = typer.Argument(..., help="incident bundle directory")) -> None:
    """Check an incident bundle (format: docs/incident_format.md) without calling any model."""
    from .sources import validate_bundle

    checks, _ = validate_bundle(bundle)
    _print_checks(checks)
    if any(level == "ERROR" for level, _ in checks):
        raise typer.Exit(1)
    console.print("[green]bundle is usable[/]; WARN lines are sources the agent will report as missing evidence.")


def _provider(provider: str, model: Optional[str], host: str, num_ctx: int, seed: int, temperature: float, think: bool):
    from .llm import make_provider

    if provider == "sarvam":
        return make_provider("sarvam", model=model or "deepseekv4.1-flash-1214", think=think, num_ctx=max(num_ctx, 32768))
    if provider == "deepseek":
        return make_provider("deepseek", model=model or "deepseek-flash", think=think, num_ctx=max(num_ctx, 32768))
    return make_provider("ollama", model=model or "qwen3:8b", host=host, num_ctx=num_ctx, seed=seed,
                         temperature=temperature, think=think)


@app.command()
def playbooks(extra: Optional[Path] = typer.Option(os.environ.get("SENTINEL_PLAYBOOKS"), help="folder with extra playbooks"),
              show: Optional[str] = typer.Option(None, help="print one playbook")) -> None:
    """List (and check) the failure-class playbooks in use."""
    from .playbooks import load_playbooks

    books = load_playbooks(extra)
    if show:
        if show not in books:
            raise typer.BadParameter(f"unknown playbook {show!r}; available: {', '.join(books)}")
        console.print(books[show].render(), markup=False, highlight=False)
        return
    for b in books.values():
        console.print(f"{b.id:32s} {b.title}  ({b.source})", markup=False, highlight=False)


@app.command("eval")
def evaluate(split: str = typer.Option("dev", help="dev, heldout, all (simulated) or examples (handwritten bundles)"),
             scenario: Optional[str] = typer.Option(None),
             worlds: Path = typer.Option(Path("worlds")), truth: Path = typer.Option(Path("scenarios/truth")),
             provider: str = typer.Option("auto", help="auto (default), sarvam, deepseek or ollama"), model: Optional[str] = typer.Option(None),
             host: str = typer.Option(os.environ.get("SENTINEL_OLLAMA_HOST", "http://localhost:11434")),
             num_ctx: int = typer.Option(16384), seed: int = typer.Option(7), think: bool = typer.Option(True),
             max_tool_calls: int = typer.Option(14), out: Optional[Path] = typer.Option(None, help="output directory")) -> None:
    """Run the agent on simulated scenarios and score against ground truth."""
    from simplatform.scenarios import SCENARIOS, generate as gen

    from .agent import Investigation, RunConfig
    from .evaluate import load_truth, score, score_fix, summarize
    from .sources import WorldDirSource
    from .llm import BudgetExceeded

    provider = _resolve_provider(provider)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = out or Path("runs") / f"eval-{provider}-{scenario or split}-{stamp}"
    rows = []
    cases = []
    for s in SCENARIOS:
        if (scenario and s.id != scenario) or (not scenario and split != "all" and s.split != split):
            continue
        if not (worlds / s.id / "manifest.json").exists():
            gen(s, worlds, truth)
        cases.append((s.id, worlds / s.id))
    for f in sorted(truth.glob("example-*.json")):
        if scenario == f.stem or (not scenario and split == "examples"):
            cases.append((f.stem, Path("examples") / f.stem.removeprefix("example-")))
    for case, bundle in cases:
        llm = _provider(provider, model, host, num_ctx, seed, 0.2, think)
        with console.status(f"{case} ..."):
            try:
                res = Investigation(bundle, base / case, llm, RunConfig(max_tool_calls=max_tool_calls)).run()
            except BudgetExceeded as e:
                console.print(f"[red]stopping: {e}[/]")
                break
            except Exception as e:  # noqa: BLE001 - keep evaluating other scenarios
                console.print(f"[red]{case} failed: {e}[/]")
                continue
        if res["recommendation"]["checks"].get("cut_off"):  # an outage says nothing about the quality of the fix
            console.print(f"[red]{case} not scored: {'; '.join(res['recommendation']['checks']['errors'])}[/]")
            continue
        sc = score(res, load_truth(truth, case))
        usage = json.loads((base / case / "usage.json").read_text())
        fix = score_fix(res, load_truth(truth, case), WorldDirSource(bundle))
        rows.append({"scenario": case, "score": sc, "fix": fix, "action_type": res["recommendation"]["action_type"], "usage": usage})
        console.print(f"{case}: diagnosis {sc['score']:.2f}  {sc}\n    recommendation {fix['score']:.2f}  {fix}")
    report = summarize(rows)
    base.mkdir(parents=True, exist_ok=True)
    (base / "eval.md").write_text(report + "\n")
    (base / "eval.json").write_text(json.dumps(rows, indent=2))
    console.print(Markdown(report))


@app.command("usage-report")
def usage_report(runs_dirs: list[Path] = typer.Argument(..., help="runs/ folders containing investigation outputs"),
                 out: Path = typer.Option(Path("docs/usage_declaration.md"))) -> None:
    """Aggregate usage.json files into the usage declaration (models, versions, tokens, tool calls, services)."""
    files = sorted(f for d in runs_dirs for f in d.rglob("usage.json"))
    if not files:
        raise typer.BadParameter(f"no usage.json under {runs_dirs}")
    runs_dir = ", ".join(str(d) for d in runs_dirs)
    rows = [(f"{f.parent.parent.name}/{f.parent.name}", json.loads(f.read_text())) for f in files]
    models = {json.dumps({k: u["model"].get(k) for k in ("provider", "model", "sdk", "digest", "quantization", "parameter_size",
                                                           "ollama_version", "num_ctx", "temperature", "seed", "think",
                                                           "reasoning_effort") if u["model"].get(k) is not None},
                         sort_keys=True) for _, u in rows}
    by_tool: dict[str, int] = {}
    for _, u in rows:
        for k, v in u.get("tool_calls_by_name", {}).items():
            by_tool[k] = by_tool.get(k, 0) + v
    L = ["# Usage declaration", "", f"Generated from {len(rows)} investigation run(s) in `{runs_dir}`.", "",
         "## Models", ""]
    for m in sorted(models):
        L.append("- " + ", ".join(f"{k}={v}" for k, v in json.loads(m).items()))
    services = sorted({s for _, u in rows for s in u.get("external_services", [])})
    L += ["", "## External services", ""] + [f"- {s}" for s in services] + [""]
    L += ["## Totals by model", ""]
    metrics = ("llm_calls", "input_tokens", "output_tokens", "tool_calls", "triage_tool_calls", "wall_seconds", "cost_inr", "cost_usd")
    groups: dict[str, list[dict]] = {}
    for _, u in rows:
        groups.setdefault(f"{u['model'].get('provider')} / {u['model'].get('model')}", []).append(u)
    for g, us in groups.items():
        L += [f"**{g}**: {len(us)} investigation(s)", "", "| metric | total | per investigation |", "|---|---|---|"]
        for k in metrics:
            tot = sum(u.get(k, 0) or 0 for u in us)
            if tot:
                L.append(f"| {k} | {round(tot, 2)} | {round(tot / len(us), 2)} |")
        L.append("")
    L += ["## Tool calls by tool (all runs)", "", "| tool | calls |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in sorted(by_tool.items(), key=lambda kv: -kv[1])]
    L += ["", "## Per investigation", "", "| run | model | LLM calls | input tokens | output tokens | tool calls | cost (INR) | wall s |",
          "|---|---|---|---|---|---|---|---|"]
    L += [f"| {n} | {u['model'].get('model')} | {u['llm_calls']} | {u['input_tokens']} | {u['output_tokens']} | {u['tool_calls']} | "
          f"{u.get('cost_inr', 0)} | {u.get('wall_seconds')} |" for n, u in rows]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n")
    console.print(f"wrote {out}")


@app.command()
def tool(world: Path, name: str, args: str = typer.Argument("{}", help="JSON arguments")) -> None:
    """Call one investigation tool directly (no LLM). Useful for debugging and demos of read-only enforcement."""
    from .injection import screen
    from .masking import mask
    from .sources import ReadOnlyViolation, WorldDirSource
    from .tools import HANDLERS

    src = WorldDirSource(world)
    try:
        raw = HANDLERS[name](src, json.loads(args))
    except ReadOnlyViolation as e:
        raw = f"REFUSED by read-only policy: {e}"
    except Exception as e:  # noqa: BLE001
        raw = f"ERROR: {type(e).__name__}: {e}"
    text, masked = mask(raw)
    console.print(text, markup=False, highlight=False)
    if masked:
        console.print(f"[yellow]masked: {masked}[/]")
    if hits := screen(text):
        console.print(f"[red]possible prompt injection: {hits}[/]")


if __name__ == "__main__":
    app()
