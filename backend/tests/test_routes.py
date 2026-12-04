import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402,F401  (imports every route module)
import routes  # noqa: E402


class FakeHandler:
    def __init__(self):
        self.answers = []

    def json_response(self, value, status=200):
        self.answers.append((status, value))


class RoutesTest(unittest.TestCase):
    def test_a_moved_route_answers_and_an_unknown_one_falls_through(self):
        handler = FakeHandler()
        self.assertIsNot(routes.dispatch("GET", handler, "/api/title-translation", {}), routes.NOT_FOUND)
        self.assertEqual(handler.answers[0][0], 200)
        self.assertIs(routes.dispatch("GET", handler, "/api/no-such-route", {}), routes.NOT_FOUND)
        self.assertIs(routes.dispatch("GET", handler, "/api/title-translation/x", {}), routes.NOT_FOUND)   # matched whole only

    def test_no_two_routes_share_a_pattern(self):
        for method, table in routes.ROUTES.items():
            patterns = [compiled.pattern for compiled, _ in table]
            self.assertEqual(len(patterns), len(set(patterns)), method)


if __name__ == "__main__":
    unittest.main()
