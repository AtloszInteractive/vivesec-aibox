import os
import tempfile
import unittest

import own_outputs
import people


class PeopleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "data", "people.json")
        self.people = people.People(self.path)

    def reopen(self):
        return people.People(self.path)

    def test_a_name_is_shown_for_the_id_and_an_unknown_id_stays(self):
        self.people.remember("local:anna", "  Kiss   Anna ")
        self.assertEqual(self.people.display("local:anna"), "Kiss Anna")
        self.assertEqual(self.people.display("LOCAL:ANNA"), "Kiss Anna")
        self.assertEqual(self.people.display("vvs-ca36bf52e9"), "vvs-ca36bf52e9")
        self.assertIsNone(self.people.display(None))
        self.people.remember("vvs-1", "vvs-1")
        self.people.remember("vvs-2", "\x00")
        self.assertEqual((self.people.name_of("vvs-1"), self.people.name_of("vvs-2")), ("", ""))

    def test_a_rename_shows_everywhere_and_survives_a_restart(self):
        self.people.remember("local:anna", "Kiss Anna")
        self.people.remember("local:anna", "Nagy Anna")
        self.assertEqual(self.reopen().display("local:anna"), "Nagy Anna")

    def test_the_folder_is_the_name_made_safe(self):
        self.people.remember("u1", 'Kiss: "Anna" / Béla?')
        self.assertEqual(self.people.folder_for("u1"), "Kiss_ _Anna_ _ Béla_")
        self.people.remember("u2", "CON")
        self.assertTrue(self.people.folder_for("u2").startswith("CON_"))
        self.people.remember("u3", "...")
        self.assertIsNone(self.people.folder_for("u3"))
        self.people.remember("u4", "Á" * 200)
        self.assertLessEqual(len(self.people.folder_for("u4").encode("utf-8")), 120)

    def test_two_users_of_one_name_get_two_folders(self):
        self.people.remember("u1", "Kiss Anna")
        self.people.remember("u2", "kiss anna")
        first, second = self.people.folder_for("u1"), self.people.folder_for("u2")
        self.assertEqual(first, "Kiss Anna")
        self.assertNotEqual(first.casefold(), second.casefold())
        self.assertTrue(second.startswith("kiss anna ("), second)
        self.assertEqual(self.people.owner_of_folder(first), "u1")
        self.assertEqual(self.people.owner_of_folder(second), "u2")

    def test_a_name_that_spells_another_users_id_folder_is_extended(self):
        self.people.remember("vvs-ca36bf52e9", "Anna")
        self.people.remember("anna", "Anna.")
        self.assertEqual(self.people.folder_for("vvs-ca36bf52e9"), "Anna (vvs-ca36bf52e9)")
        # the user whose id it is may keep it
        self.assertEqual(self.people.folder_for("anna"), "Anna")

    def test_a_folder_given_stays_after_a_rename_and_a_restart(self):
        self.people.remember("u1", "Kiss Anna")
        folder = self.people.folder_for("u1")
        self.people.remember("u1", "Nagy Anna")
        again = self.reopen()
        self.assertEqual(again.folder_for("u1"), folder)
        self.assertEqual(again.owner_of_folder(folder.upper()), "u1")
        self.assertIsNone(again.owner_of_folder("Nagy Anna"))

    def test_without_a_name_or_a_file_the_id_folder_is_used(self):
        self.assertIsNone(self.people.folder_for("u1"))
        nowhere = people.People(None)
        nowhere.remember("u1", "Kiss Anna")
        self.assertEqual(nowhere.display("u1"), "Kiss Anna")
        self.assertIsNone(nowhere.folder_for("u1"))

    def test_an_unwritable_file_hands_out_no_folder(self):
        blocked = os.path.join(self.dir.name, "blocked")
        open(blocked, "w").close()
        broken = people.People(os.path.join(blocked, "people.json"))
        broken.remember("u1", "Kiss Anna")
        self.assertIsNone(broken.folder_for("u1"))
        self.assertIsNone(broken.owner_of_folder("Kiss Anna"))

    def test_the_folder_rule_follows_the_assignment_and_still_reads_old_id_folders(self):
        import acl
        self.people.remember("u1", "Kiss Anna")
        folder = self.people.folder_for("u1")
        policy = acl.Policy()
        policy.private_rule = own_outputs.private_rule("agent_outputs",
                                                       assigned=self.people.owner_of_folder)
        room = "/storage/drives/cases"

        def sees(path, user):
            return policy.allows(path, acl.Access(["user:" + user], 1, True))

        self.assertTrue(sees("%s/agent_outputs/%s/a.docx" % (room, folder), "u1"))
        self.assertFalse(sees("%s/agent_outputs/%s/a.docx" % (room, folder), "u2"))
        self.assertTrue(sees("%s/agent_outputs/vvs-ca36bf52e9/a.docx" % room, "vvs-ca36bf52e9"))
        self.assertFalse(sees("%s/agent_outputs/Somebody/a.docx" % room, "u1"))


if __name__ == "__main__":
    unittest.main()
