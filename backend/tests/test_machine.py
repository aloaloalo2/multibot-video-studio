import unittest

import machine


class MachineTest(unittest.TestCase):
    def test_renders_follow_the_computer(self):
        sizes = [(4, 8), (8, 16), (10, 32), (16, 64)]
        self.assertEqual([machine.motion_renders(count=c, ram=r) for c, r in sizes], [2, 4, 5, 8])
        self.assertEqual([machine.capcut_drawings(count=c, ram=r) for c, r in sizes], [1, 2, 4, 6])

    def test_a_small_or_unknown_computer_still_renders(self):
        self.assertEqual(machine.motion_renders(count=1, ram=2), 2)
        self.assertEqual(machine.capcut_drawings(count=1, ram=2), 1)
        self.assertGreater(machine.memory(), 0)


    def test_renders_go_second_to_the_server(self):
        self.assertEqual(machine.yielding(["ffmpeg", "-i", "x"]), ["nice", "-n", "10", "ffmpeg", "-i", "x"])
        self.assertEqual(machine.yielding(["nice", "-n", "15", "node"]), ["nice", "-n", "15", "node"])


if __name__ == "__main__":
    unittest.main()
