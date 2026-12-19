import unittest

from pylab import Skiplist


class TestSkipList(unittest.TestCase):
    def test_basic(self):
        sl = Skiplist()
