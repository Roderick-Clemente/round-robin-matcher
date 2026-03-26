#!/usr/bin/env python3
"""
round-robin-matcher

Generates a round-robin schedule where:
- There is one round per game
- Each player plays each game exactly once
- Each player appears exactly once per round (one match per round)
- If the number of players is odd, one player per round gets a BYE
  (plays a stand-in opponent like a parent or coach)
- A make-up round is auto-generated so BYE players each get a real
  opponent for the game they missed

By default uses the circle method (deterministic). Use --offset to shift
pairings week-over-week, or --shuffle for random pairings.

Built for academic game tournaments but works for any round-robin event.

Usage:
  python scheduler.py --players 10
  python scheduler.py --names "Ada,Ben,Cleo,Dan"
  python scheduler.py --names-file roster.txt --games-file games.txt
  python scheduler.py --players 10 --offset 1    # week 2 pairings
  python scheduler.py --players 10 --offset 2    # week 3 pairings
  python scheduler.py --players 10 --shuffle     # random pairings
  python scheduler.py --players 10 --shuffle --seed 42
"""

from __future__ import annotations

import argparse
import random
from dataclasses import dataclass
from typing import List, Tuple


DEFAULT_PLAYERS = 6
DEFAULT_GAMES = [
    "Game 1",
    "Game 2",
    "Game 3",
    "Game 4",
    "Game 5",
]

BYE = "BYE"


@dataclass(frozen=True)
class Match:
    round_num: int
    game: str
    a: str
    b: str  # may be BYE


def parse_csv_list(s: str) -> List[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def read_lines(path: str) -> List[str]:
    with open(path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def load_config():
    """Load PLAYERS and GAMES from config.py if it exists."""
    try:
        import config
        players = getattr(config, "PLAYERS", [])
        games = getattr(config, "GAMES", [])
        return players or [], games or []
    except ImportError:
        return [], []


def circle_pairings(players: List[str], rounds: int, offset: int = 0) -> List[List[Tuple[str, str]]]:
    """
    Classic circle method for round-robin pairings.
    Players must be even count (add BYE phantom if needed).
    offset rotates the starting position — use to get fresh pairings
    each week without randomness (offset 0, 1, 2, ...).
    Opponents may repeat if rounds > N-1, which is fine for small groups.
    """
    n = len(players)
    if n % 2 != 0:
        raise ValueError("circle_pairings requires an even number of players")

    arr = players[:]
    fixed = arr[0]
    rot = arr[1:]

    # Apply offset: rotate the rotation ring by offset steps
    if offset > 0:
        offset = offset % (n - 1)
        rot = rot[offset:] + rot[:offset]

    all_rounds: List[List[Tuple[str, str]]] = []

    for _ in range(rounds):
        left = [fixed] + rot[: (n // 2 - 1)]
        right = rot[(n // 2 - 1):][::-1]
        pairs = list(zip(left, right))
        all_rounds.append(pairs)
        rot = [rot[-1]] + rot[:-1]

    return all_rounds


def generate_schedule(players: List[str], games: List[str], offset: int = 0) -> List[Match]:
    if not players or len(players) < 2:
        raise ValueError("Need at least 2 players.")
    if not games:
        raise ValueError("Need at least 1 game.")

    roster = players[:]
    if len(roster) % 2 == 1:
        roster.append(BYE)

    pair_rounds = circle_pairings(roster, rounds=len(games), offset=offset)

    schedule: List[Match] = []
    for r_idx, (game, pairs) in enumerate(zip(games, pair_rounds), start=1):
        for a, b in pairs:
            schedule.append(Match(round_num=r_idx, game=game, a=a, b=b))

    return schedule


def generate_makeup_round(schedule: List[Match], players: List[str], games: List[str]) -> List[Match]:
    """
    Make-up round: each player who had a BYE gets a real opponent for that game.
    Volunteer opponents drawn from players who had no BYE (cycling if needed).
    """
    bye_entries: List[Tuple[str, str]] = []
    for r in range(1, len(games) + 1):
        for m in [x for x in schedule if x.round_num == r]:
            if m.b == BYE:
                bye_entries.append((m.a, m.game))
            elif m.a == BYE:
                bye_entries.append((m.b, m.game))

    if not bye_entries:
        return []

    bye_names = [p for p, _ in bye_entries]
    non_bye = [p for p in players if p not in bye_names]
    volunteers = (non_bye * ((len(bye_entries) // len(non_bye)) + 1))[:len(bye_entries)]

    makeup_round = len(games) + 1
    return [
        Match(round_num=makeup_round, game=game, a=bye_player, b=volunteer)
        for (bye_player, game), volunteer in zip(bye_entries, volunteers)
    ]


def validate(schedule: List[Match], players: List[str], games: List[str]) -> None:
    player_set = set(players)

    for r in range(1, len(games) + 1):
        seen: set = set()
        for m in [x for x in schedule if x.round_num == r]:
            for p in (m.a, m.b):
                if p == BYE:
                    continue
                if p in seen:
                    raise ValueError(f"Player '{p}' appears more than once in round {r}.")
                seen.add(p)
        if seen != player_set:
            missing = player_set - seen
            raise ValueError(f"Round {r} missing players: {sorted(missing)}")

    played = {p: set() for p in players}
    for m in schedule:
        if m.a != BYE:
            played[m.a].add(m.game)
        if m.b != BYE:
            played[m.b].add(m.game)

    for p in players:
        if played[p] != set(games):
            missing = set(games) - played[p]
            raise ValueError(f"Player '{p}' missing games: {sorted(missing)}")


def validate_against(schedule: List[Match], makeup: List[Match], reference_file: str, games: List[str]) -> None:
    """
    Compare the organizer schedule section of the generated output against a reference file.
    Only compares up to (but not including) the PLAYER CARDS or NOTES section.
    """
    with open(reference_file, "r", encoding="utf-8") as f:
        ref_lines = f.read().splitlines()

    import io, sys
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    print_organizer_schedule(schedule, makeup, games)
    sys.stdout = old_stdout
    gen_lines = buf.getvalue().splitlines()

    # Trim both to just the organizer schedule section
    def trim_to_organizer(lines):
        out = []
        for line in lines:
            if line.strip() in ("PLAYER CARDS", "NOTES"):
                break
            out.append(line)
        # Strip trailing blank/separator lines
        while out and out[-1].strip() in ("", "=" * 50):
            out.pop()
        return out

    gen = trim_to_organizer(gen_lines)
    ref = trim_to_organizer(ref_lines)

    if gen == ref:
        print(f"  MATCH: generated schedule matches {reference_file}")
    else:
        print(f"  MISMATCH: generated schedule differs from {reference_file}")
        for i, (g, r) in enumerate(zip(gen, ref)):
            if g != r:
                print(f"    First diff at line {i + 1}:")
                print(f"    Generated : {g}")
                print(f"    Reference : {r}")
                break
        if len(gen) != len(ref):
            print(f"    Line count — generated: {len(gen)}, reference: {len(ref)}")


def print_organizer_schedule(schedule: List[Match], makeup: List[Match], games: List[str]) -> None:
    print("\n" + "=" * 50)
    print("ORGANIZER SCHEDULE")
    print("=" * 50)

    for r in range(1, len(games) + 1):
        game = games[r - 1]
        print(f"\nRound {r} - {game}")
        print("-" * (len(game) + 10))
        for m in [x for x in schedule if x.round_num == r]:
            if m.a == BYE:
                print(f"  {m.b} — BYE / parent")
            elif m.b == BYE:
                print(f"  {m.a} — BYE / parent")
            else:
                print(f"  {m.a} vs {m.b}")

    if makeup:
        makeup_header = f"Round {len(games) + 1} - Make-Up Round (Optional)"
        print(f"\n{makeup_header}")
        print("-" * len(makeup_header))
        print("  BYE kids play their missed game for real. Volunteer opponents play twice.")
        for m in makeup:
            print(f"  {m.a} vs {m.b} — {m.game}")

        all_players = {m.a for m in schedule if m.a != BYE} | {m.b for m in schedule if m.b != BYE}
        playing_makeup = {m.a for m in makeup} | {m.b for m in makeup}
        sitters = sorted(all_players - playing_makeup)
        if sitters:
            print(f"\n  Sits out Round {len(games) + 1} (or subs in): {', '.join(sitters)}")


def print_player_cards(schedule: List[Match], makeup: List[Match], players: List[str], games: List[str]) -> None:
    print("\n" + "=" * 50)
    print("PLAYER CARDS")
    print("=" * 50)

    for player in sorted(players):
        print(f"\n{player}")
        print("-" * len(player))
        for r in range(1, len(games) + 1):
            for m in [x for x in schedule if x.round_num == r]:
                if m.a == player:
                    opp = "BYE / parent" if m.b == BYE else m.b
                    print(f"  Round {r} - {m.game}: vs {opp}")
                elif m.b == player:
                    opp = "BYE / parent" if m.a == BYE else m.a
                    print(f"  Round {r} - {m.game}: vs {opp}")
        for m in makeup:
            if m.a == player:
                print(f"  Round {len(games) + 1} (make-up) - {m.game}: vs {m.b}")
            elif m.b == player:
                print(f"  Round {len(games) + 1} (make-up) - {m.game}: vs {m.a} *playing twice*")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Round-robin matcher: each player plays each game exactly once.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Pairing modes:
  default          Deterministic circle method. Same input = same schedule.
  --offset N       Shift pairings by N steps. Use to get fresh matchups
                   each week: --offset 0 (week 1), --offset 1 (week 2), etc.
                   Max unique offsets = number of players - 1.
  --shuffle        Random pairings. Add --seed N to reproduce.

Config file:
  Copy config.example.py to config.py and define PLAYERS and GAMES.
  config.py is gitignored. CLI flags always override config.
        """
    )

    names_group = ap.add_mutually_exclusive_group()
    names_group.add_argument("--names", help='Comma-separated player names: "Ada,Ben,Cleo"')
    names_group.add_argument("--names-file", help="Text file, one player name per line")
    names_group.add_argument("--players", type=int, help="Auto-generate Player 1..N (default: 6)")

    games_group = ap.add_mutually_exclusive_group()
    games_group.add_argument("--games", help='Comma-separated game names: "Chess,Checkers,Go"')
    games_group.add_argument("--games-file", help="Text file, one game name per line")

    pairing_group = ap.add_mutually_exclusive_group()
    pairing_group.add_argument("--offset", type=int, default=0,
                               help="Rotate pairings by N steps (deterministic fresh matchups per week)")
    pairing_group.add_argument("--shuffle", action="store_true", help="Randomly shuffle player order")

    ap.add_argument("--seed", type=int, help="Random seed for reproducible shuffles (use with --shuffle)")
    ap.add_argument("--no-player-cards", action="store_true", help="Suppress player cards output")
    ap.add_argument("--validate", metavar="FILE", help="Compare generated schedule against a reference file")

    args = ap.parse_args()

    config_players, config_games = load_config()

    # Resolve players
    if args.names:
        players = parse_csv_list(args.names)
    elif args.names_file:
        players = read_lines(args.names_file)
    elif args.players:
        if args.players < 2:
            raise SystemExit("Need at least 2 players.")
        players = [f"Player {i}" for i in range(1, args.players + 1)]
    elif config_players:
        players = config_players
    else:
        players = [f"Player {i}" for i in range(1, DEFAULT_PLAYERS + 1)]

    # Resolve games
    if args.games:
        games = parse_csv_list(args.games)
    elif args.games_file:
        games = read_lines(args.games_file)
    elif config_games:
        games = config_games
    else:
        games = DEFAULT_GAMES[:]

    # Pairing mode
    if args.shuffle:
        random.seed(args.seed)
        random.shuffle(players)
        offset = 0
    else:
        offset = args.offset

    # Warn if offset exceeds unique range
    n_even = len(players) if len(players) % 2 == 0 else len(players) + 1
    max_unique = n_even - 1
    if offset >= max_unique:
        print(f"  Note: offset {offset} wraps around (max unique offsets: {max_unique - 1}). Pairings will repeat.")

    schedule = generate_schedule(players=players, games=games, offset=offset)
    validate(schedule=schedule, players=players, games=games)
    makeup = generate_makeup_round(schedule=schedule, players=players, games=games)

    print_organizer_schedule(schedule=schedule, makeup=makeup, games=games)

    if not args.no_player_cards:
        print_player_cards(schedule=schedule, makeup=makeup, players=players, games=games)

    print("\n" + "=" * 50)
    print("NOTES")
    print("=" * 50)
    print(f"  Players : {len(players)}")
    print(f"  Games   : {len(games)}")
    if len(players) % 2 == 1:
        print("  Odd number of players: one player per round gets a BYE (plays a stand-in).")
        print("  Make-up round: BYE players each get a real opponent for their missed game.")
    if args.shuffle:
        if args.seed is not None:
            print(f"  Shuffle seed: {args.seed}  (reuse to reproduce this schedule)")
        else:
            print("  Player order shuffled randomly. Use --seed N to reproduce.")
    elif offset:
        print(f"  Offset: {offset}  (use --offset {offset + 1} for next week's fresh pairings)")
    else:
        print("  Deterministic circle method. Use --offset 1, 2, 3... for fresh weekly pairings.")
        print("  Or use --shuffle for random pairings.")

    if args.validate:
        print("\n" + "=" * 50)
        print("VALIDATION")
        print("=" * 50)
        validate_against(schedule=schedule, makeup=makeup, reference_file=args.validate, games=games)


if __name__ == "__main__":
    main()
