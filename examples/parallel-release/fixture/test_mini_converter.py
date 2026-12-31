import unittest

from mini_converter import fahrenheit_to_celsius


class TemperatureTest(unittest.TestCase):
    def test_returns_float(self):
        self.assertIsInstance(fahrenheit_to_celsius(32), float)
