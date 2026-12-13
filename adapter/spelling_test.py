"""The spelling guard (tests 6-7, V4/W8/B6): which words it checks, the rag_service call,
the model's correction and what the box takes of it. The rag_service is a local stub
server, the model a function.

    python -m unittest spelling_test
"""
import io
import json
import os
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import answer_guard
import gpu_gate
import llm
import spelling
import task_report

# What the stub's "Hunspell" rejects, with its suggestions.
MISSPELT = {
    "költséexport": ["költségexport", "költésexport"],
    "ellenőrizzi": ["ellenőrizze", "ellenőrzi"],
    "mennyiségcökkenés": ["mennyiségcsökkenés"],
    "Összerzés": ["Összegzés", "Összeszerzés"],
    "fájlat": ["fájlt", "fájat"],
    "pótszámla": ["pórszámla"],
    "ellenörizzi": ["ellenőrizze"],
    "teljesülné": ["teljesülne", "teljesültné", "teljesülnél", "teljesülnék"],
    "mondaná": ["mondaná", "mondana", "mondána"],
    "ténylebb": ["ténylegesebb"],
    "rejltség": ["rejtettség", "rejtőség"],
    # test 10 (33/6): words without their accents
    "szamlazas": ["számlázás", "számlázása"],
    "Konyvelt": ["Könyvelt", "Konyvelte"],
    "konyvelt": ["könyvelt"],
    "ertek": ["érték", "értek", "érte"],
    "justiert": ["justiért"],
    "lotokra": ["lótokra", "lotokba"],
    # 35/4: the 6-3 rule
    "börtönkapcsolattartóval": ["kapcsolatorientált"],
    "labdarúgóvilágbajnokság": [],
    "tűzvédelmiszakértő": ["tűzvédelmi-szakértő"],
    # test 10 (Z8): a word glued to a code's hyphen, two words run together
    "eshetet": ["esetet", "eshet"],
    "javintézkedések": ["javítóintézkedések"],
    "Elerasi": ["Elérési"],
    # 39/4 (AB7, Matrix M5-4): a made-up word after a unit and a slash
    "oszlallag": ["oszlallal"],
    # 41/5 (AD9): the .161's hu_HU suggestions
    "Összoglaló": ["Összefoglaló"],
    "Elterési": ["Eltérési", "Eltermési"],
    "Felelos": ["Felelős", "Felélős", "Félélős", "Felelés"],
    "gyakratév": ["gyakran"],
    # 42/7 (AE17): another language's words; "observable" only without the English one
    "observationlódik": [],
    "hazır": ["hazug"],
    "observable": [],
    # 44/5 (AF7): the .161's hu_HU suggestions of the .60 run's garbled verbs
    "Rozgitette": ["Rozsdaette"],
    "Ténylegénybült": ["Ténylegénysült", "Ténylegénybált"],
    # 47/2 (AG7, UC04): an accent-only suggestion that is another word
    "lazasodása": ["lázasodása"],
}
GERMAN = {"justiert"}
ENGLISH = {"observable", "aggregated", "accessories", "addresses", "absolute"}
# What the stub's rag_service names as the 6-3 rule's spellings (35/4).
HYPHENS = {
    "börtönkapcsolattartóval": ["börtön-kapcsolattartóval"],
    "labdarúgóvilágbajnokság": ["labdarúgó-világbajnokság", "labdarúgóvilág-bajnokság"],
}


class Stub(BaseHTTPRequestHandler):
    calls = []
    available = True

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.calls.append({"path": self.path, "key": self.headers.get("X-API-Key"), **body})
        if Stub.available:
            out = {"ok": True, "available": True, "unknown": {
                word: MISSPELT[word] for word in body["words"] if word in MISSPELT and
                not (word in GERMAN and "de" in body.get("accept", [])) and
                not (word in ENGLISH and "en" in body.get("accept", []))}}
            if body.get("hyphen"):
                out["hyphen"] = {word: HYPHENS[word] for word in out["unknown"]
                                 if word in HYPHENS}
            if "en" in body.get("accept", []):
                out["foreign"] = {word: "en" for word in body["words"] if word in ENGLISH
                                  and word not in MISSPELT}
        else:
            out = {"ok": True, "available": False, "reason": "no hunspell"}
        data = json.dumps(out).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        return


ANSWER = ("## Összerzés\n"
          "A költséexport szerint a mennyiségcökkenés 12,5% [#1]. Kérem, ellenőrizzi a "
          "„fájlat” idézetet és a fájlat.\n"
          "| Tétel | fájlat |\n| --- | --- |\n| ellenőrizzi | 1 |\n"
          "A pótszámla rendben van.")


class Base(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        Stub.calls, Stub.available = [], True
        env = patch.dict(os.environ, {"RAG_URL": "http://127.0.0.1:%d" % self.server.server_port,
                                      "RAG_API_KEY": "k", "ADAPTER_SPELLCHECK": "fix"})
        env.start()
        self.addCleanup(env.stop)
        self.asked = []

    def ask(self, reply):
        def call(system, user):
            self.asked.append((system, user))
            if isinstance(reply, Exception):
                raise reply
            return json.dumps(reply, ensure_ascii=False)
        return call


class WordsTest(unittest.TestCase):
    def test_only_the_running_text_and_no_source_word(self):
        text = ("Pélául a fajlat.xlsx-et, az UC03-ban és a 12%-kal, a `kodnév`, a „hibbás” "
                "idézet, a „Kód”-ból, az SLA-nak, a [#2]-nek, Kovács Béla és "
                "[link](http://x.hu/rosz) mellett Hibbás.\n"
                "| hibbás | cella |\n> idézett hibbás sor\n```\nkód hibbás\n```\n"
                "A forrásbeli Szóalakk és a szóalakkal marad.")
        words = spelling.words_of(text, "Kérdés a forrásbeli Szóalakk szóalakkal")
        self.assertEqual(words, ["Pélául", "idézet", "mellett", "marad"])

    def test_a_table_header_and_a_word_after_one_slash_are_running_text(self):
        # test 9 (X40, Matrix M1-4 "| Honap |", M5-3 "KYC/szamlaversempontból")
        text = ("| Honap | Összeg |\n|---|---|\n| Janur | 12 |\n"
                "A KYC/szamlaversempontból és/vagy a /data/rosz/fajl.txt, a mappa/rosz.pdf "
                "és a http://x.hu/rosz marad.")
        words = spelling.words_of(text)
        self.assertEqual(words, ["Honap", "Összeg", "szamlaversempontból", "vagy", "marad"])


class CheckTest(Base):
    def test_a_misspelt_word_is_fixed_in_the_running_text_only(self):
        reply = {"Összerzés": "Összegzés", "költséexport": "költségexport",
                 "mennyiségcökkenés": "mennyiségcsökkenés", "ellenőrizzi": "ellenőrizze",
                 "fájlat": "fájlt", "pótszámla": "pótszámla"}
        text, stats = spelling.check(ANSWER, "Hungarian", "Mi a helyzet?", ask=self.ask(reply))
        self.assertEqual(text, (
            "## Összegzés\n"
            "A költségexport szerint a mennyiségcsökkenés 12,5% [#1]. Kérem, ellenőrizze a "
            "„fájlat” idézetet és a fájlt.\n"
            "| Tétel | fájlt |\n| --- | --- |\n| ellenőrizzi | 1 |\n"
            "A pótszámla rendben van."))
        self.assertEqual(set(stats["fixed"]), {"fájlat", "költséexport", "Összerzés",
                                               "ellenőrizzi", "mennyiségcökkenés"})
        # one call with only the unknown words, each with its sentence and suggestions
        self.assertEqual(len(self.asked), 1)
        self.assertIn('"ellenőrizzi" in: "Kérem, ellenőrizzi a „fájlat” idézetet és a fájlat."',
                      self.asked[0][1])
        self.assertIn("ellenőrizze, ellenőrzi", self.asked[0][1])
        self.assertNotIn('"rendben"', self.asked[0][1])
        first, second = Stub.calls
        self.assertEqual((first["lang"], first["accept"], first["key"]), ("hu", ["en"], "k"))
        # the corrections are checked by the dictionary before they are used
        self.assertEqual(set(second["words"]), {"Összegzés", "ellenőrizze", "fájlt",
                                                "költségexport", "mennyiségcsökkenés"})
        self.assertEqual(spelling.label(stats), "(spelling: 5 fixed)")
        self.assertIs(spelling.last(), stats)

    def test_a_correction_the_box_cannot_trust_is_not_used(self):
        reply = {"Összerzés": "Összefoglaló táblázat",   # two words
                 "költséexport": "kiadásjelentés",        # another word
                 "mennyiségcökkenés": "Mennyiségcsökkenés",  # case follows the text
                 "ellenőrizzi": "ellenörizzi",            # Hunspell rejects it
                 "fájlat": 12,
                 "pótszámla": "pót-számla"}                # only a hyphen: style
        text, stats = spelling.check(ANSWER, "Hungarian", ask=self.ask(reply))
        self.assertEqual(stats["fixed"], {"mennyiségcökkenés": "mennyiségcsökkenés"})
        self.assertEqual(stats["refused"], {"ellenőrizzi": "ellenörizzi"})
        self.assertIn("ellenőrizzi a", text)
        self.assertIn("a mennyiségcsökkenés 12,5%", text)
        # 34/6: what stayed unknown goes on to the sentence reading
        self.assertEqual(set(stats["kept"]), {"Összerzés", "költséexport", "ellenőrizzi",
                                              "fájlat", "pótszámla"})

    def test_the_dictionary_s_only_accent_fix_when_the_model_keeps_the_word(self):
        # Test 8, X16: "teljesülné" (rejected; "teljesülne" meant) kept by the model.
        text = "Nem teljesülné a vállalást, és mondaná."
        reply = {"teljesülné": "teljesülné", "mondaná": "mondaná"}
        fixed, stats = spelling.check(text, "Hungarian", ask=self.ask(reply))
        self.assertEqual(stats["fixed"], {"teljesülné": "teljesülne"})
        # two accent-only suggestions: no guess
        self.assertEqual(fixed, "Nem teljesülne a vállalást, és mondaná.")

    def test_letters_the_model_left_out_and_a_close_suggestion_are_fixed(self):
        # test 9 (the tester's .50 run: "ténylebb"; X40, Matrix M2-3 "rejltség")
        text = "A ténylebb ok a rejltség, nem a rejltség-hiány."
        reply = {"ténylebb": "ténylegesebb", "rejltség": "rejtettség"}
        fixed, stats = spelling.check(text, "Hungarian", ask=self.ask(reply))
        self.assertEqual(stats["fixed"], reply)
        self.assertEqual(fixed, "A ténylegesebb ok a rejtettség, nem a rejtettség-hiány.")
        # three changes to a word no suggestion names: not used
        text = "A rejltség ok."
        fixed, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"rejltség": "rejtekség"}))
        self.assertEqual((fixed, stats["fixed"]), (text, {}))

    def test_nothing_changes_when_a_part_fails(self):
        for case in ("rag down", "unavailable", "model error", "no json"):
            Stub.calls = []
            with self.subTest(case):
                ask = self.ask(RuntimeError("busy") if case == "model error" else {})
                if case == "no json":
                    ask = lambda system, user: "Sajnos nem tudom."  # noqa: E731
                env = {"RAG_URL": "http://127.0.0.1:9"} if case == "rag down" else {}
                Stub.available = case != "unavailable"
                with patch.dict(os.environ, env):
                    text, stats = spelling.check(ANSWER, "Hungarian", ask=ask)
                if case in ("model error", "no json"):
                    # 41/5: only the dictionary's certain fix (its one suggestion, the word
                    # with a letter left out); the words of several suggestions stay
                    self.assertEqual(text, ANSWER.replace("mennyiségcökkenés",
                                                          "mennyiségcsökkenés"))
                    self.assertEqual(stats["fixed"],
                                     {"mennyiségcökkenés": "mennyiségcsökkenés"})
                    continue
                self.assertEqual(text, ANSWER)
                self.assertFalse(stats["fixed"])
                self.assertEqual(spelling.label(stats), "")

    def test_the_dictionary_s_certain_fixes_without_the_model_s(self):
        # 41/5 (AD9, UC04 "Összoglaló", "Elterési szint"; UC16 "Gyakratév"): the model's
        # call failed or it said nothing of them; "Gyakran" is no certain fix
        text = "## Összoglaló\nElterési szint: a gyakratév-követelmény."
        for ask in (self.ask(RuntimeError("busy")), self.ask({}), None):
            with self.subTest(ask=ask):
                out, stats = spelling.check(text, "Hungarian", ask=ask)
                self.assertEqual(out, "## Összefoglaló\nEltérési szint: a "
                                      "gyakratév-követelmény.")
                self.assertEqual(stats["fixed"], {"Összoglaló": "Összefoglaló",
                                                  "Elterési": "Eltérési"})
        # the model's own correction still comes first
        out, _ = spelling.check(text, "Hungarian", ask=self.ask(
            {"gyakratév": "gyakorlatiév", "Elterési": "Eltérési"}))
        self.assertIn("gyakorlatiév-követelmény", out)

    def test_the_box_s_own_fixes_of_the_59_run(self):
        # 42/7 (AE8): the model's misformed words the dictionary rejects without a meant
        # word or takes ("Elérségi adatok", "Ezrei levél", "8 fájtra", "addicionálisan")
        text = ("## Összoglaló\nElérségi adatok: lent. Ezrei levél a 8 fájtra vonatkozik, "
                "addicionálisan a mellékletre. A fejek fájtak.")
        out, stats = spelling.check(text, "Hungarian")
        self.assertEqual(out, "## Összefoglaló\nElérhetőségi adatok: lent. Ez a levél a 8 "
                              "fájlra vonatkozik, emellett a mellékletre. A fejek fájtak.")
        self.assertEqual(stats["fixed"]["fájtra"], "fájlra")
        # a form a source writes stays
        sourced = "Az Ezrei levél a 8 fájtra."
        self.assertEqual(spelling.check("Ezrei levél a 8 fájtra.", "Hungarian", sourced)[0],
                         "Ezrei levél a 8 fájtra.")

    def test_the_box_s_own_fixes_of_the_60_run(self):
        # 44/5 (AF7): "lejásként" (UC16), "permei" for the question's "percei" (UC24),
        # "Termékvonalónként", "Az 8 átnézett fájl", "BÖRCS-KISKUN" for the source's name
        allowed = "Megye: BÁCS-KISKUN ÉSZAK, BÁCS-KISKUN DÉL, PEST-MEGYE"
        text = ("Az R06 lejásként 2027-02-28 áll. Az eseménynapló permei alapján 193 perc. "
                "Termékvonalónként nőtt. Az 8 átnézett fájl és az 5 tétel, az 1. sor, "
                "a 10 nap. A BÖRCS-KISKUN ÉSZAK csökkent, a KÁLÓ-MEGYE nem.")
        out, stats = spelling.check(text, "Hungarian", allowed)
        self.assertEqual(out, "Az R06 lejáratként 2027-02-28 áll. Az eseménynapló percei "
                              "alapján 193 perc. Termékvonalanként nőtt. A 8 átnézett fájl és "
                              "az 5 tétel, az 1. sor, a 10 nap. A BÁCS-KISKUN ÉSZAK csökkent, "
                              "a KÁLÓ-MEGYE nem.")
        self.assertEqual(stats["fixed"]["BÖRCS-KISKUN"], "BÁCS-KISKUN")
        # a form a source writes stays; a name two sources' names are near stays
        self.assertEqual(spelling.check("A permei listája.", "Hungarian",
                                        "a permei listája")[0], "A permei listája.")
        names = "BÁCS-KISKUN, BÖCS-KISKUN"
        self.assertEqual(spelling.check("A BÖRCS-KISKUN csökkent.", "Hungarian", names)[0],
                         "A BÖRCS-KISKUN csökkent.")

    def test_a_long_capitalised_verb_inside_a_sentence_is_checked(self):
        # 44/5 (AF7, chat UC29 "10:20-kor Rozgitette", UC15 "Ténylegénybült"): a name
        # inside a sentence stays unchecked, a garbled verb goes to the correction
        text = ("A labor 10:20-kor Rozgitette a mintát, a költség Ténylegénybült. "
                "Kovács Annamária és Marianne jóváhagyta.")
        words = spelling.words_of(text)
        self.assertIn("Rozgitette", words)
        self.assertIn("Ténylegénybült", words)
        self.assertNotIn("Annamária", words)
        self.assertNotIn("Marianne", words)
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"Rozgitette": "rögzítette", "Ténylegénybült": "Ténylegénybült"}))
        self.assertIn("10:20-kor Rögzítette", out)
        self.assertEqual(stats["unknown"], ["Rozgitette", "Ténylegénybült"])

    def test_an_english_inflected_word_in_a_hungarian_sentence_is_translated(self):
        # 44/5 (AF7, .60 XLSX and PDF chats): one English word alone
        text = ("Az aggregated adatok szerint az accessories kategória nőtt, az addresses "
                "összeget nem találtam, a legnagyobb absolute csökkenés a délié.")
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"aggregated": "összesített", "accessories": "kiegészítők",
             "addresses": "címek", "absolute": "abszolút"}))
        self.assertEqual(out, "Az összesített adatok szerint a kiegészítők kategória nőtt, "
                              "a címek összeget nem találtam, a legnagyobb abszolút "
                              "csökkenés a délié.")
        self.assertEqual(stats["foreign"], ["absolute", "accessories", "addresses",
                                            "aggregated"])
        # without a model nothing is guessed; a word the sources write stays unasked
        self.assertEqual(spelling.check(text, "Hungarian")[0], text)
        _, stats = spelling.check(text, "Hungarian", "aggregated accessories addresses "
                                  "absolute", ask=self.ask({}))
        self.assertNotIn("foreign", stats or {})

    def test_the_dictionary_s_certain_fix_when_the_model_kept_the_word(self):
        # 42/7 (AE8): the model gave the misspelt word back as it was
        text = "A mennyiségcökkenés 12,5%."
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"mennyiségcökkenés": "mennyiségcökkenés"}))
        self.assertEqual(out, "A mennyiségcsökkenés 12,5%.")

    def test_another_language_s_words_go_to_the_model_to_translate(self):
        # 42/7 (AE17, real files): a Turkish word, an English stem with a Hungarian ending
        # and an English word the Hungarian dictionary rejects
        text = "A minta observationlódik, a lista hazır, az állapot observable."
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"observationlódik": "megfigyelődik", "hazır": "kész",
             "observable": "megfigyelhető"}))
        self.assertEqual(out, "A minta megfigyelődik, a lista kész, az állapot "
                              "megfigyelhető.")
        self.assertEqual(stats["foreign"], ["hazır", "observable", "observationlódik"])
        user = self.asked[0][1]
        self.assertIn('"hazır"', user)
        self.assertIn("an English stem with a Hungarian ending", user)
        # without a model nothing is guessed
        self.assertEqual(spelling.check(text, "Hungarian")[0], text)
        # an English sentence and a bracketed data value stay unasked
        quoted = ("Az eltérés típusa mennyiségi (observable). A forrás szerint: "
                  "the state is observable. Rácz Ottó's state is observable. Az összes "
                  "hiba: no_receipt, observable, no_order. Ellenőrzött az observable oszlop.")
        _, stats = spelling.check(quoted, "Hungarian", ask=self.ask({}))
        self.assertNotIn("foreign", stats or {})

    def test_an_unaccented_word_takes_the_spelling_the_sources_write(self):
        # 41/5 (AD9, demo 01 "| Felelos |": three accent-only suggestions)
        text = "| Feladat | Felelos |\n|---|---|\n| Bérszámfejtés | Kovács Anna |\n"
        out, stats = spelling.check(text, "Hungarian", "Felelős: Kovács Anna")
        self.assertIn("| Felelős |", out)
        self.assertEqual(stats["fixed"], {"Felelos": "Felelős"})
        self.assertEqual(spelling.check(text, "Hungarian", "Kovács Anna")[0], text)

    def test_a_real_word_one_letter_off_the_request_s_term_goes_to_the_model(self):
        # 41/5 (AD9, UC04 "Elérésmátrix" for the request's "eltérésmátrix"): the dictionary
        # takes it; the model is asked whether the term was meant, and only it decides
        text = "## Elérésmátrix\nA táblázat a szerződések eltéréseit mutatja."
        request = "Készíts eltérésmátrixot a szerződésekről."
        out, stats = spelling.check(text, "Hungarian", request, ask=self.ask(
            {"Elérésmátrix": "Eltérésmátrix"}))
        self.assertTrue(out.startswith("## Eltérésmátrix\n"))
        self.assertEqual(stats["near"], {"Elérésmátrix": "Eltérésmátrix"})
        self.assertIn('the request or a source writes "Eltérésmátrix"', self.asked[0][1])
        for reply in ({"Elérésmátrix": "Elérésmátrix"}, {"Elérésmátrix": "Mátrix"},
                      RuntimeError("busy")):
            out, _ = spelling.check(text, "Hungarian", request, ask=self.ask(reply))
            self.assertEqual(out, text)
        # no such term: no call at all
        self.asked = []
        self.assertEqual(spelling.check(text, "Hungarian", "Készíts mátrixot.",
                                        ask=self.ask({}))[0], text)
        self.assertEqual(self.asked, [])

    def test_mark_off_other_languages_and_foreign_text(self):
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            text, stats = spelling.check(ANSWER, "Hungarian", ask=self.ask({}))
        self.assertEqual((text, self.asked), (ANSWER, []))
        self.assertEqual(spelling.label(stats), "(spelling: 6 unknown)")
        for value in ("off", "on", ""):
            with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": value}):
                self.assertEqual(spelling.check(ANSWER, "Hungarian")[1], None)
        self.assertEqual(spelling.check(ANSWER, "English", ask=self.ask({}))[1], None)
        self.assertEqual(len(Stub.calls), 1)
        # mostly unknown words: a text in another language, left alone
        with patch.object(spelling, "MIN_UNKNOWN_SKIP", 3):
            text, stats = spelling.check("költséexport ellenőrizzi fájlat pótszámla rendben",
                                         "Hungarian", ask=self.ask({}))
        self.assertIn("skipped", stats)
        self.assertEqual(self.asked, [])

    def test_a_verb_form_the_dictionary_takes_wrongly_is_set_right(self):
        # 35/4 (34/6): hu_HU takes "Javasolom"; "javasolja" and a quoted form stay
        text = ("Javasolom a cserét, és a csapat is javasolja. Érezem a súlyát, "
                "„javasolom” idézve, és elemezi a fájlat.")
        out, stats = spelling.check(text, "Hungarian", ask=self.ask({"fájlat": "fájlt"}))
        self.assertEqual(out, "Javaslom a cserét, és a csapat is javasolja. Érzem a súlyát, "
                              "„javasolom” idézve, és elemzi a fájlt.")
        self.assertEqual(stats["fixed"], {"Javasolom": "Javaslom", "Érezem": "Érzem",
                                          "elemezi": "elemzi", "fájlat": "fájlt"})
        self.assertNotIn("Javasolom", Stub.calls[0]["words"])
        # without the dictionary too; mark only names them; a source's form stays
        Stub.available = False
        self.assertEqual(spelling.check("Javasolom.", "Hungarian")[0], "Javaslom.")
        Stub.available = True
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            out, stats = spelling.check("Javasolom.", "Hungarian")
        self.assertEqual((out, stats["unknown"]), ("Javasolom.", ["Javasolom"]))
        self.assertEqual(spelling.check("Javasolom.", "Hungarian", "javasolom")[0],
                         "Javasolom.")

    def test_a_word_the_dictionary_lacks_keeps_its_accents(self):
        # 47/2 (AG7, UC04): hu_HU's one accent-only suggestion of "lazasodása" is another
        # word; the word is not checked, and "lázasodása" stays too
        text = "A fizetési fegyelem lazasodása és a beteg lázasodása."
        out, stats = spelling.check(text, "Hungarian", ask=self.ask({}))
        self.assertEqual(out, text)
        self.assertFalse(any("lazasodása" in call.get("words", ()) for call in Stub.calls))
        self.assertFalse((stats or {}).get("fixed"))

    def test_a_long_compound_gets_the_hyphen_of_the_6_3_rule(self):
        # 35/4 (34/6): "börtönkapcsolattartó"; the model's own hyphen went wrong
        text = ("A börtönkapcsolattartóval egyeztet a labdarúgóvilágbajnokság előtt a "
                "tűzvédelmiszakértő.")
        reply = {"labdarúgóvilágbajnokság": "labdarúgó-világbajnokság",
                 "tűzvédelmiszakértő": "tűzvédelmi-szakértő"}
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(reply))
        self.assertEqual(out, "A börtön-kapcsolattartóval egyeztet a labdarúgó-világbajnokság "
                              "előtt a tűzvédelmiszakértő.")
        self.assertEqual(stats["kept"], ["tűzvédelmiszakértő"])
        self.assertTrue(Stub.calls[0]["hyphen"])
        # one spelling: no model call for it; several: the model picks one of them
        user = self.asked[0][1]
        self.assertNotIn('"börtönkapcsolattartóval"', user)
        self.assertIn("one of: labdarúgó-világbajnokság, labdarúgóvilág-bajnokság", user)
        # a hyphen the rule does not give is no correction
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"labdarúgóvilágbajnokság": "labdarúgóvi-lágbajnokság"}))
        self.assertIn("a labdarúgóvilágbajnokság előtt", out)
        self.assertIn("A börtön-kapcsolattartóval", out)

    def test_a_word_glued_to_a_code_and_two_words_run_together(self):
        # test 10 (Z8, UC04): "9HV-IP200-eshetet", "javintézkedések"
        text = ("A 9HV-IP200-eshetet és az UC03-ban, az IP200-asokat, a 10-szeresére "
                "nőtt tételt javintézkedések követik.")
        self.assertEqual(spelling.words_of(text), ["eshetet", "nőtt", "tételt",
                                                   "javintézkedések", "követik"])
        out, stats = spelling.check(text, "Hungarian", ask=self.ask(
            {"eshetet": "esetet", "javintézkedések": "javító intézkedések"}))
        self.assertEqual(out, "A 9HV-IP200-esetet és az UC03-ban, az IP200-asokat, a "
                              "10-szeresére nőtt tételt javító intézkedések követik.")
        self.assertEqual(stats["fixed"], {"eshetet": "esetet",
                                          "javintézkedések": "javító intézkedések"})
        # two words of another meaning, or one the dictionary rejects: no correction
        # (40/5: "javintézkedések" is the box's own fix now; another glued word)
        text = text.replace("javintézkedések", "karbintézkedések")
        for reply in ({"karbintézkedések": "rossz intézkedések"},
                      {"karbintézkedések": "karbintézkedések után"},
                      {"karbintézkedések": "eshetet intézkedések"}):
            with patch.dict(MISSPELT, {"karbintézkedések": ["karbantartási"]}):
                out, _ = spelling.check(text, "Hungarian", ask=self.ask(reply))
            self.assertIn(" karbintézkedések ", out)
        out, _ = spelling.check(text.replace("karb", "jav"), "Hungarian",
                                ask=self.ask({"javintézkedések": "rossz intézkedések"}))
        self.assertIn(" javító intézkedések ", out)

    def test_a_full_stop_glued_inside_a_sentence(self):
        # test 10 (Z8, Matrix M1-4): "2026-ban.decemberre"
        text = ("A zárás 2026-ban.decemberre, a riport 2026.decemberben készül; "
                "a fájl: UC03-ban.docx, és 12.decemberre.")
        out, stats = spelling.check(text, "Hungarian")
        self.assertEqual(out, "A zárás 2026-ban decemberre, a riport 2026. decemberben "
                              "készül; a fájl: UC03-ban.docx, és 12.decemberre.")
        self.assertEqual(stats["fixed"], {"2026-ban.decemberre": "2026-ban decemberre",
                                          "2026.decemberben": "2026. decemberben"})
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            out, stats = spelling.check(text, "Hungarian")
        self.assertEqual(out, text)
        self.assertIn("2026-ban.decemberre", stats["unknown"])

    def test_a_full_stop_after_a_colon_or_comma_is_a_stray_mark(self):
        # 39/4 (AB7, Matrix M1-4): "Megjegyzés:.decemberben"
        text = ("Megjegyzés:.decemberben nincs adat; a tételek,.amelyek hiányoznak;. "
                "Lásd: ... és a 10:.30 meg az M1-4:.x marad.")
        out, stats = spelling.check(text, "Hungarian")
        self.assertEqual(out, "Megjegyzés: decemberben nincs adat; a tételek, amelyek "
                              "hiányoznak; Lásd: ... és a 10:.30 meg az M1-4:.x marad.")
        self.assertEqual(set(stats["fixed"].values()), {": ", ", ", "; "})
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            self.assertEqual(spelling.check(text, "Hungarian")[0], text)
        # every language with a dictionary, not only Hungarian
        self.assertEqual(spelling.check("Hinweis:.im Dezember", "German")[0],
                         "Hinweis: im Dezember")

    def test_a_made_up_word_after_a_unit_and_a_slash_goes(self):
        # 39/4 (AB7, Matrix M5-4): "4 950 000 Ft/oszlallag"; the model could not fix it
        text = "Mindhárom utalás 4 950 000 Ft/oszlallag, a díj 12 Ft/db. Az oszlallag marad."
        out, stats = spelling.check(text, "Hungarian", ask=self.ask({"oszlallag": "oszlallag"}))
        self.assertEqual(out, "Mindhárom utalás 4 950 000 Ft, a díj 12 Ft/db. Az oszlallag "
                              "marad.")
        self.assertEqual(stats["fixed"], {" Ft/oszlallag": " Ft"})
        self.assertEqual(stats["kept"], [])
        # a correction the dictionary takes is used instead
        out, _ = spelling.check(text, "Hungarian", ask=self.ask({"oszlallag": "oszlallal"}))
        self.assertIn("4 950 000 Ft/oszlallal", out)
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            self.assertIn("Ft/oszlallag", spelling.check(text, "Hungarian")[0])

    def test_the_box_s_own_fixes(self):
        # 40/5 (AC8): CP-5 "javintézkedések" kept by the model, "az HV-IP200", UC14
        # "consistency-ellenőrzés", Matrix M5-4 "bejelentésről,Suspicious"
        text = ("Az HV-IP200 javintézkedéseit és a Javintézkedések listáját a "
                "consistency-ellenőrzés után az IP300 és a UC14 mellett az F-12 és az "
                "Hegyalja is írja a bejelentésről,Suspicious Activity Report szerint; "
                "a „javintézkedés” idézet, az 1,5 és a `a,b` marad.")
        out, stats = spelling.check(text, "Hungarian", ask=self.ask({}))
        self.assertEqual(out, "A HV-IP200 javító intézkedéseit és a Javító intézkedések "
                              "listáját a konzisztencia-ellenőrzés után az IP300 és az UC14 "
                              "mellett az F-12 és az Hegyalja is írja a bejelentésről, "
                              "Suspicious Activity Report szerint; a „javintézkedés” idézet, "
                              "az 1,5 és a `a,b` marad.")
        self.assertIn("javintézkedéseit", stats["fixed"])
        # a source's own spelling stays; mark only reports
        self.assertIn("javintézkedéseit", spelling.check(
            "A javintézkedéseit.", "Hungarian", "javintézkedéseit")[0])
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "mark"}):
            out, stats = spelling.check(text, "Hungarian")
        self.assertEqual(out, text)
        self.assertIn("Az ", stats["unknown"])

    def test_a_capitalised_word_run_on_to_a_hungarian_word_takes_its_space(self):
        # 50/10 (Matrix "készítettSuspicious"); an identifier or a name stays
        text = "A jelentést készítettSuspicious Activity néven, a isActive mező és a `készítettSuspicious` marad."
        out, _ = spelling.check(text, "Hungarian", ask=self.ask({}))
        self.assertEqual(out, "A jelentést készített Suspicious Activity néven, a isActive "
                              "mező és a `készítettSuspicious` marad.")

    def test_a_foreign_slip_takes_the_model_s_translation(self):
        # 40/5 (AC8, UC35 "bisa"): no Hungarian word, far from its translation
        text = "A riport alapján a csapat bisa teljesíteni a határidőt."
        with patch.dict(MISSPELT, {"bisa": ["bisz"]}):
            out, stats = spelling.check(text, "Hungarian", ask=self.ask({"bisa": "tudja"}))
        self.assertEqual(out, "A riport alapján a csapat tudja teljesíteni a határidőt.")
        self.assertIn("another language", self.asked[0][1])
        self.assertEqual(stats["fixed"], {"bisa": "tudja"})
class LlmTest(Base):
    def test_a_word_without_its_accents_gets_the_dictionary_s_only_spelling(self):
        # test 10 (33/6, UC39): "szamlazas", "Konyvelt" in an accented answer, a table cell
        # too; "ertek" has two accented forms; a source's own label or identifier stays
        text = ("A szamlazas szerint a tétel állapota konyvelt, az ertek 4 [#1].\n"
                "| Tétel | Állapot |\n|---|---|\n| EF-02 | Konyvelt |\n")
        out, stats = spelling.check(text, "Hungarian", "konyvelt_tetel_db: 4")
        self.assertEqual(out, "A számlázás szerint a tétel állapota könyvelt, az ertek 4 "
                              "[#1].\n| Tétel | Állapot |\n|---|---|\n| EF-02 | Könyvelt |\n")
        self.assertEqual(stats["fixed"], {"szamlazas": "számlázás", "Konyvelt": "Könyvelt",
                                          "konyvelt": "könyvelt"})
        self.assertEqual(self.asked, [])
        out, _ = spelling.check(text, "Hungarian", "Állapot: Konyvelt, konyvelt")
        self.assertIn("állapota konyvelt", out)
        self.assertIn("| Konyvelt |", out)
        self.assertIn("A számlázás", out)
        with patch.dict(os.environ, {"ADAPTER_SPELLCHECK": "on"}):
            self.assertEqual(spelling.check(text, "Hungarian")[0], text)
        # a German word of a cell, a source's stem with a Hungarian ending (the 33/6 scan)
        text = "A hiba a lotokra vonatkozik.\n| Gép | Javítás |\n|---|---|\n| CNC-5 | " \
            "Sensor justiert |\n"
        self.assertEqual(spelling.check(text, "Hungarian", "Lot: L2407")[0], text)
        self.assertIn("lótokra", spelling.check(text, "Hungarian", "L2407")[0])

    def test_a_chat_answer_is_corrected_with_a_short_json_call(self):
        calls = []

        def chat_call(system, user, *args, **kwargs):
            calls.append(kwargs)
            if kwargs.get("response_format") == "json":
                return json.dumps({"ellenőrizzi": "ellenőrizze"}), 5, 10 ** 9
            return "Kérem, ellenőrizzi a számlát [#1].", 50, 10 ** 9
        with patch.object(llm, "_chat_call", chat_call), \
                patch.dict(os.environ, {"ADAPTER_SMOOTH": "off"}), \
                patch.object(llm, "GENERATE", "on"):
            answer, backend = llm.generate("Mit tegyek a számlával?", [
                {"text": "A számla rendben.", "source_path": "/d/a.txt", "chunk_id": "1"}],
                lang="Hungarian")
        self.assertEqual(answer, "Kérem, ellenőrizze a számlát [#1].")
        self.assertIn("(spelling: 1 fixed)", backend)
        self.assertEqual(calls[-1]["num_predict"], spelling.NUM_PREDICT)
        self.assertEqual(calls[-1]["sampling"], {"temperature": 0})
        self.assertFalse(calls[-1]["stream"])

    def test_a_broken_sentence_of_a_chat_answer_is_smoothed(self):
        # test 10 (33/6, leadvédelem): "érdemes mielőtt intéznie"
        calls = []

        def chat_call(system, user, *args, **kwargs):
            calls.append(kwargs)
            if kwargs.get("num_predict") == answer_guard.SMOOTH_PREDICT:
                return json.dumps({"fixes": [{"n": 1, "text": (
                    "Ha a határidő közeleg, érdemes mielőbb intézni a bejelentést [#1].")}]},
                    ensure_ascii=False), 5, 10 ** 9
            return "Ha a határidő közeleg, érdemes mielőtt intéznie a bejelentést [#1].", \
                50, 10 ** 9
        with patch.object(llm, "_chat_call", chat_call), \
                patch.object(llm, "GENERATE", "on"):
            answer, backend = llm.generate("Mit tegyek?", [
                {"text": "A bejelentés határideje 60 nap.", "source_path": "/d/a.txt",
                 "chunk_id": "1"}], lang="Hungarian")
        self.assertEqual(answer, "Ha a határidő közeleg, érdemes mielőbb intézni a "
                                 "bejelentést [#1].")
        self.assertIn(llm.SMOOTHED_LABEL % 1, backend)
        self.assertEqual((calls[-1]["sampling"], calls[-1]["response_format"]),
                         ({"temperature": 0}, "json"))
        with patch.object(llm, "_chat_call", chat_call), \
                patch.dict(os.environ, {"ADAPTER_SMOOTH": "no"}), \
                patch.object(llm, "GENERATE", "on"):
            answer, _ = llm.generate("Mit tegyek?", [
                {"text": "A bejelentés határideje 60 nap.", "source_path": "/d/a.txt",
                 "chunk_id": "1"}], lang="Hungarian")
        self.assertIn("mielőtt intéznie", answer)

    def test_a_smoothing_that_does_not_fit_its_budget_keeps_the_answer(self):
        # 35/5 (X38/X40): 46-139 s on a busy GPU; the guarded answer goes out as it is
        budgets = []

        def chat_call(system, user, *args, **kwargs):
            if kwargs.get("num_predict") == answer_guard.SMOOTH_PREDICT:
                budgets.append(gpu_gate.remaining())
                raise socket.timeout("timed out")
            return "Ha a határidő közeleg, érdemes mielőtt intéznie a bejelentést [#1].", \
                50, 10 ** 9
        with patch.object(llm, "_chat_call", chat_call), \
                patch.dict(os.environ, {"ADAPTER_SMOOTH_BUDGET": "12"}), \
                patch.object(llm, "GENERATE", "on"), \
                patch("sys.stderr", new_callable=io.StringIO) as err:
            answer, backend = llm.generate("Mit tegyek?", [
                {"text": "A bejelentés határideje 60 nap.", "source_path": "/d/a.txt",
                 "chunk_id": "1"}], lang="Hungarian")
        self.assertIn("mielőtt intéznie", answer)
        self.assertNotIn(llm.SMOOTHED_LABEL % 1, backend)
        self.assertTrue(0 < budgets[0] <= 12)
        self.assertIn("smoothing skipped: not done within its 12s budget", err.getvalue())

    def test_the_smoothing_budget_falls_back_to_its_default(self):
        for raw in ("", "abc", "2", "601"):
            with patch.dict(os.environ, {"ADAPTER_SMOOTH_BUDGET": raw}), \
                    patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(answer_guard.smooth_budget(), answer_guard.SMOOTH_BUDGET)
        with patch.dict(os.environ, {"ADAPTER_SMOOTH_BUDGET": " 90 "}):
            self.assertEqual(answer_guard.smooth_budget(), 90)

    def test_a_word_the_spelling_check_kept_is_named_to_the_sentence_reading(self):
        # 34/6 (.52 M2-1): the model kept "pótszámla" (here: unknown) as a compound
        users = []

        def chat_call(system, user, *args, **kwargs):
            if kwargs.get("num_predict") == answer_guard.SMOOTH_PREDICT:
                users.append(user)
                return json.dumps({"fixes": []}), 5, 10 ** 9
            if kwargs.get("response_format") == "json":
                return json.dumps({"pótszámla": "pótszámla"}), 5, 10 ** 9
            return "A pótszámla kiállítása után a tétel lezárható [#1].", 50, 10 ** 9
        with patch.object(llm, "_chat_call", chat_call), \
                patch.object(llm, "GENERATE", "on"):
            llm.generate("Mit tegyek?", [{"text": "A számla rendben.", "source_path":
                                          "/d/a.txt", "chunk_id": "1"}], lang="Hungarian")
        self.assertIn("these words: pótszámla (sentence 1)", users[0])


class ReportTest(Base):
    def test_the_editors_text_is_corrected_not_the_tables(self):
        report = {"lang": "hu", "editor": {"status": "written"}, "title": "Összerzés",
                  "summary": "A költséexport alapján.",
                  "sections": [{"heading": "Eltérés", "text": "Kérem, ellenőrizzi.",
                                "tables": ["t1"]}],
                  "tables": [{"name": "fájlat", "columns": ["pótszámla"]}]}
        result = {"request": "Készíts kimutatást", "tables": []}
        replies = []

        def model(system, user, num_predict=None, timeout=None, sampling=None):
            replies.append((num_predict, sampling))
            return {"content": json.dumps({"Összerzés": "Összegzés",
                                           "költséexport": "költségexport",
                                           "ellenőrizzi": "ellenőrizze"})}
        task_report._spell(report, result, model)
        self.assertEqual((report["title"], report["summary"], report["sections"][0]["text"]),
                         ("Összegzés", "A költségexport alapján.", "Kérem, ellenőrizze."))
        self.assertEqual(report["tables"], [{"name": "fájlat", "columns": ["pótszámla"]}])
        self.assertEqual(set(report["editor"]["spelling"]["fixed"]),
                         {"költséexport", "Összerzés", "ellenőrizzi"})
        self.assertEqual(replies, [(spelling.NUM_PREDICT, {"temperature": 0})])

    def test_the_labels_the_editor_translated_are_checked_too(self):
        # 41/5 (AD9, UC04 "Elterési szint", "Összoglaló"): the editor's table name, column
        # label, code and control rule; a source's header and the box's own label stay
        report = {"lang": "hu", "editor": {"status": "written"}, "title": "Mátrix",
                  "summary": "Elterési szint a forrásokból.", "sections": [],
                  "tables": [{"name": "Összoglaló", "columns": ["Elterési szint", "fájlat",
                                                                 "pótszámla"]}],
                  "codes": {"magas": "Elterési magas"},
                  "controls": [{"rule": "Elterési szint kitöltve"}]}
        table = report["tables"][0]
        labels = [(table, "name", None), (table, "columns", 0), (report, "codes", "magas"),
                  (report["controls"][0], "rule", None)]
        result = {"request": "Készíts mátrixot", "tables": []}

        def model(system, user, num_predict=None, timeout=None, sampling=None):
            return {"content": "{}"}
        task_report._spell(report, result, model, labels=labels)
        self.assertEqual(table, {"name": "Összefoglaló", "columns": [
            "Eltérési szint", "fájlat", "pótszámla"]})
        self.assertEqual(report["codes"], {"magas": "Eltérési magas"})
        self.assertEqual(report["controls"][0]["rule"], "Eltérési szint kitöltve")
        # the summary's word is no longer let through as a label's
        self.assertEqual(report["summary"], "Eltérési szint a forrásokból.")
        # without the editor's labels the table stays as it is
        report["tables"][0] = {"name": "Összoglaló", "columns": ["Elterési szint"]}
        task_report._spell(report, result, model)
        self.assertEqual(report["tables"][0], {"name": "Összoglaló",
                                               "columns": ["Elterési szint"]})

    def test_the_notes_and_questions_are_checked_too(self):
        # test 10 (Z8, UC04): "javintézkedések" in a note under the matrix
        report = {"lang": "hu", "editor": {"status": "written"}, "title": "Mátrix",
                  "summary": "", "sections": [], "tables": [],
                  "assumptions": ["A javintézkedések a forrásból hiányoznak."],
                  "not_covered": ["Az eshetet nem vizsgáltam."],
                  "open_questions": [{"question": "Kérem, ellenőrizzi a dátumot?"}]}
        result = {"request": "Készíts mátrixot", "tables": []}

        def model(system, user, num_predict=None, timeout=None, sampling=None):
            return {"content": json.dumps({"javintézkedések": "javító intézkedések",
                                           "eshetet": "esetet",
                                           "ellenőrizzi": "ellenőrizze"},
                                          ensure_ascii=False)}
        task_report._spell(report, result, model)
        self.assertEqual(report["assumptions"], ["A javító intézkedések a forrásból hiányoznak."])
        self.assertEqual(report["not_covered"], ["Az esetet nem vizsgáltam."])
        self.assertEqual(report["open_questions"][0]["question"], "Kérem, ellenőrizze a dátumot?")
    def test_the_letter_s_english_words_and_broken_sentences_are_fixed(self):
        # test 10 (33/6, CP-5): the task mode's cover letter
        report = {"lang": "hu", "editor": {"status": "written"}, "title": "Kísérőlevél",
                  "summary": "", "sections": [{"heading": "", "tables": [], "text": (
                      "A percállomány needed a zárás előtt [#1]. Jelen leveled a "
                      "hiányosságokról szól, ezért a pótlást az alábbiakban kísérlem meg.")}],
                  "tables": [], "assumptions": [], "not_covered": [], "open_questions": []}
        result = {"request": "Írj kísérőlevelet", "tables": []}
        replies = []

        def model(system, user, num_predict=None, timeout=None, sampling=None):
            replies.append(num_predict)
            if "SENTENCES" in user:
                return {"content": json.dumps({"fixes": [{"n": 2, "text": (
                    "Ez a levél a hiányosságokról szól, ezért a pótlásukat az alábbiakban "
                    "kérem.")}]}, ensure_ascii=False)}
            return {"content": json.dumps({"needed": "szükséges"}, ensure_ascii=False)}
        task_report._fix_english(report, result, model=model)
        task_report._spell(report, result, model)
        self.assertEqual(report["sections"][0]["text"], (
            "A percállomány szükséges a zárás előtt [#1]. Ez a levél a hiányosságokról "
            "szól, ezért a pótlásukat az alábbiakban kérem."))
        self.assertEqual(report["editor"]["smoothed"], 1)
        self.assertEqual(replies, [spelling.NUM_PREDICT, answer_guard.SMOOTH_PREDICT])

    def test_a_report_smoothing_out_of_its_budget_keeps_the_text(self):
        # 35/5: the report's smoothing waited for the GPU first (up to 240 s), then ran
        text = "Jelen leveled a hiányosságokról szól, ezért a pótlást az alábbiakban kísérlem meg."
        report = {"lang": "hu", "editor": {"status": "written"}, "title": "Kísérőlevél",
                  "summary": "", "sections": [{"heading": "", "tables": [], "text": text}],
                  "tables": [], "assumptions": [], "not_covered": [], "open_questions": []}
        budgets = []

        def model(system, user, num_predict=None, timeout=None, sampling=None):
            if "SENTENCES" in user:
                budgets.append(gpu_gate.remaining())
                raise gpu_gate.OutOfTime("no GPU turn within the budget")
            return {"content": "{}"}
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            task_report._spell(report, {"request": "Írj kísérőlevelet", "tables": []}, model)
        self.assertEqual(report["sections"][0]["text"], text)
        self.assertNotIn("smoothed", report["editor"])
        self.assertTrue(0 < budgets[0] <= answer_guard.SMOOTH_BUDGET)
        self.assertIn("report smoothing skipped", err.getvalue())


if __name__ == "__main__":
    unittest.main()
