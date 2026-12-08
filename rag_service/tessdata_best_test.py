"""O1: the pinned tessdata_best models replace the packaged ones only when verified.

    python -m unittest tessdata_best_test
"""
import hashlib
import os
import tempfile
import unittest

import tessdata_best

GOOD = b"best model"
MODELS = {"hun": (hashlib.sha256(GOOD).hexdigest(), len(GOOD))}


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.target = os.path.join(self.dir, "hun.traineddata")
        with open(self.target, "wb") as handle:
            handle.write(b"packaged fast model")
        self.urls = []

    def fetch(self, data):
        def get(url):
            self.urls.append(url)
            return data
        return get

    def read(self):
        with open(self.target, "rb") as handle:
            return handle.read()

    def test_replaces_the_packaged_model_from_the_pinned_commit(self):
        done = tessdata_best.install(self.dir, self.fetch(GOOD), MODELS, log=lambda _m: None)
        self.assertEqual(["hun"], done)
        self.assertEqual(GOOD, self.read())
        self.assertEqual([tessdata_best.BASE_URL + "hun.traineddata"], self.urls)
        self.assertIn(tessdata_best.COMMIT, self.urls[0])
        self.assertEqual(["hun.traineddata"], os.listdir(self.dir))

    def test_a_model_in_place_is_not_downloaded_again(self):
        tessdata_best.install(self.dir, self.fetch(GOOD), MODELS, log=lambda _m: None)
        self.urls.clear()
        self.assertEqual([], tessdata_best.install(self.dir, self.fetch(GOOD), MODELS,
                                                   log=lambda _m: None))
        self.assertEqual([], self.urls)

    def test_a_mismatch_stops_and_keeps_the_old_model(self):
        for bad in (b"best modeX", GOOD + b"!"):
            with self.assertRaises(RuntimeError):
                tessdata_best.install(self.dir, self.fetch(bad), MODELS, log=lambda _m: None)
            self.assertEqual(b"packaged fast model", self.read())
            self.assertEqual(["hun.traineddata"], os.listdir(self.dir))


class FolderTest(unittest.TestCase):
    def test_the_folder_comes_from_tesseracts_language_list(self):
        text = ('List of available languages in "/usr/share/tesseract-ocr/5/tessdata/" (2):\n'
                "eng\nosd\n")
        self.assertEqual("/usr/share/tesseract-ocr/5/tessdata/",
                         tessdata_best.parse_list_header(text))
        with self.assertRaises(RuntimeError):
            tessdata_best.parse_list_header("eng\nosd\n")


if __name__ == "__main__":
    unittest.main()
