import unittest

import settings


class SettingsTest(unittest.TestCase):
    def test_key_required(self):
        for key in ("", "a" * 31):
            with self.subTest(key_length=len(key)), self.assertRaises(ValueError):
                settings.settings({"VIDEO_KEY": key})

    def test_defaults(self):
        result = settings.settings({"VIDEO_KEY": "k" * 32})
        self.assertEqual(result["host"], "127.0.0.1")
        self.assertEqual(result["data_dir"], "/data")
        self.assertEqual(result["port"], 8087)
        for name, (default, _, _, _) in settings._NUMBERS.items():
            self.assertEqual(result[name.removeprefix("VIDEO_").lower()], default)

    def test_bounds_and_invalid_values(self):
        for name, (default, low, high, _) in settings._NUMBERS.items():
            key = name.removeprefix("VIDEO_").lower()
            for value in (low, high):
                with self.subTest(name=name, value=value):
                    self.assertEqual(settings.settings({"VIDEO_KEY": "k" * 32, name: str(value)})[key],
                                     value)
            for value in ("bad", "", "nan", "inf", str(low - 1), str(high + 1)):
                with self.subTest(name=name, value=value):
                    logs = []
                    result = settings.settings({"VIDEO_KEY": "k" * 32, name: value}, logs.append)
                    self.assertEqual(result[key], default)
                    self.assertEqual(len(logs), 1)


if __name__ == "__main__":
    unittest.main()
