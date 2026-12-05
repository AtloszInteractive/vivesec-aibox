import unittest

import chat_policy
import corpus
import scope
import thread_scopes

D = corpus.norm(corpus.DRIVE_PREFIX)
FIN, LEGAL, HR = D + "/finance", D + "/legal", D + "/hr"


class BaseScopeTest(unittest.TestCase):
    def test_the_profile_prefix_separates_the_namespaces(self):
        hybrid = chat_policy.history_scope(FIN + "/", "hybrid")
        self.assertEqual(FIN + "/", thread_scopes.base_scope(hybrid, "hybrid"))
        self.assertIsNone(thread_scopes.base_scope(hybrid, "grounded"))
        self.assertEqual(FIN + "/", thread_scopes.base_scope(FIN + "/", "grounded"))
        self.assertIsNone(thread_scopes.base_scope(FIN + "/", "hybrid"))


class RootsTest(unittest.TestCase):
    def test_a_drive_path_is_its_own_root(self):
        self.assertEqual((FIN,), thread_scopes.infer_roots(FIN + "/", [LEGAL]))
        self.assertIsNone(thread_scopes.infer_roots("/etc", [FIN]))

    def test_a_digest_is_recovered_from_the_current_drives_in_any_order(self):
        written = scope.hashed_session_scope((LEGAL, FIN))
        self.assertEqual((LEGAL, FIN), thread_scopes.infer_roots(written, [FIN, HR, LEGAL]))

    def test_a_digest_over_a_drive_not_granted_now_stays_unknown(self):
        written = scope.hashed_session_scope((FIN, HR))
        self.assertIsNone(thread_scopes.infer_roots(written, [FIN, LEGAL]))
        # The miss is remembered, the answer stays the same.
        self.assertIsNone(thread_scopes.infer_roots(written, [FIN, LEGAL]))

    def test_stored_roots_are_checked_against_the_namespace(self):
        written = scope.hashed_session_scope((FIN, LEGAL))
        self.assertTrue(thread_scopes.matches(written, [FIN, LEGAL]))
        self.assertFalse(thread_scopes.matches(written, [FIN]))
        self.assertFalse(thread_scopes.matches(written, [FIN, HR]))
        self.assertTrue(thread_scopes.matches(FIN + "/", [FIN]))
        self.assertFalse(thread_scopes.matches(FIN + "/", [LEGAL]))


class ThreadViewTest(unittest.TestCase):
    def test_a_thread_shows_only_where_its_grounding_is_granted(self):
        self.assertEqual([], thread_scopes.thread_view([], (LEGAL, FIN), [FIN, LEGAL]))
        self.assertEqual([FIN, LEGAL],
                         thread_scopes.thread_view([], (FIN, LEGAL), [FIN, LEGAL, HR]))
        self.assertIsNone(thread_scopes.thread_view([], (FIN, LEGAL), [FIN]))

    def test_a_narrowed_thread_keeps_its_own_selection(self):
        self.assertEqual([FIN], thread_scopes.thread_view([FIN], (FIN, HR), [FIN, LEGAL]))
        self.assertIsNone(thread_scopes.thread_view([HR], (FIN, HR), [FIN, LEGAL]))


if __name__ == "__main__":
    unittest.main()
