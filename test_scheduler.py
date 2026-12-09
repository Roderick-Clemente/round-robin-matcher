"""Self-check: python -m unittest test_scheduler"""
import random
import subprocess
import sys
import unittest
from pathlib import Path

from scheduler import BYE, generate_makeup_round, generate_schedule, validate

SCRIPT = str(Path(__file__).with_name("scheduler.py"))


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


class ScheduleInvariants(unittest.TestCase):
    def test_every_roster_size_and_game_count(self):
        for n in range(2, 31):
            for g in range(1, 9):
                for offset in (0, 1, 3, -1):
                    players = [f"P{i}" for i in range(n)]
                    random.Random(n * g).shuffle(players)
                    games = [f"G{i}" for i in range(g)]
                    sched = generate_schedule(players, games, offset)
                    makeup = generate_makeup_round(sched, players, games)
                    validate(sched, players, games, makeup)  # raises on any break
                    if n % 2 == 0:
                        self.assertEqual(makeup, [])

    def test_volunteers_balanced(self):
        # 5 kids, 5 games: everyone has a BYE, so each also volunteers exactly once.
        players = list("ABCDE")
        games = [f"G{i}" for i in range(5)]
        makeup = generate_makeup_round(generate_schedule(players, games), players, games)
        self.assertEqual(sorted(m.b for m in makeup), players)


class Cli(unittest.TestCase):
    def assertCleanError(self, result, text):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(text, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_bad_inputs_fail_cleanly(self):
        self.assertCleanError(run("--names", "Ada,ada,Ben"), "Duplicate player name")
        self.assertCleanError(run("--players", "4", "--games", "A,B,A"), "Duplicate game name")
        self.assertCleanError(run("--names-file", "does-not-exist.txt"), "No such file")
        self.assertCleanError(run("--players", "0"), "at least 2 players")
        self.assertCleanError(run("--seed", "3"), "--seed only works with --shuffle")

    def test_player_named_bye(self):
        r = run("--names", "BYE,Ada,Ben", "--games", "A,B")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("BYE vs", r.stdout)

    def test_validate_mismatch_exits_nonzero(self):
        ref = Path(__file__).with_name("_ref_tmp.md")
        ref.write_text("nothing like a schedule\n")
        try:
            self.assertEqual(run("--players", "4", "--validate", str(ref)).returncode, 1)
        finally:
            ref.unlink()


class Hardening(unittest.TestCase):
    def test_empty_and_messy_names(self):
        r = run("--names", "")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("at least 2 players", r.stderr)
        r = run("--names", "Ada Smith ,Ada  Smith,Ben")
        self.assertIn("Duplicate player name", r.stderr)

    def test_makeup_avoids_rematches_when_possible(self):
        players = [f"P{i}" for i in range(1, 8)]
        games = ["A", "B", "C"]
        sched = generate_schedule(players, games)
        faced = {frozenset((m.a, m.b)) for m in sched if BYE not in (m.a, m.b)}
        makeup = generate_makeup_round(sched, players, games)
        self.assertFalse([m for m in makeup if frozenset((m.a, m.b)) in faced])

    def test_avoid_keeps_pairs_apart(self):
        r = run("--players", "8", "--avoid", "Player 1,Player 8", "--no-player-cards")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Player 1 vs Player 8", r.stdout)
        self.assertNotIn("Player 8 vs Player 1", r.stdout)
        self.assertIn("Moved to offset", r.stdout)
        self.assertIn("not on the roster", run("--players", "4", "--avoid", "Player 1,Zed").stderr)

    def test_validate_round_trip_with_header(self):
        out = run("--players", "5", "--no-player-cards").stdout
        ref = Path(__file__).with_name("_ref_tmp2.md")
        ref.write_text("# Week 1\n" + out.lstrip("\n"))
        try:
            r = run("--players", "5", "--validate", str(ref))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("MATCH", r.stdout)
        finally:
            ref.unlink()

    def test_bad_config_types(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(SCRIPT, d)
            Path(d, "config.py").write_text('GAMES = "Chess"\n')
            r = subprocess.run([sys.executable, str(Path(d, "scheduler.py"))], capture_output=True, text=True)
            self.assertIn("GAMES must be a list", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            # CLI flags that cover both lists skip config.py entirely
            r = subprocess.run([sys.executable, str(Path(d, "scheduler.py")), "--players", "4", "--games", "A"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

if __name__ == "__main__":
    unittest.main()
