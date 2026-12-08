import unittest

import record_access

BV = {"structured_sources": [
    {"id": "fonix_base", "acl": {"column": "Intézet kód", "groups": {},
                                 "pattern": "group:bv-intezet-{value}",
                                 "always": ["group:bv-orszagos"]}},
    {"id": "codes"}]}


def access(*principals, known=True):
    return {"principals": ["user:anna", *principals], "membership_known": known,
            "clearance": 0}


class RecordAccessTest(unittest.TestCase):
    def test_a_caller_without_a_group_is_restricted(self):
        self.assertTrue(record_access.restricted(BV, access()))
        self.assertTrue(record_access.restricted(BV, access("group:hr", "role:analyst")))

    def test_a_group_the_rules_name_or_pattern_admits(self):
        self.assertFalse(record_access.restricted(BV, access("group:bv-orszagos")))
        self.assertFalse(record_access.restricted(BV, access("group:bv-intezet-01")))
        self.assertTrue(record_access.restricted(BV, access("group:bv-intezet-")))
        mapped = {"structured_sources": [{"acl": {"groups": {"01": ["group:north"]},
                                                  "always": []}}]}
        self.assertFalse(record_access.restricted(mapped, access("group:north")))

    def test_an_unanswered_membership_counts_no_group(self):
        self.assertTrue(record_access.restricted(BV, access("group:bv-orszagos", known=False)))
        by_user = {"structured_sources": [{"acl": {"always": ["user:anna"]}}]}
        self.assertFalse(record_access.restricted(by_user, access(known=False)))

    def test_nothing_is_restricted_without_record_rules_or_an_acl(self):
        self.assertFalse(record_access.restricted({"structured_sources": [{"id": "x"}]}, access()))
        self.assertFalse(record_access.restricted(None, access()))
        self.assertFalse(record_access.restricted(BV, None))


if __name__ == "__main__":
    unittest.main()
