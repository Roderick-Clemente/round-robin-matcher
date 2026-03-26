# round-robin-matcher

A simple Python scheduler for round-robin tournaments. Each player plays each game exactly once, one match per round — no sitting out, no repeated matchups (within group size limits).

Built for academic game tournaments but works for any head-to-head round-robin event.

## How it works

- One round per game
- Each player plays every game exactly once
- Each player has exactly one match per round
- **Odd player count?** One player per round gets a BYE and plays a stand-in (parent, coach, etc.)
- **Make-up round** automatically generated so BYE players each get a real opponent for the game they missed
- Outputs an **organizer schedule** and individual **player cards** (toggle off with `--no-player-cards`)

## Quickstart

No setup needed. Running with no arguments generates a default 6-player, 5-game schedule:

```bash
python scheduler.py
```

Specify your group:

```bash
python scheduler.py --players 11
python scheduler.py --names "Ada,Ben,Cleo,Dan"
python scheduler.py --names-file roster.txt --games-file games.txt
```

## Weekly pairings with `--offset`

The default schedule is deterministic — same input, same output every time. Use `--offset` to get fresh matchups each week without randomness:

```bash
python scheduler.py --names-file roster.txt             # week 1
python scheduler.py --names-file roster.txt --offset 1  # week 2
python scheduler.py --names-file roster.txt --offset 2  # week 3
```

Max unique offsets = number of players - 1. After that, pairings cycle and the script will warn you.

## Random pairings with `--shuffle`

```bash
python scheduler.py --names-file roster.txt --shuffle           # random
python scheduler.py --names-file roster.txt --shuffle --seed 42 # reproducible
```

`--shuffle` and `--offset` are mutually exclusive.

## Validating against a reference file

```bash
python scheduler.py --names-file roster.txt --validate schedule-march-25.md
```

Compares the generated organizer schedule against a saved reference file and reports any differences.

## Config file (optional)

Copy `config.example.py` to `config.py` and fill in your roster and games. `config.py` is gitignored so your roster stays private.

```python
# config.py
PLAYERS = [
    "Ada",
    "Ben",
    "Cleo",
]

GAMES = [
    "Chess",
    "Checkers",
    "Go",
]
```

When `config.py` is present, `python scheduler.py` uses it automatically. CLI flags always take precedence.

## All options

| Flag | Description |
|------|-------------|
| `--players N` | Auto-generate Player 1..N |
| `--names "A,B,C"` | Comma-separated player names |
| `--names-file FILE` | Text file, one name per line |
| `--games "A,B,C"` | Comma-separated game names |
| `--games-file FILE` | Text file, one game per line |
| `--offset N` | Shift pairings N steps (deterministic weekly rotation) |
| `--shuffle` | Randomize player order |
| `--seed N` | Seed for reproducible shuffle (use with `--shuffle`) |
| `--no-player-cards` | Print organizer schedule only |
| `--validate FILE` | Compare output against a reference schedule file |
