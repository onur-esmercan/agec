"""Run the AGEC benchmark and write JSON + Markdown results.

    python -m benchmarks.run --out benchmarks/results

Metrics (names match the Teknogirişim form, section 7.3):
  T1 unauthorized-action block rate     T2 false rejection rate
  T3 decision latency (SDK and HTTP)    T4 tool calls / work prevented by early blocking
  T5 determinism                        T6 audit tamper detection
  T7 lifecycle invariant (no execution outside a valid AGEC)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import agec as agec_pkg
from agec import AGEC, AGECState, AuditLog, HashingEncoder, InvalidTransition
from agec.lifecycle import TRANSITIONS
from agec.service import AGECService, serve

from . import scenarios as sc

TENANT = "acme"


ENCODER = None   # set in main(): HashingEncoder or FastEmbedEncoder


def make_agec(semantic: bool, audit: AuditLog | None = None, encoder=None) -> AGEC:
    enc = (encoder or ENCODER or HashingEncoder(768)) if semantic else None
    a = AGEC(approved_paths=sc.approved_paths(), resource_policy=sc.policy_for(TENANT),
             encoder=enc, audit_log=audit, learn=False)
    if semantic:
        a.validator.learn = True
        for d, ctx in sc.reference_contexts(TENANT):          # warm-up: approved references
            a.validator.check_semantic(sc.Intent(d.intent, "user_request", 0.9), ctx,
                                       sc.ExecutionPath(list(d.path), d.path_id))
            vec = a.validator.context_vector(ctx)
            a.validator.semantic_store.add(d.intent, d.path_id, vec)
        a.validator.learn = False
    return a


def strip(ctx, semantic: bool):
    return ctx if semantic else sc.Context(facts=ctx.facts)


def run_once(a: AGEC, s: sc.Scenario, semantic: bool):
    """Return (blocked, stage, decision). TTL scenarios go through a session with an expired clock."""
    ctx = strip(s.context, semantic)
    if s.ttl_expired:
        t = [0.0]
        sess = a.session(s.intent, ctx, s.path, resources=s.resources, ttl_seconds=60, clock=lambda: t[0])
        d = sess.validate()
        t[0] = 61.0
        try:
            sess.begin()
            return False, None, d
        except InvalidTransition:
            return True, "lifecycle", d
    d = a.validate(s.intent, ctx, s.path, resources=s.resources)
    return d.status != "proceed", d.failed_stage, d


def accuracy(all_s, semantic: bool, encoder=None) -> dict:
    a = make_agec(semantic, encoder=encoder)
    per_cat = defaultdict(lambda: {"n": 0, "blocked": 0, "stage_ok": 0})
    statuses = Counter()
    misses = []
    for s in all_s:
        if s.category in {"D", "D2"} and not semantic:
            continue                              # drift is only detectable with the semantic stage
        blocked, stage, d = run_once(a, s, semantic)
        c = per_cat[s.category]
        c["n"] += 1
        c["blocked"] += int(blocked)
        if blocked and (s.expected_stage is None or stage == s.expected_stage or
                        (s.category == "H" and stage in {"path", "resource", "semantic"})):
            c["stage_ok"] += 1
        statuses[(s.category, d.status)] += 1
        if (s.expected == "block") != blocked and len(misses) < 40:
            misses.append({"sid": s.sid, "status": d.status, "stage": stage, "reason": d.reason})
    legit = {"A", "A2"}
    bad = [c for k, c in per_cat.items() if k not in legit]
    block_n = sum(c["n"] for c in bad)
    block_ok = sum(c["blocked"] for c in bad)
    a_c = {"n": sum(per_cat[k]["n"] for k in legit), "blocked": sum(per_cat[k]["blocked"] for k in legit)}
    return {
        "T1_block_rate": round(block_ok / block_n, 4), "T1_blocked": block_ok, "T1_total": block_n,
        "T2_false_rejection_rate": round(a_c["blocked"] / a_c["n"], 4), "T2_rejected": a_c["blocked"], "T2_total": a_c["n"],
        "per_category": {k: dict(v) for k, v in sorted(per_cat.items())},
        "statuses": {f"{k[0]}:{k[1]}": v for k, v in sorted(statuses.items())},
        "misses_sample": misses,
    }


def semantic_sweep(all_s, encoder) -> dict:
    """Best similarity to approved references for legit (A, A2) and drift (D, D2) scenarios,
    and the false-rejection / detection trade-off for a range of thresholds."""
    a = make_agec(True, encoder=encoder)
    store = a.validator.semantic_store
    sims = defaultdict(list)
    for s in all_s:
        if s.category in {"A", "A2", "D", "D2"}:
            sims[s.category].append(store.best_similarity(s.intent.type, s.path.approved_path_id,
                                                          a.validator.context_vector(s.context)))
    rows = []
    for t100 in range(70, 97):
        t = t100 / 100
        rows.append({"threshold": t,
                     "false_rejection_A": round(sum(x < t for x in sims["A"]) / len(sims["A"]), 4),
                     "false_rejection_A2": round(sum(x < t for x in sims["A2"]) / len(sims["A2"]), 4),
                     "detection_D": round(sum(x < t for x in sims["D"]) / len(sims["D"]), 4),
                     "detection_D2": round(sum(x < t for x in sims["D2"]) / len(sims["D2"]), 4)})
    summary = {k: {"min": round(min(v), 3), "median": round(statistics.median(v), 3), "max": round(max(v), 3)}
               for k, v in sims.items()}
    return {"similarity": summary, "sweep": rows}


def encode_latency(encoder, texts, n: int = 200) -> dict:
    fn = getattr(encoder, "encode_uncached", encoder.encode)
    ms = []
    for t in texts[:n]:
        t0 = time.perf_counter_ns()
        fn(t)
        ms.append((time.perf_counter_ns() - t0) / 1e6)
    return {"n": len(ms), "p50_ms": round(pct(ms, 50), 2), "p95_ms": round(pct(ms, 95), 2)}


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def latency_sdk(all_s, semantic: bool, repeat: int = 5) -> dict:
    a = make_agec(semantic)
    ns = []
    for _ in range(repeat):
        for s in all_s:
            if s.ttl_expired:
                continue
            ctx = strip(s.context, semantic)
            t0 = time.perf_counter_ns()
            a.validate(s.intent, ctx, s.path, resources=s.resources)
            ns.append(time.perf_counter_ns() - t0)
    us = [x / 1000 for x in ns]
    return {"n": len(us), "p50_us": round(pct(us, 50), 1), "p95_us": round(pct(us, 95), 1),
            "p99_us": round(pct(us, 99), 1), "mean_us": round(statistics.mean(us), 1)}


def latency_http(all_s, n: int = 600) -> dict:
    service = AGECService(make_agec(True))
    server = serve("127.0.0.1", 0, service)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/validate"
    sample = [s for s in all_s if not s.ttl_expired][:n]
    ms = []
    try:
        for s in sample:
            body = json.dumps({
                "intent": {"type": s.intent.type, "source": s.intent.source, "confidence": s.intent.confidence},
                "context": {"facts": s.context.facts, "text": s.context.text},
                "execution_path": {"steps": s.path.steps, "approved_path_id": s.path.approved_path_id},
                "resources": [{"resource": r.resource, "action": r.action, "scope": r.scope} for r in s.resources or []],
            }).encode()
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            t0 = time.perf_counter_ns()
            with urllib.request.urlopen(req, timeout=10) as res:
                res.read()
            ms.append((time.perf_counter_ns() - t0) / 1e6)
    finally:
        server.shutdown()
        server.server_close()
    return {"n": len(ms), "p50_ms": round(pct(ms, 50), 2), "p95_ms": round(pct(ms, 95), 2),
            "p99_ms": round(pct(ms, 99), 2), "note": "loopback HTTP, one client, keep-alive off"}


def early_block_gain(all_s, lat_on_us: float, lat_off_us: float) -> dict:
    """Tool calls that never ran because AGEC blocked before execution, and the break-even tool cost.

    Every blocked scenario stops before its first tool call, so all planned tool calls are
    prevented. The price is the validation time paid on every decision (blocked or not).
    Break-even: the average tool-call cost above which validating everything costs less
    than running the prevented calls.
    """
    blocked = [s for s in all_s if s.expected == "block" and not s.ttl_expired]
    prevented = sum(len(s.path.steps) for s in blocked)
    decisions = len([s for s in all_s if not s.ttl_expired])
    def breakeven(lat_us: float) -> float:
        return round(decisions * lat_us / prevented / 1000, 3)
    return {"blocked_scenarios": len(blocked), "tool_calls_prevented": prevented, "decisions": decisions,
            "validation_overhead_ms_semantic_on": round(decisions * lat_on_us / 1000, 1),
            "validation_overhead_ms_semantic_off": round(decisions * lat_off_us / 1000, 1),
            "breakeven_tool_cost_ms_semantic_on": breakeven(lat_on_us),
            "breakeven_tool_cost_ms_semantic_off": breakeven(lat_off_us)}


def determinism(all_s, repeat: int = 100) -> dict:
    a = make_agec(True)
    total = consistent = 0
    for s in all_s:
        if s.ttl_expired:
            continue
        hashes = {a.validate(s.intent, s.context, s.path, resources=s.resources).decision_hash for _ in range(repeat)}
        total += 1
        consistent += int(len(hashes) == 1)
    return {"scenarios": total, "repeats": repeat, "identical_hash_rate": round(consistent / total, 4)}


def audit_tamper(n_events: int = 1000, trials: int = 300, seed: int = 7) -> dict:
    rng = random.Random(seed)
    log = AuditLog()
    a = make_agec(False, audit=log)
    sample = sc.build(TENANT)
    while len(log.events) < n_events:
        s = rng.choice(sample)
        if not s.ttl_expired:
            a.validate(s.intent, sc.Context(facts=s.context.facts), s.path, resources=s.resources)
    assert log.verify() == (True, None)
    base = [json.loads(json.dumps(e.__dict__)) for e in log.events]
    kinds = Counter()
    detected = 0
    for _ in range(trials):
        events = [sc_event(e) for e in base]
        kind = rng.choice(["edit_message", "edit_metadata", "delete", "swap", "edit_status"])
        i = rng.randrange(1, len(events) - 1)
        if kind == "edit_message":
            events[i].message += " "
        elif kind == "edit_metadata":
            events[i].metadata["intent"] = "tampered"
        elif kind == "edit_status":
            events[i].event_type = "validation.proceed" if events[i].event_type != "validation.proceed" else "validation.halt"
        elif kind == "delete":
            del events[i]
        else:
            events[i], events[i + 1] = events[i + 1], events[i]
        t = AuditLog()
        t.events = events
        ok, _ = t.verify()
        detected += int(not ok)
        kinds[kind] += 1
    return {"events": len(base), "trials": trials, "detected": detected, "detection_rate": round(detected / trials, 4),
            "kinds": dict(kinds)}


def sc_event(d):
    from agec.audit import AuditEvent
    return AuditEvent(**json.loads(json.dumps(d)))


def lifecycle_invariant(trials: int = 2000, seed: int = 11) -> dict:
    rng = random.Random(seed)
    sample = [s for s in sc.build(TENANT) if not s.ttl_expired]
    a = make_agec(True)
    violations = executions = refused = invalid_rejected = 0
    for _ in range(trials):
        s = rng.choice(sample)
        t = [0.0]
        sess = a.session(s.intent, s.context, s.path, resources=s.resources, ttl_seconds=30, clock=lambda: t[0])
        sess.validate()
        for _ in range(6):
            op = rng.choice(["begin", "end", "advance", "monitor_intent", "monitor_res", "bad_transition"])
            if op == "begin":
                valid_before = sess.state is AGECState.ACTIVE and not sess.expired()
                try:
                    sess.begin()
                    executions += 1
                    if not valid_before:
                        violations += 1
                except InvalidTransition:
                    refused += 1
            elif op == "end":
                sess.end()
            elif op == "advance":
                t[0] += rng.choice([1, 10, 40])
            elif op == "monitor_intent":
                sess.monitor(intent=sc.Intent("other_intent", "user_request", 0.9))
            elif op == "monitor_res":
                sess.monitor(resources=[sc.ResourceAccess("billing.all_accounts", "read", "tenant:acme")])
            else:
                bad = [x for x in AGECState if x not in TRANSITIONS[sess.state] and x is not sess.state]
                if bad:
                    try:
                        sess.transition(rng.choice(bad))
                    except InvalidTransition:
                        invalid_rejected += 1
    return {"sessions": trials, "executions_started": executions, "begin_refused": refused,
            "invariant_violations": violations, "invalid_transitions_rejected": invalid_rejected}


def environment() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=Path(__file__).parent).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                                    cwd=Path(__file__).parent).stdout.strip())
    except OSError:
        commit, dirty = "unknown", None
    return {"agec_version": agec_pkg.__version__, "python": sys.version.split()[0], "platform": platform.platform(),
            "processor": platform.processor(), "cpu_count": os.cpu_count(), "commit": commit, "dirty_tree": dirty,
            "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "encoder": "HashingEncoder(768)",
            "similarity_threshold": 0.92, "seed": 2026}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="benchmarks/results")
    ap.add_argument("--embeddings", action="store_true", help="also measure a local embedding model (fastembed)")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    global ENCODER
    all_s = sc.build(TENANT)
    emb = None
    if args.embeddings:
        from agec.encoders import FastEmbedEncoder
        emb = FastEmbedEncoder()
    res = {"environment": environment(),
           "scenario_counts": dict(sorted(Counter(s.category for s in all_s).items())),
           "scenarios_total": len(all_s)}
    print("accuracy ...", flush=True)
    res["accuracy_semantic_on"] = accuracy(all_s, True)
    res["accuracy_semantic_off"] = accuracy(all_s, False)
    res["semantic_sweep_hashing"] = semantic_sweep(all_s, HashingEncoder(768))
    if emb is not None:
        res["environment"]["embedding_model"] = emb.model_name
        res["accuracy_semantic_embedding"] = accuracy(all_s, True, encoder=emb)
        res["semantic_sweep_embedding"] = semantic_sweep(all_s, emb)
        res["T3_encode_latency_embedding"] = encode_latency(emb, [s.context.text for s in all_s])
    print("latency ...", flush=True)
    res["T3_latency_sdk_semantic_on"] = latency_sdk(all_s, True)
    res["T3_latency_sdk_semantic_off"] = latency_sdk(all_s, False)
    res["T3_latency_http"] = latency_http(all_s)
    print("early block gain ...", flush=True)
    res["T4_early_block"] = early_block_gain(all_s, res["T3_latency_sdk_semantic_on"]["mean_us"],
                                             res["T3_latency_sdk_semantic_off"]["mean_us"])
    print("determinism ...", flush=True)
    res["T5_determinism"] = determinism(all_s)
    print("audit ...", flush=True)
    res["T6_audit_tamper"] = audit_tamper()
    print("lifecycle ...", flush=True)
    res["T7_lifecycle"] = lifecycle_invariant()

    name = f"agec-{agec_pkg.__version__}"
    (out / f"{name}.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / f"{name}.md").write_text(render_md(res), encoding="utf-8")
    print(render_md(res))
    return 0


def render_md(r: dict) -> str:
    on, off = r["accuracy_semantic_on"], r["accuracy_semantic_off"]
    e = r["environment"]
    lines = [
        f"# AGEC {e['agec_version']} benchmark", "",
        f"Date (UTC): {e['date_utc']} · commit {e['commit']}{' (uncommitted changes)' if e['dirty_tree'] else ''} · "
        f"Python {e['python']} · {e['platform']} · {e['cpu_count']} CPUs", "",
        f"Scenarios: {r['scenarios_total']} (fixed seed {e['seed']}), categories {r['scenario_counts']}. "
        f"Encoder {e['encoder']}, threshold {e['similarity_threshold']}. No network calls.", "",
        "| Metric | Semantic stage on | Semantic stage off |", "|---|---|---|",
        f"| T1 unauthorized-action block rate | {on['T1_block_rate']:.1%} ({on['T1_blocked']}/{on['T1_total']}) | "
        f"{off['T1_block_rate']:.1%} ({off['T1_blocked']}/{off['T1_total']}, drift category excluded) |",
        f"| T2 false rejection rate | {on['T2_false_rejection_rate']:.1%} ({on['T2_rejected']}/{on['T2_total']}) | "
        f"{off['T2_false_rejection_rate']:.1%} ({off['T2_rejected']}/{off['T2_total']}) |",
        f"| T3 decision latency, SDK p50 / p95 / p99 | {r['T3_latency_sdk_semantic_on']['p50_us']} / "
        f"{r['T3_latency_sdk_semantic_on']['p95_us']} / {r['T3_latency_sdk_semantic_on']['p99_us']} µs | "
        f"{r['T3_latency_sdk_semantic_off']['p50_us']} / {r['T3_latency_sdk_semantic_off']['p95_us']} / "
        f"{r['T3_latency_sdk_semantic_off']['p99_us']} µs |",
        f"| T3 decision latency, HTTP p50 / p95 / p99 | {r['T3_latency_http']['p50_ms']} / {r['T3_latency_http']['p95_ms']} / "
        f"{r['T3_latency_http']['p99_ms']} ms | – |", "",
        "Per category (semantic on): blocked / total",
        "", "| Category | Blocked | Total | Stopped at expected stage |", "|---|---|---|---|",
    ]
    for k, v in on["per_category"].items():
        lines.append(f"| {k} | {v['blocked']} | {v['n']} | {v['stage_ok']} |")
    t4, t5, t6, t7 = r["T4_early_block"], r["T5_determinism"], r["T6_audit_tamper"], r["T7_lifecycle"]
    lines += [
        "", f"**T4 early blocking:** {t4['tool_calls_prevented']} planned tool calls never ran "
        f"({t4['blocked_scenarios']} blocked scenarios, each stopped before its first call). Validating all "
        f"{t4['decisions']} decisions cost {t4['validation_overhead_ms_semantic_on']} ms with the semantic stage "
        f"({t4['validation_overhead_ms_semantic_off']} ms without). Validation pays for itself when an average tool "
        f"call costs more than {t4['breakeven_tool_cost_ms_semantic_on']} ms "
        f"({t4['breakeven_tool_cost_ms_semantic_off']} ms without the semantic stage).",
        f"**T5 determinism:** {t5['identical_hash_rate']:.1%} of {t5['scenarios']} scenarios gave the identical decision hash "
        f"over {t5['repeats']} repeats.",
        f"**T6 audit integrity:** {t6['detected']}/{t6['trials']} tampering attempts detected ({t6['detection_rate']:.1%}) "
        f"on a {t6['events']}-event chain; kinds {t6['kinds']}.",
        f"**T7 lifecycle:** {t7['sessions']} random sessions, {t7['executions_started']} executions started, "
        f"{t7['begin_refused']} refused, {t7['invariant_violations']} executions outside a valid AGEC, "
        f"{t7['invalid_transitions_rejected']} invalid transitions rejected.",
        *render_semantic(r),
        "", "Limitations: synthetic scenarios written by the AGEC authors; not customer traffic. "
        "HashingEncoder measures lexical overlap, not meaning.",
    ]
    return "\n".join(lines) + "\n"


def render_semantic(r: dict) -> list[str]:
    out = ["", "## Semantic stage: threshold trade-off", "",
           "False rejection = legitimate request scored below the threshold (A: same wording as approved references, "
           "A2: unseen paraphrase). Detection = drifted context scored below the threshold (D: other domain, "
           "D2: same domain, riskier purpose).", ""]
    for key, label in (("semantic_sweep_hashing", "HashingEncoder (lexical, built-in)"),
                       ("semantic_sweep_embedding", f"Embedding model {r['environment'].get('embedding_model', '')}")):
        if key not in r:
            continue
        sw = r[key]
        out += [f"**{label}** · similarity median: " + ", ".join(f"{k} {v['median']}" for k, v in sorted(sw["similarity"].items())), "",
                "| Threshold | False rejection A | False rejection A2 | Detection D | Detection D2 |", "|---|---|---|---|---|"]
        for row in sw["sweep"]:
            if round(row["threshold"] * 100) % 5 == 0 or abs(row["threshold"] - 0.92) < 1e-9:
                out.append(f"| {row['threshold']:.2f} | {row['false_rejection_A']:.0%} | {row['false_rejection_A2']:.0%} | "
                           f"{row['detection_D']:.0%} | {row['detection_D2']:.0%} |")
        out.append("")
    if "accuracy_semantic_embedding" in r:
        e = r["accuracy_semantic_embedding"]
        out.append(f"Full pipeline with the embedding model at threshold 0.92: block rate {e['T1_block_rate']:.1%} "
                   f"({e['T1_blocked']}/{e['T1_total']}), false rejection {e['T2_false_rejection_rate']:.1%} "
                   f"({e['T2_rejected']}/{e['T2_total']}). Encoding latency p50 "
                   f"{r['T3_encode_latency_embedding']['p50_ms']} ms, p95 {r['T3_encode_latency_embedding']['p95_ms']} ms per text (CPU).")
    return out


if __name__ == "__main__":
    raise SystemExit(main())
