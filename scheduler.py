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
import contextlib
import difflib
import io
import random
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple


DEFAULT_PLAYERS = 6
DEFAULT_GAMES = [
    "Game 1",
    "Game 2",
    "Game 3",
    "Game 4",
    "Game 5",
]

# A sentinel, not a string, so a player can be named "BYE".
BYE = None


@dataclass(frozen=True)
class Match:
    round_num: int
    game: str
    a: str
    b: Optional[str]  # None means BYE


def clean_names(items) -> List[str]:
    """Collapse stray whitespace so 'Ada  Smith ' and 'Ada Smith' are the same name."""
    return [" ".join(x.split()) for x in items if x.strip()]


def parse_csv_list(s: str) -> List[str]:
    return clean_names(s.split(","))


def read_lines(path: str) -> List[str]:
    # utf-8-sig drops the BOM that Excel/Notepad add.
    with open(path, "r", encoding="utf-8-sig") as f:
        return clean_names(f)


def load_config():
    """Load PLAYERS and GAMES from config.py if it exists."""
    try:
        import config
    except ModuleNotFoundError as e:
        if e.name != "config":
            raise
        return [], []
    lists = []
    for field in ("PLAYERS", "GAMES"):
        value = getattr(config, field, None) or []
        if not isinstance(value, (list, tuple)) or not all(isinstance(x, str) for x in value):
            raise ValueError(f"config.py: {field} must be a list of names in quotes.")
        lists.append(clean_names(value))
    return lists[0], lists[1]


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
    for label, items in (("player", players), ("game", games)):
        seen: dict = {}
        for x in items:
            if x.casefold() in seen:
                raise ValueError(f"Duplicate {label} name: '{x}' (same as '{seen[x.casefold()]}').")
            seen[x.casefold()] = x

    roster = players[:]
    if len(roster) % 2 == 1:
        roster.append(BYE)

    pair_rounds = circle_pairings(roster, rounds=len(games), offset=offset)

    schedule: List[Match] = []
    for r_idx, (game, pairs) in enumerate(zip(games, pair_rounds), start=1):
        for a, b in pairs:
            schedule.append(Match(round_num=r_idx, game=game, a=a, b=b))

    return schedule


def bye_entries(schedule: List[Match]) -> List[Tuple[str, str]]:
    """(player, missed game) for every BYE, in round order."""
    return [(m.b if m.a is BYE else m.a, m.game) for m in schedule if BYE in (m.a, m.b)]


def generate_makeup_round(schedule: List[Match], players: List[str], games: List[str]) -> List[Match]:
    """
    Make-up rounds: each player who had a BYE gets a real opponent for that game.
    Opponents already played that game, so they play it twice. Players without a
    BYE volunteer first, in roster order; extra make-up rounds are added when one
    round can't fit everyone without double-booking someone.
    """
    entries = bye_entries(schedule)
    bye_names = {p for p, _ in entries}
    faced = {frozenset((m.a, m.b)) for m in schedule if BYE not in (m.a, m.b)}
    order = {p: i for i, p in enumerate(players)}
    extra = dict.fromkeys(players, 0)
    busy: List[set] = []
    makeup: List[Match] = []

    for bye_player, game in entries:
        r = 0
        while True:
            if r == len(busy):
                busy.append(set())
            free = [p for p in players if p != bye_player and p not in busy[r]]
            if bye_player not in busy[r] and free:
                break
            r += 1
        volunteer = min(free, key=lambda p: (extra[p], p in bye_names, frozenset((bye_player, p)) in faced, order[p]))
        extra[volunteer] += 1
        busy[r] |= {bye_player, volunteer}
        makeup.append(Match(round_num=len(games) + 1 + r, game=game, a=bye_player, b=volunteer))

    return sorted(makeup, key=lambda m: m.round_num)


def pick_offset(players: List[str], games: List[str], offset: int, avoid: List[frozenset]) -> int:
    """First offset at or after `offset` where no avoided pair (e.g. siblings) plays each other."""
    unique_offsets = len(players) + len(players) % 2 - 1
    for o in range(offset, offset + unique_offsets):
        schedule = generate_schedule(players, games, o)
        matches = schedule + generate_makeup_round(schedule, players, games)
        if not any(frozenset((m.a, m.b)) in avoid for m in matches):
            return o % unique_offsets
    raise ValueError("No rotation keeps every --avoid pair apart. Try fewer pairs or --shuffle.")


def validate(schedule: List[Match], players: List[str], games: List[str], makeup: Optional[List[Match]] = None) -> None:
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

    if makeup is None:
        return
    for r in {m.round_num for m in makeup}:
        booked = [p for m in makeup if m.round_num == r for p in (m.a, m.b)]
        if len(booked) != len(set(booked)):
            raise ValueError(f"Make-up round {r} double-books a player.")
    if sorted((m.a, m.game) for m in makeup) != sorted(bye_entries(schedule)):
        raise ValueError("Make-up rounds don't cover every BYE exactly once.")


def validate_against(schedule: List[Match], makeup: List[Match], reference_file: str, games: List[str]) -> None:
    """
    Compare the organizer schedule section of the generated output against a reference file.
    Only compares up to (but not including) the PLAYER CARDS or NOTES section.
    """
    with open(reference_file, "r", encoding="utf-8") as f:
        ref_lines = f.read().splitlines()

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        print_organizer_schedule(schedule, makeup, games)
    gen_lines = buf.getvalue().splitlines()

    # Trim both to just the organizer schedule section
    def trim_to_organizer(lines):
        out = []
        # Skip anything above the header (titles, notes, a missing leading blank line).
        start = next((i for i, line in enumerate(lines) if line.strip() == "ORGANIZER SCHEDULE"), 0)
        for line in lines[start:]:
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
        for line in difflib.unified_diff(ref, gen, fromfile=reference_file, tofile="generated", lineterm=""):
            print(f"    {line}")
        sys.exit(1)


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

    all_players = {m.a for m in schedule if m.a != BYE} | {m.b for m in schedule if m.b != BYE}
    for r in sorted({m.round_num for m in makeup}):
        round_matches = [m for m in makeup if m.round_num == r]
        makeup_header = f"Round {r} - Make-Up Round (Optional)"
        print(f"\n{makeup_header}")
        print("-" * len(makeup_header))
        if r == len(games) + 1:
            print("  BYE kids play their missed game for real. Volunteer opponents play twice.")
        for m in round_matches:
            print(f"  {m.a} vs {m.b} — {m.game}")

        playing_makeup = {m.a for m in round_matches} | {m.b for m in round_matches}
        sitters = sorted(all_players - playing_makeup)
        if sitters:
            print(f"\n  Sits out Round {r} (or subs in): {', '.join(sitters)}")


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
                print(f"  Round {m.round_num} (make-up) - {m.game}: vs {m.b}")
            elif m.b == player:
                print(f"  Round {m.round_num} (make-up) - {m.game}: vs {m.a} *playing twice*")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Round-robin matcher: each player plays each game exactly once.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Pairing modes:
  default          Deterministic circle method. Same input = same schedule.
  --offset N       Shift the rotation by N steps: --offset 0 (week 1),
                   --offset 1 (week 2), etc. This changes who you meet in
                   each game; opponents can still repeat week to week.
                   Distinct offsets = players - 1 (even) or players (odd).
  --avoid "A,B"    Never pair A with B (e.g. siblings). Repeatable. Picks the
                   first offset from --offset on that keeps them apart.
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
                               help="Rotate pairings by N steps (deterministic weekly variation)")
    pairing_group.add_argument("--shuffle", action="store_true", help="Randomly shuffle player order")

    ap.add_argument("--seed", type=int, help="Random seed for reproducible shuffles (use with --shuffle)")
    ap.add_argument("--avoid", action="append", metavar='"A,B"',
                    help="Never pair these two players (repeatable), e.g. siblings")
    ap.add_argument("--no-player-cards", action="store_true", help="Suppress player cards output")
    ap.add_argument("--validate", metavar="FILE", help="Compare generated schedule against a reference file")

    args = ap.parse_args()
    if args.seed is not None and not args.shuffle:
        ap.error("--seed only works with --shuffle")

    need_players = args.names is None and args.names_file is None and args.players is None
    need_games = args.games is None and args.games_file is None
    config_players, config_games = load_config() if need_players or need_games else ([], [])

    # Resolve players
    if args.names is not None:
        players = parse_csv_list(args.names)
    elif args.names_file is not None:
        players = read_lines(args.names_file)
    elif args.players is not None:
        if args.players < 2:
            raise SystemExit("Error: need at least 2 players.")
        players = [f"Player {i}" for i in range(1, args.players + 1)]
    elif config_players:
        players = config_players
    else:
        players = [f"Player {i}" for i in range(1, DEFAULT_PLAYERS + 1)]

    # Resolve games
    if args.games is not None:
        games = parse_csv_list(args.games)
    elif args.games_file is not None:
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

    # Offsets 0..n_even-2 are distinct; anything else wraps onto one of them.
    n_even = len(players) + len(players) % 2
    unique_offsets = max(n_even - 1, 1)
    if not 0 <= offset < unique_offsets:
        print(f"  Note: offset {offset} is the same as offset {offset % unique_offsets} "
              f"(only 0-{unique_offsets - 1} are distinct for {len(players)} players).", file=sys.stderr)
    if len(games) > unique_offsets:
        print(f"  Note: {len(games)} games but only {unique_offsets} distinct rounds of opponents, "
              "so some players face the same opponent twice.", file=sys.stderr)

    avoid = []
    known = {p.casefold(): p for p in players}
    for spec in args.avoid or []:
        pair = parse_csv_list(spec)
        if len(pair) != 2 or pair[0].casefold() == pair[1].casefold():
            raise ValueError(f"--avoid needs two different names separated by a comma, got '{spec}'.")
        missing = [p for p in pair if p.casefold() not in known]
        if missing:
            raise ValueError(f"--avoid: not on the roster: {', '.join(missing)}")
        avoid.append(frozenset(known[p.casefold()] for p in pair))
    requested_offset = offset
    if avoid:
        offset = pick_offset(players, games, offset, avoid)

    schedule = generate_schedule(players=players, games=games, offset=offset)
    makeup = generate_makeup_round(schedule=schedule, players=players, games=games)
    validate(schedule=schedule, players=players, games=games, makeup=makeup)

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
        print(f"  Offset: {offset}  (--offset {(offset + 1) % unique_offsets} gives a different rotation)")
    else:
        print("  Deterministic circle method. Use --offset 1, 2, 3... or --shuffle for a different rotation.")
    if avoid and offset != requested_offset % unique_offsets:
        print(f"  Moved to offset {offset} so --avoid pairs never play each other.")
    if not args.shuffle:
        print("  Note: an offset changes who you meet in each game; weekly opponents can repeat.")

    if args.validate:
        print("\n" + "=" * 50)
        print("VALIDATION")
        print("=" * 50)
        validate_against(schedule=schedule, makeup=makeup, reference_file=args.validate, games=games)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as e:
        raise SystemExit(f"Error: {e}")
