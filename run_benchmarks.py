import argparse
import json
import math
import os
import random
import shutil
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

import src.ai.search as search_mod
from src.ai.board import XiangqiBoard
from src.ai.eval import EvalWeights, evaluate_board
from src.ai.fen_uci import board_to_fen, uci_to_move
from src.ai.tournament import OPENING_BOOK_STATES, make_weighted_evaluator


def load_board_from_opening(entry: Optional[Dict[str, str]]) -> XiangqiBoard:
    if not entry:
        return XiangqiBoard()
    return XiangqiBoard(board_state=dict(entry), side_to_move="R")


def make_weights(overrides: Dict[str, float]) -> EvalWeights:
    base = EvalWeights()
    if not overrides:
        return base
    return replace(base, **overrides)


def build_engine(
    weights: Optional[EvalWeights] = None,
    use_tt: bool = True,
    use_quiescence: bool = True,
) -> search_mod.AlphaBetaEngine:
    eval_fn = make_weighted_evaluator(weights) if weights is not None else evaluate_board
    return search_mod.AlphaBetaEngine(
        use_tt=use_tt,
        use_quiescence=use_quiescence,
        eval_fn=eval_fn,
    )


def run_engine_search(
    engine: search_mod.AlphaBetaEngine,
    board: XiangqiBoard,
    depth: int,
    time_limit: Optional[float] = None,
    use_move_ordering: bool = True,
    clear_before: bool = False,
) -> Tuple[Any, int, int, float]:
    if clear_before:
        engine.clear_tables()

    original_order_moves = search_mod.order_moves
    if not use_move_ordering:
        search_mod.order_moves = lambda moves, *args, **kwargs: list(moves)

    try:
        t0 = time.perf_counter()
        res = engine.iterative_deepening_search(
            board,
            max_depth=depth,
            time_limit=time_limit,
        )
        elapsed = res.elapsed_time if getattr(res, "elapsed_time", 0.0) > 0 else (time.perf_counter() - t0)
        return res.best_move, int(res.nodes_searched), int(res.tt_hits), float(elapsed)
    finally:
        if not use_move_ordering:
            search_mod.order_moves = original_order_moves


def get_legal_moves_and_turn(board: XiangqiBoard) -> Tuple[List[Any], str]:
    moves = board.generate_legal_moves() if hasattr(board, "generate_legal_moves") else board.get_legal_moves()
    raw_side = getattr(board, "side_to_move", "R")
    side = "R" if str(raw_side).upper().startswith("R") else "B"
    return list(moves), side


def calc_score_pct(wins: int, draws: int, total: int) -> float:
    if total == 0:
        return 0.0
    return round(((wins + 0.5 * draws) / total) * 100.0, 1)


def calc_elo_diff(wins: int, draws: int, total: int, cap: float = 1200.0) -> str:
    if total == 0:
        return "0.0"
    s = (wins + 0.5 * draws) / total
    if s >= 1.0:
        return f"+{int(cap)}"
    if s <= 0.0:
        return f"-{int(cap)}"
    elo = -400.0 * math.log10((1.0 / s) - 1.0)
    sign = "+" if elo >= 0 else ""
    return f"{sign}{elo:.1f}"


class HeadlessFairyStockfish:
    def __init__(self, binary_path: str, depth: int, hash_mb: int = 64):
        self.depth = depth
        self.proc = subprocess.Popen(
            [binary_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._send("uci")
        self._wait_for("uciok")
        self._send("setoption name UCI_Variant value xiangqi")
        self._send("setoption name Threads value 1")
        self._send(f"setoption name Hash value {hash_mb}")
        self._send("isready")
        self._wait_for("readyok")

    def _send(self, cmd: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(cmd + "\n")
        self.proc.stdin.flush()

    def _wait_for(self, token: str) -> str:
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("Fairy-Stockfish exited unexpectedly")
            if token in line:
                return line.strip()

    def choose_move(self, board: XiangqiBoard, legal_moves: List[Any]) -> Any:
        fen = board_to_fen(board)
        self._send(f"position fen {fen}")
        self._send(f"go depth {self.depth}")
        line = self._wait_for("bestmove")
        uci_str = line.split()[1]
        if uci_str in ("(none)", "0000"):
            return None

        legal_map = {(m.from_rc, m.to_rc): m for m in legal_moves}
        for zero_idx in (False, True):
            mv = uci_to_move(board, uci_str, zero_indexed_ranks=zero_idx)
            if mv is not None and (mv.from_rc, mv.to_rc) in legal_map:
                return legal_map[(mv.from_rc, mv.to_rc)]
        raise ValueError(f"Could not map Fairy-Stockfish UCI move {uci_str} on FEN {fen}")

    def close(self) -> None:
        try:
            self._send("quit")
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()


def get_openings(requested: int) -> List[Dict[str, str]]:
    states = list(OPENING_BOOK_STATES)
    if not states:
        return [{}]
    count = min(requested, len(states))
    if requested > len(states):
        print(f"Note - OPENING_BOOK_STATES has {len(states)} unique openings so using all {count}")
    return states[:count]


# ==============================================================================
# EXPERIMENT 1 - SEARCH PRUNING AND CACHING BENCHMARK (TABLE 2)
# ==============================================================================

def run_experiment_1(openings: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    configs = [
        ("Alpha-Beta Only (Unordered)", False, False, False),
        ("Alpha-Beta + Move Ordering", True, False, False),
        ("Alpha-Beta + Ordering + TT", True, True, False),
        ("Full Search (+ Quiescence)", True, True, True),
    ]

    rows = []
    for label, use_ord, use_tt, use_q in configs:
        d2_nodes, d3_nodes, d3_hits, d3_times = [], [], [], []
        for entry in openings:
            b2 = load_board_from_opening(entry)
            e2 = build_engine(use_tt=use_tt, use_quiescence=use_q)
            _, n2, _, _ = run_engine_search(
                e2, b2, depth=2, use_move_ordering=use_ord, clear_before=True
            )
            d2_nodes.append(n2)

            b3 = load_board_from_opening(entry)
            e3 = build_engine(use_tt=use_tt, use_quiescence=use_q)
            _, n3, hits3, dt3 = run_engine_search(
                e3, b3, depth=3, use_move_ordering=use_ord, clear_before=True
            )
            d3_nodes.append(n3)
            d3_hits.append(hits3 if use_tt else 0)
            d3_times.append(dt3)

        row = {
            "config": label,
            "positions": len(openings),
            "d2_avg_nodes": round(sum(d2_nodes) / len(d2_nodes), 1),
            "d3_avg_nodes": round(sum(d3_nodes) / len(d3_nodes), 1),
            "d3_avg_tt_hits": round(sum(d3_hits) / len(d3_hits), 1),
            "d3_avg_time_s": round(sum(d3_times) / len(d3_times), 3),
        }
        rows.append(row)
        print(
            f"[Exp 1] {label} | D2={row['d2_avg_nodes']} | D3={row['d3_avg_nodes']} | "
            f"TT={row['d3_avg_tt_hits']} | Time={row['d3_avg_time_s']}s"
        )
    return rows


# ==============================================================================
# PARALLEL GAME WORKER FOR EXPERIMENTS 2 AND 3
# ==============================================================================

def _play_game_worker(job: Dict[str, Any]) -> Dict[str, Any]:
    board = load_board_from_opening(job["opening"])
    max_plies = job["max_plies"]
    rng = random.Random(job["seed"])
    sf_engines: List[HeadlessFairyStockfish] = []

    def make_player(spec: Dict[str, Any]):
        kind = spec["kind"]
        if kind == "random":
            return lambda b, legal: rng.choice(legal)
        if kind == "ai":
            weights = make_weights(spec.get("weight_overrides", {}))
            eng = build_engine(
                weights=weights,
                use_tt=True,
                use_quiescence=spec.get("use_quiescence", True),
            )
            depth = spec["depth"]
            tlim = spec.get("time_limit")
            return lambda b, legal: run_engine_search(eng, b, depth=depth, time_limit=tlim)[0]
        if kind == "fairy_sf":
            sf = HeadlessFairyStockfish(spec["binary"], depth=spec["depth"])
            sf_engines.append(sf)
            return lambda b, legal: sf.choose_move(b, legal)
        raise ValueError(f"Unknown player kind {kind}")

    try:
        red_fn = make_player(job["red_spec"])
        black_fn = make_player(job["black_spec"])

        seen_positions: Dict[str, int] = {}
        winner = "draw"
        plies = 0

        for ply in range(max_plies):
            pos_key = " ".join(board_to_fen(board).split()[:2])
            seen_positions[pos_key] = seen_positions.get(pos_key, 0) + 1
            if seen_positions[pos_key] >= 3:
                winner = "draw"
                break

            moves, side = get_legal_moves_and_turn(board)
            if not moves:
                winner = "B" if side == "R" else "R"
                break

            move = red_fn(board, moves) if side == "R" else black_fn(board, moves)
            if move is None:
                winner = "B" if side == "R" else "R"
                break

            board.make_move(move)
            plies = ply + 1

        return {
            "matchup": job["matchup"],
            "full_is_red": job["full_is_red"],
            "winner": winner,
            "plies": plies,
        }
    finally:
        for sf in sf_engines:
            sf.close()


def run_paired_series(
    matchups: List[Tuple[str, Dict[str, Any], Dict[str, Any]]],
    openings: List[Dict[str, str]],
    max_plies: int,
    workers: int,
) -> List[Dict[str, Any]]:
    jobs = []
    job_id = 0
    for name, full_spec, opp_spec in matchups:
        for opening in openings:
            jobs.append({
                "matchup": name,
                "opening": opening,
                "red_spec": full_spec,
                "black_spec": opp_spec,
                "full_is_red": True,
                "max_plies": max_plies,
                "seed": 1000 + job_id,
            })
            job_id += 1
            jobs.append({
                "matchup": name,
                "opening": opening,
                "red_spec": opp_spec,
                "black_spec": full_spec,
                "full_is_red": False,
                "max_plies": max_plies,
                "seed": 1000 + job_id,
            })
            job_id += 1

    tally = {name: {"W": 0, "D": 0, "L": 0, "plies": []} for name, _, _ in matchups}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_play_game_worker, j) for j in jobs]
        done_count = 0
        for fut in as_completed(futures):
            res = fut.result()
            done_count += 1
            rec = tally[res["matchup"]]
            rec["plies"].append(res["plies"])
            if res["winner"] == "draw":
                rec["D"] += 1
            elif (res["winner"] == "R") == res["full_is_red"]:
                rec["W"] += 1
            else:
                rec["L"] += 1
            if done_count % 10 == 0 or done_count == len(jobs):
                print(f"Completed {done_count}/{len(jobs)} games")

    rows = []
    for name, _, _ in matchups:
        rec = tally[name]
        w, d, l = rec["W"], rec["D"], rec["L"]
        total = w + d + l
        rows.append({
            "opponent": name,
            "games": total,
            "wdl": f"{w}-{d}-{l}",
            "score_pct": calc_score_pct(w, d, total),
            "elo_diff": calc_elo_diff(w, d, total),
            "avg_plies": round(sum(rec["plies"]) / max(1, len(rec["plies"])), 1),
        })
    return rows


def run_experiment_2(depth: int, time_limit: Optional[float], openings: List[Dict[str, str]], max_plies: int, workers: int):
    full_spec = {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {}}
    all_zero = {
        "dynamic_phase": 0.0,
        "pst": 0.0,
        "river_control": 0.0,
        "palace_infiltration": 0.0,
        "piece_activity": 0.0,
        "king_safety": 0.0,
    }
    matchups = [
        ("Random Move Baseline", full_spec, {"kind": "random"}),
        ("Material-Only Baseline", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": all_zero}),
        ("Without Quiescence Search", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": False, "weight_overrides": {}}),
        ("Without Piece-Square Tables", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {"pst": 0.0}}),
        ("Without Dynamic Phase Scaling", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {"dynamic_phase": 0.0}}),
        ("Without King Safety", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {"king_safety": 0.0}}),
        ("Without Mobility and Board Control", full_spec, {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {"piece_activity": 0.0, "river_control": 0.0, "palace_infiltration": 0.0}}),
    ]
    return run_paired_series(matchups, openings, max_plies, workers)


def run_experiment_3(sf_path: str, depth: int, time_limit: Optional[float], openings: List[Dict[str, str]], max_plies: int, workers: int):
    full_spec = {"kind": "ai", "depth": depth, "time_limit": time_limit, "use_quiescence": True, "weight_overrides": {}}
    matchups = [
        ("Fairy-Stockfish Depth 1", full_spec, {"kind": "fairy_sf", "binary": sf_path, "depth": 1}),
        ("Fairy-Stockfish Depth 2", full_spec, {"kind": "fairy_sf", "binary": sf_path, "depth": 2}),
        ("Fairy-Stockfish Depth 3", full_spec, {"kind": "fairy_sf", "binary": sf_path, "depth": 3}),
    ]
    return run_paired_series(matchups, openings, max_plies, workers)


def print_markdown_tables(results: Dict[str, Any], budget_label: str) -> None:
    if "table2" in results:
        print("\n### Table 2 - Search Pruning and Caching Efficiency\n")
        print("| Search Configuration | Depth 2 Avg Nodes | Depth 3 Avg Nodes | Depth 3 TT Hits | Avg Move Time at Depth 3 |")
        print("| --- | --- | --- | --- | --- |")
        for r in results["table2"]:
            print(f"| {r['config']} | {r['d2_avg_nodes']} | {r['d3_avg_nodes']} | {r['d3_avg_tt_hits']} | {r['d3_avg_time_s']} s |")

    if "table3" in results:
        print("\n### Table 3 - Internal Baseline and Ablation Tournament Results\n")
        print("| Opponent or Ablated Variant | Games Played | Full Agent W-D-L | Score Percentage | Estimated Elo Diff | Avg Plies |")
        print("| --- | --- | --- | --- | --- | --- |")
        for r in results["table3"]:
            print(f"| {r['opponent']} | {r['games']} | {r['wdl']} | {r['score_pct']}% | {r['elo_diff']} | {r['avg_plies']} |")

    if "table4" in results:
        print("\n### Table 4 - Automated UCI Benchmark Matches Against Fairy-Stockfish\n")
        print("| Fairy-Stockfish Tier | Our Agent Budget | Games Played | Our Agent W-D-L | Score Percentage | Estimated Elo Diff |")
        print("| --- | --- | --- | --- | --- | --- |")
        for r in results["table4"]:
            print(f"| {r['opponent']} | {budget_label} | {r['games']} | {r['wdl']} | {r['score_pct']}% | {r['elo_diff']} |")


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated Xiangqi AI report benchmark runner")
    parser.add_argument("--exp", choices=["1", "2", "3", "all"], default="all")
    parser.add_argument("--depth", type=int, default=2, help="Our agent search depth for Exp 2 and Exp 3")
    parser.add_argument("--time-limit", type=float, default=None, help="Optional per-move time limit in seconds")
    parser.add_argument("--openings", type=int, default=10, help="Max openings to use (2x games per matchup)")
    parser.add_argument("--max-plies", type=int, default=160)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 1))
    parser.add_argument("--sf-path", type=str, default=shutil.which("fairy-stockfish") or "/opt/homebrew/bin/fairy-stockfish")
    parser.add_argument("--out", type=str, default="benchmark_results.json")
    args = parser.parse_args()

    openings = get_openings(args.openings)
    budget_label = f"Depth {args.depth}" if args.time_limit is None else f"Depth {args.depth} ({args.time_limit}s)"
    results: Dict[str, Any] = {"budget": budget_label, "unique_openings": len(openings)}

    if args.exp in ("1", "all"):
        results["table2"] = run_experiment_1(openings)
    if args.exp in ("2", "all"):
        results["table3"] = run_experiment_2(args.depth, args.time_limit, openings, args.max_plies, args.workers)
    if args.exp in ("3", "all"):
        if not os.path.exists(args.sf_path):
            raise FileNotFoundError(f"Fairy-Stockfish binary not found at {args.sf_path}")
        results["table4"] = run_experiment_3(args.sf_path, args.depth, args.time_limit, openings, args.max_plies, args.workers)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    print_markdown_tables(results, budget_label)
    print(f"\nSaved raw logs to {args.out}")


if __name__ == "__main__":
    main()