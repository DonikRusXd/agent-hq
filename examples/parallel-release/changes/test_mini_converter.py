import unittest

from mini_converter import fahrenheit_to_celsius


class TemperatureTest(unittest.TestCase):
    def test_freezing(self):
        self.assertAlmostEqual(fahrenheit_to_celsius(32), 0)

    def test_boiling(self):
        self.assertAlmostEqual(fahrenheit_to_celsius(212), 100)

    def test_negative(self):
        self.assertAlmostEqual(fahrenheit_to_celsius(-40), -40)
