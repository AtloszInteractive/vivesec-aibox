"""Unit tests for pdffont -- the TrueType subset embedded in saved PDFs.

    cd adapter && python -m unittest pdffont_test

The subset tests need DejaVu Sans (fonts-dejavu-core, in the adapter image)
and are skipped on a machine without it.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pdffont


def _regular():
    path = pdffont._find(pdffont.FACE_FILES["regular"])
    return pdffont._load(path) if path else None


class FallbackTest(unittest.TestCase):
    def test_without_font_files_the_standard_fonts_are_used(self):
        with mock.patch.object(pdffont, "FONT_DIRS", []):
            faces = pdffont.faces()
        self.assertFalse(pdffont.embedded(faces))
        self.assertEqual(b"(k\x8dolaj \\(1\\))", faces["regular"].encode("k\u0151olaj (1)"))

    def test_an_unreadable_font_file_falls_back(self):
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__pdffont_tmp")
        os.makedirs(folder, exist_ok=True)
        try:
            with open(os.path.join(folder, pdffont.FACE_FILES["regular"]), "wb") as handle:
                handle.write(b"not a font")
            with mock.patch.object(pdffont, "FONT_DIRS", [folder]):
                self.assertFalse(pdffont.embedded(pdffont.faces()))
        finally:
            for name in os.listdir(folder):
                os.remove(os.path.join(folder, name))
            os.rmdir(folder)
            pdffont._CACHE.pop(os.path.join(folder, pdffont.FACE_FILES["regular"]), None)


@unittest.skipUnless(_regular(), "no DejaVu fonts on this machine")
class SubsetTest(unittest.TestCase):
    def test_the_subset_is_a_valid_font_with_only_the_used_glyphs(self):
        font = _regular()
        used = [font.cmap[ord(char)] for char in "\u0150\u0151\u0170\u0171"]
        data = font.subset(used)
        self.assertEqual(0xB1B0AFBA, pdffont._checksum(data))
        sub = pdffont.TrueTypeFont(data)
        self.assertEqual(font.num_glyphs, sub.num_glyphs)  # glyph ids are kept
        self.assertEqual(font.cmap[0x151], sub.cmap[0x151])
        drawn = {glyph for glyph in range(sub.num_glyphs)
                 if sub.loca[glyph + 1] > sub.loca[glyph]}
        for glyph in used:
            self.assertIn(glyph, drawn)
            for part in font.components(glyph):  # a composite keeps its parts
                self.assertIn(part, drawn)
        self.assertNotIn(font.cmap[ord("A")], drawn)

    def test_the_face_encodes_glyph_ids_and_maps_them_back_to_unicode(self):
        face = pdffont.TrueTypeFace(_regular())
        encoded = face.encode("\u0151x\u4e2d")
        glyphs = [int(encoded[1:-1][i:i + 4], 16) for i in range(0, len(encoded) - 2, 4)]
        self.assertEqual(3, len(glyphs))
        self.assertEqual("\u0151", face.used[glyphs[0]])
        self.assertEqual("?", face.used[glyphs[2]])  # a glyph the font lacks
        objects = face.objects(10)
        self.assertEqual(face.object_count, len(objects))
        self.assertIn(b"/ToUnicode 14 0 R", objects[0])
        self.assertIn(b"<%04X> <0151>" % glyphs[0], objects[4])


if __name__ == "__main__":
    unittest.main()
