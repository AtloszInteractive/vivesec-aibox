import unittest
from unittest.mock import patch

import corpus
import source_label


class ReadableTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(corpus, "prefixes", lambda: ["/storage/drives"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_file_reads_as_drive_folder_file(self):
        self.assertEqual(source_label.readable("/storage/drives/kozos/DEMO/HU/a.csv"),
                         "kozos \u203a DEMO \u203a HU \u203a a.csv")

    def test_a_structured_record_reads_as_its_source_not_its_hash(self):
        path = "/storage/drives/kozos/DEMO/~records/kkv01_karbejelentesek/2a67b74984f66a64"
        self.assertEqual(source_label.readable(path), "kozos \u203a DEMO \u203a kkv01_karbejelentesek")

    def test_other_text_is_returned_as_is(self):
        self.assertEqual(source_label.readable(" rec:abc "), "rec:abc")


if __name__ == "__main__":
    unittest.main()
