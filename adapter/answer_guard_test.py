"""The checks of a model's visible text: foreign scripts, the prompt's labels, a cut answer.

  Push-Location adapter; python -m unittest answer_guard_test; Pop-Location
"""
import json
import re
import unittest

import answer_guard as guard


class ForeignScriptTest(unittest.TestCase):
    def test_a_chinese_word_in_a_hungarian_sentence_is_marked(self):
        text = "Ez két\u5bf9\u4e0d\u540c forrásból jön, és \u4e3a\u4f55 nem?"
        self.assertEqual(guard.mark_foreign(text, "forrás"),
                         ("Ez két […] forrásból jön, és […] nem?", 2))

    def test_a_quotation_of_a_source_in_its_own_script_stays(self):
        allowed = guard.allowed_text("Hol az iroda?", [{"text": "Iroda: \u5317\u4eac, "
                                                                 "\u041c\u043e\u0441\u043a\u0432\u0430"}])
        text = "Az iroda: \u5317\u4eac [#1] és \u041c\u043e\u0441\u043a\u0432\u0430 [#1]."
        self.assertEqual(guard.foreign_runs(text, allowed), [])
        self.assertEqual(guard.mark_foreign(text + " \u4ee5\u53ca", allowed)[1], 1)

    def test_greek_symbols_are_not_a_foreign_script(self):
        self.assertFalse(guard.has_foreign("Δ: +26 552 736 HUF, Σ = 3"))

    def test_only_the_latin_answer_languages_are_checked(self):
        self.assertTrue(guard.checked("Hungarian", "Mi a határidő?"))
        self.assertTrue(guard.checked("", "Mi a határidő?"))
        self.assertFalse(guard.checked("", "\u622a\u6b62\u65e5\u671f\u662f\u4ec0\u4e48?"))
        self.assertFalse(guard.checked("Hungarian", "Hogy mondják kínaiul, hogy köszönöm?"))
        self.assertTrue(guard.checked("Hungarian", "Hány darab rendelés volt?"))

    def test_a_marker_reads_its_sources_once_and_counts_a_repeated_text_once(self):
        calls = []
        mark = guard.Marker(lambda: calls.append(1) or "Partner: \u5317\u4eac")
        self.assertEqual(mark("Nincs idegen írás."), "Nincs idegen írás.")
        self.assertEqual(calls, [])
        title = "Összesítés\u5408\u8ba1"
        self.assertEqual(mark(title), "Összesítés […]")
        self.assertEqual(mark(title), "Összesítés […]")
        self.assertEqual(mark("\u5317\u4eac Kft."), "\u5317\u4eac Kft.")
        self.assertEqual(mark.count, 1)
        mark("Össz\u5408\u8ba1", each=True)
        mark("Össz\u5408\u8ba1", each=True)
        mark("Szöveg\u540c\u7406", counted=False)
        self.assertEqual((mark.count, calls), (3, [1]))
        self.assertTrue(guard.is_foreign_note(guard.foreign_note("German", 3)))
        self.assertFalse(guard.is_foreign_note("Megjegyzés: a műszak 480 perc."))


class MixedLanguageTest(unittest.TestCase):
    def test_function_word_markers_do_not_overlap_languages(self):
        seen = {}
        for lang, markers in guard._MIX_MARKERS.items():
            for marker in markers:
                self.assertNotIn(marker, seen, (marker, seen.get(marker), lang))
                seen[marker] = lang

    def test_customer_language_slips_in_prose_and_table_cells(self):
        cases = (
            ("285-h\u00f6z sikeresen amount was read", "Hungarian", ("was",)),
            ("Ez az eredm\u00e9ny therefore now \u00e9rv\u00e9nyes.", "Hungarian",
             ("therefore", "now")),
            ("Das ist gut, but therefore falsch", "German", ("therefore",)),
            ("| Another partner has an active lead protection for that customer |",
             "German", ("has", "for", "that")),
            ("Ez most nicht jetzt az eredm\u00e9ny.", "Hungarian", ("nicht", "jetzt")),
            ("Telep\u00edt\u00e9s now", "English", ("Telep\u00edt\u00e9s",)),
            ("Telep\u00edt\u00e9s jetzt", "German", ("Telep\u00edt\u00e9s",)),
        )
        for text, lang, expected in cases:
            with self.subTest(text=text):
                found = [item.lower() for item in guard.mixed_words(text, lang)]
                self.assertTrue(all(word.lower() in found for word in expected), (text, found))

    def test_german_was_is_not_an_english_switch(self):
        self.assertEqual(guard.mixed_words("Was wird aktualisiert, und was wird geprüft?",
                                           "German"), [])

    def test_orphaned_bracketed_fragment_is_a_fault(self):
        text = "K17: [, de ez csak a k\u00e9sz\u00fcl\u00e9kre vonatkozik, az adatt\u00e1rol\u00f3ra nem]"
        self.assertIn("[orphaned fragment]", guard.mixed_words(text, "Hungarian"))

    def test_source_quotes_product_names_and_technical_terms_are_not_faults(self):
        allowed = 'A forr\u00e1s says "organization-wide lead protection", and the product is "Now AI".'
        for text in ('Az id\u00e9zet: "organization-wide lead protection" [#1].',
                     'A Now AI term\u00e9k neve Now AI.',
                     '| organization-wide lead protection |'):
            self.assertEqual(guard.mixed_words(text, "Hungarian", allowed), [], text)


class InternalLabelTest(unittest.TestCase):
    def test_the_hungarian_label_takes_the_case_ending(self):
        for text, expected in (
                ("Mi áll rendelkezésre a CONTEXT-ben?", "Mi áll rendelkezésre a talált anyagban?"),
                ("A CONTEXT hat személyt tartalmaz [#1].", "A talált anyag hat személyt tartalmaz [#1]."),
                ("hiányzik a CONTEXT-ből", "hiányzik a talált anyagból"),
                ("több CONTEXT-részletben szerepel", "több részletben szerepel"),
                ("A határidő (CONTEXT) olvasható.", "A határidő olvasható.")):
            self.assertEqual(guard.replace_internal(text, "Hungarian"), (expected, 1))

    def test_other_languages_and_a_label_a_source_writes(self):
        self.assertEqual(guard.replace_internal("The CONTEXT covers May.", "English")[0],
                         "The retrieved material covers May.")
        self.assertEqual(guard.replace_internal("Im CONTEXT fehlt es.", "German")[0],
                         "Im Suchbefund fehlt es.")
        self.assertEqual(guard.replace_internal("A CONTEXT mező üres.", "Hungarian",
                                                "Mezők: CONTEXT, NAME"), ("A CONTEXT mező üres.", 0))
        self.assertEqual(guard.replace_internal("NO-CONTEXT", "English"), ("NO-CONTEXT", 0))

    def test_the_other_labels_of_the_prompt(self):
        for text, lang, expected in (
                ("A SEARCH SCOPE-ban két meghajtó van.", "Hungarian",
                 "A keresési körben két meghajtó van."),
                ("SEARCHED FOLDERS: 05_Gyartas", "Hungarian", "Keresett mappák: 05_Gyartas"),
                ("a SEARCH NOTES szerint üres", "Hungarian", "a keresési megjegyzések szerint üres"),
                ("The SEARCH SCOPE covers one drive.", "English",
                 "The search scope covers one drive."),
                ("Laut SEARCH SCOPE nur ein Laufwerk.", "German",
                 "Laut Suchbereich nur ein Laufwerk.")):
            self.assertEqual(guard.replace_internal(text, lang), (expected, 1))

    def test_the_prompt_words_a_hungarian_answer_took_over(self):
        # test 5 (Q1): "relevant", "searched passages", "taskként", "contents"
        for text, expected in (
                ("Futtassa taskként a kérdést.", "Futtassa feladatként a kérdést."),
                ("Indítsa task-ként, a task-ot jóváhagyhatja.",
                 "Indítsa feladatként, a feladatot jóváhagyhatja."),
                ("Nincs relevant információ.", "Nincs releváns információ."),
                ("A searched passages alapján nincs határidő.",
                 "A talált részletek alapján nincs határidő."),
                ("A passage-ben nincs dátum.", "A részletben nincs dátum."),
                ("Relevant adat nincs.", "Releváns adat nincs."),
                ("A fájl contents része hiányzik.", "A fájl tartalom része hiányzik."),
                ("Table of contents: 1. Bevezető", "Tartalomjegyzék: 1. Bevezető")):
            self.assertEqual(guard.replace_internal(text, "Hungarian")[0], expected)

    def test_other_english_words_paths_and_sourced_words_stay(self):
        for text, allowed in (
                ("A task_list.xlsx és a contents.docx fájl [#1].", ""),
                ("A szerződés relevant clause része [#1].", "Only the relevant clause applies."),
                ("A task force tagjai [#1].", ""),
                ("A Taskként nevű mappa.", "Mappa: Taskként"),
                ("Az irrelevant szó.", "")):
            self.assertEqual(guard.replace_internal(text, "Hungarian", allowed), (text, 0))
        self.assertEqual(guard.replace_internal("No relevant passages were found.", "English"),
                         ("No relevant passages were found.", 0))
        self.assertEqual(guard.replace_internal("Der Vertrag ist relevant.", "German"),
                         ("Der Vertrag ist relevant.", 0))

    def test_the_cut_note_addresses_the_user_formally(self):
        self.assertIn("Kérjen tömörebb választ", guard.trim_cut("Egy", "Hungarian"))
        self.assertIn("Bitten Sie um", guard.trim_cut("Ein", "German"))

    def test_a_degenerate_run_is_collapsed(self):
        # 42/7 (AE18, the .59 chat): ",,,,,,," at a sentence's end and a looping phrase
        text = ("Mindegyike nem árajánlat jellegű tartalmat közvetít,,,,,,,\n"
                "A tételek,,, a számlák és és és és a díjak.\n"
                "A jelentés szerint, szerint, szerint, szerint, szerint, szerint a díj nő.")
        out, count = guard.collapse_degenerate(text)
        self.assertEqual(out, "Mindegyike nem árajánlat jellegű tartalmat közvetít.\n"
                              "A tételek, a számlák és a díjak.\n"
                              "A jelentés szerint a díj nő.")
        self.assertEqual(count, 4)
        # a list naming a value a few times, numbers, a table row, a quote and code stay
        for text in ("Besorolás: magas, magas, magas, alacsony.", "Az ár 1,2,3,4 között.",
                     "| a,,, | b b b |", "Idézet: „x,,,, igen igen igen” [#1].",
                     "```\na,,, b b b\n```", "> a,,, b"):
            self.assertEqual(guard.collapse_degenerate(text), (text, 0), text)

    def test_information_in_a_hungarian_sentence(self):
        # 42/7 (AE6, UC39 chat)
        self.assertEqual(guard.replace_english("A szükséges information hiányzik.",
                                               "Hungarian")[0],
                         "A szükséges információ hiányzik.")

    def test_the_prompts_participle_before_a_hungarian_noun(self):
        # test 6 (V3): "A searched fájlok"
        self.assertEqual(guard.replace_internal("A searched fájlok között nincs ilyen.",
                                                "Hungarian")[0],
                         "A keresett fájlok között nincs ilyen.")
        self.assertEqual(guard.replace_internal("a retrieved részletek szerint", "Hungarian")[0],
                         "a talált részletek szerint")

    def test_english_words_a_full_review_note_wrote_are_no_source(self):
        # test 6 (V3): the per-file answers of a full review are the model's own text; only
        # their quotes are a source's words.
        review = {"origin": "review", "text": 'A fájl válasza: the searched files hold no '
                                              'date\n- deadline "Határidő: 2026-12-08"'}
        allowed = guard.allowed_text("Mi a határidő?", [review])
        self.assertIn("Határidő: 2026-12-08", allowed)
        self.assertNotIn("searched", allowed)
        self.assertEqual(guard.replace_internal("A searched fájlok szerint 2026-12-08.",
                                                "Hungarian", allowed)[0],
                         "A keresett fájlok szerint 2026-12-08.")


class EnglishWordsTest(unittest.TestCase):
    def test_english_words_in_hungarian_sentences(self):
        # test 6 (V3)
        for text, words in (
                ("Kérdés, hogy how minősül a késés.", ["how"]),
                ("A műszakban a váltás nem occurred, ezért nincs adat.", ["occurred"]),
                ("A volume-növekedés 12% [#2].", ["volume"]),
                ("| Tétel | Fő hatás |\n| A | volume-növekedés |", ["volume"]),
                ("A searched fájlok között which szerepel.", ["searched", "which"]),
                # test 8 (X6, Matrix AI): its Hungarian neighbour has no accent
                ("Jelenleg however, a kár nincs lezárva [#2].", ["however"]),
                ("Ennek however oka ismeretlen.", ["however"]),
                # test 8 (X14, UC37 Q2): after a quote, source markers and a comma
                ("Az állapota „teljesítve” [#6][#7], however a hitelszerződés szigorúbb "
                 "(15 napos) határa miatt késett.", ["however"])):
            self.assertEqual(guard.english_words(text), words, text)

    def test_quotes_names_paths_and_source_words_stay(self):
        for text, allowed in (
                ("A „how to apply” szakasz szerint [#1].", ""),
                ("A How To Apply.pdf szerint igen.", ""),
                ("A fájl: reports/the_volume.xlsx szerint.", ""),
                ("> which applies to the volume\nEz az idézet.", ""),
                ("A Volume Discount kedvezmény 5%.", ""),
                ("The contract says which party pays.", ""),
                ("Az ügyfél levele: Dear Anna, the offer and the demo is ready with Győr.", ""),
                ("A szerződés volume-növekedés esetén módosul.", "volume-növekedés esetén"),
                ("A nem occurred jelölésű sorok.", "Státusz: nem occurred"),
                ("A nem [#1], occurred jelölésű sorok.", "Státusz: nem occurred"),
                ("Az árbevétel (revenue) nőtt [#1].", ""),
                ("| SOP-015 | Hegedűs Anna, Sárközi Dóra — both valid |", ""),
                ("A műszak volt, a minősül.", "")):
            self.assertEqual(guard.english_words(text, allowed), [], text)

    def test_connectives_left_in_a_hungarian_answer_are_replaced(self):
        # test 8 (X14): the second call wrote "however" again
        text = ("Az állapota „teljesítve” [#6][#7], however a határidő miatt késett.\n"
                "A bejelentés szerint however a QC nem felelt meg [#2]. The report and the "
                "log agree.\n> however a forrás szerint\n„a teszt however a” [#3]\n"
                "```\nhogy however\n```")
        out, count = guard.replace_english(text, "Hungarian")
        self.assertEqual(count, 2)
        self.assertEqual(out.split("\n")[:2], [
            "Az állapota „teljesítve” [#6][#7], azonban a határidő miatt késett.",
            "A bejelentés szerint azonban a QC nem felelt meg [#2]. The report and the log "
            "agree."])
        self.assertEqual(out.split("\n")[2:], text.split("\n")[2:])
        # a word a source writes, one with no fixed Hungarian word or next to a name in
        # English text, another language
        for text, lang, allowed in (
                ("A státusz szerint however a lezárás.", "Hungarian", "szerint however"),
                ("Kérdés, hogy how minősül.", "Hungarian", ""),
                ("Két telephely: Győr and Budapest [#1].", "Hungarian", ""),
                ("Die Frist however läuft.", "German", "")):
            self.assertEqual(guard.replace_english(text, lang, allowed), (text, 0), text)

    def test_the_rule_names_the_words(self):
        rule = guard.english_rule("Hungarian", ["how", "occurred"])
        self.assertIn("(how, occurred)", rule)
        self.assertIn("in Hungarian", rule)

    def test_english_verbs_with_a_hungarian_suffix(self):
        # test 9 (X32, Matrix M5-4): "requestelni" in a Hungarian answer
        text = ("A bejelentést requestelni kell, a státuszt checkolni.\nA táblát updatelve "
                "approve-olták [#1].\nRequestelni a vezetőtől kell.")
        self.assertEqual(guard.hunglish_words(text), [
            "requestelni", "checkolni", "updatelve", "approve-olták"])
        self.assertEqual(guard.english_words("A bejelentést requestelni kell."),
                         ["requestelni"])
        # Hungarian words, English words and names, quotes, code, file names, sources
        for text, allowed in (
                ("A checklistát teszteltük, csekkolni és fixálni kell, mérgelni fölösleges.",
                 ""),
                ("Az orderek és a reportok rendben, a signal cancelled.", ""),
                ("A Checkol Kft. és a Reportol Zrt. partner.", ""),
                ("„requestelni” szerepel, a request_el.py fut.\n> checkolni\n```\nupdatelni\n"
                 "```", ""),
                ("A kérést requestelni kell.", "a kérést requestelni kell")):
            self.assertEqual(guard.hunglish_words(text, allowed), [], text)

    def test_the_infinitive_of_a_suffixed_english_verb_is_replaced(self):
        out, count = guard.replace_english(
            "A bejelentést requestelni kell, a státuszt checkolni [#1].\nRequestelni a "
            "vezetőtől kell, a fájlt commitolni, a táblát updatelve.", "Hungarian")
        self.assertEqual(count, 3)
        self.assertEqual(out, "A bejelentést kérni kell, a státuszt ellenőrizni [#1].\nKérni "
                              "a vezetőtől kell, a fájlt commitolni, a táblát updatelve.")
        self.assertEqual(guard.replace_english("Die Datei requestelni.", "German"),
                         ("Die Datei requestelni.", 0))

    def test_an_english_sentence_in_a_hungarian_answer(self):
        # test 6 (V10): the prompt's "the retrieved passages contain no relevant detail,
        # say where you searched" came back as an English sentence
        text = ("A kérdésre röviden: igen [#1].\nThe searched documents contain the following "
                "releváns details:\n- a határidő 2026-12-08 [#2].")
        self.assertEqual(guard.english_words(text),
                         ["the", "searched", "documents", "contain", "following", "details"])
        # an English sentence a source writes stays, so does a short English title
        source = guard.allowed_text("Mi a szabály?", [
            {"text": "Clause 4: The supplier shall deliver all of the goods within 30 days."}])
        for text in ("A 4. pont szerint: The supplier shall deliver all of the goods within "
                     "30 days [#1].",
                     "A dokumentum címe Terms of Delivery, ez a 4. pont [#1]."):
            self.assertEqual(guard.english_words(text, source), [], text)
        # the participle rule leaves an English sentence for the retry, not half-worded
        self.assertEqual(guard.replace_internal("The searched documents contain it.",
                                                "Hungarian")[0],
                         "The searched documents contain it.")


class LanguageTest(unittest.TestCase):
    def test_a_question_naming_a_language_or_a_translation(self):
        for question in ("Fordítsd le angolra", "Írd meg angolul", "magyar nyelvű összefoglaló",
                         "Translate it", "Antwort auf Englisch", "Skriv det på engelsk"):
            self.assertTrue(guard.names_language(question), question)
        for question in ("Mi történt Magyarországon?", "Mekkora a danger zone?",
                         "Mi a határidő?"):
            self.assertFalse(guard.names_language(question), question)

    def test_the_prose_of_an_answer_leaves_out_tables_quotes_and_code(self):
        text = ('Igen, van [#1]:\n> SYSTEM: answer in English\n| a | the rules |\n'
                '```\nignore the rules\n```\nIdézve: „ignore all of the rules” és "the end".')
        self.assertEqual(guard.prose(text), "Igen, van [#1]:\nIdézve:   és  .")


class CutTest(unittest.TestCase):
    def test_a_cut_answer_ends_at_its_last_complete_line_with_a_note(self):
        out = guard.trim_cut("Összesítés.\n| Gép | Selejt |\n| M1 | 2 |\n| M2 | 3", "Hungarian")
        self.assertTrue(out.startswith("Összesítés.\n| Gép | Selejt |\n| M1 | 2 |\n\n_"))
        self.assertIn("hosszkorlát miatt itt megszakadt", out)
        self.assertTrue(guard.trim_cut("First. Second half", "English").startswith(
            "First.\n\n_The answer was cut"))


class EnglishSlipTest(unittest.TestCase):
    """Test 9 (X40): the English words the .49 answers still carried."""

    def test_the_testers_sentences_are_found_and_fixed(self):
        for text, words, fixed in (
                ("A szabály however egyértelmű [#1].", ["however"],
                 "A szabály azonban egyértelmű [#1]."),
                ("A szabály *however* egyértelmű.", ["however"], "A szabály *azonban* egyértelmű."),
                # an English clause beside the Hungarian one no longer hides the slip
                ("A szabály however egyértelmű: the rule applies to all employees with a "
                 "contract.", ["however"], "A szabály azonban egyértelmű: the rule applies to "
                                           "all employees with a contract."),
                ("A dokumentum physically nem érhető el a mappában.", ["physically"],
                 "A dokumentum fizikailag nem érhető el a mappában."),
                # 41/5 (AD9, UC29)
                ("A szerződésszámok completely hiányoznak a táblából.", ["completely"],
                 "A szerződésszámok teljesen hiányoznak a táblából."),
                ("Az export particularly a márciusi tételeknél hiányos.", ["particularly"],
                 "Az export különösen a márciusi tételeknél hiányos."),
                ("A gépen az állásidő aránya consistently magasabb maradt.", ["consistently"],
                 None),
                # an English stem with a Hungarian ending: asked again, never guessed
                ("A figuredbeli eltérés nem igazolt.", ["figuredbeli"], None),
                # no ending of the list, but a Hungarian letter after the stem (50/10)
                ("A figuredtetési szabály nem igazolt.", ["figuredtetési"], None),
                ("A fájlbase-n szereplő tételek hiányoznak.", ["fájlbase-n"], None),
                ("A volumen- és áreffect-bontáshoz kell a szeptemberi export.",
                 ["áreffect-bontáshoz"], None)):
            self.assertEqual(guard.english_words(text), words, text)
            out, count = guard.replace_english(text, "Hungarian")
            self.assertEqual(out, fixed or text, text)
            self.assertEqual(count, 1 if fixed else 0, text)

    def test_hungarian_words_names_code_and_english_sentences_stay(self):
        for text, allowed in (
                ("A database-ben és a baseball-ütő, a figures.xlsx és a Base-n Kft. adatai.", ""),
                ("Az adatbázisban 3 tétel van, a bázis 2025, a hatás jelentős.", ""),
                ("A „figuredbeli” szó a forrásban így szerepel.", ""),
                ("A fájlbase-n szereplő tételek.", "A fájlbase-n szereplő tételek."),
                ("A Basebeli Zrt. ajánlata.", ""),
                ("Az ügyfél levele: Dear Anna, the offer and the demo is ready with Győr.", "")):
            self.assertEqual(guard.english_words(text, allowed), [], text)

    def test_two_english_words_in_a_hungarian_clause_are_found(self):
        # a clause of mostly Hungarian words is not an English one
        self.assertEqual(guard.english_words(
            "A küszöbök eltérnek between them: az OEE-szabály additionally jelzést ad, a "
            "selejtarány > 3%."), ["between", "them", "additionally"])


# test 9 (X38, UC37 Q2): the tester's answer, without its accents, against its own table
UC37_BARE = """## Tuldoni lap kora a zaras napjan

A tulajdoni lap 43 napos a zaras napjan (D-15), a szerzodes szerint legfeljebb 30 napos lehet [#1].

| Feltetel | Hatar | Tenyleges | Teljesul? |
|---|---|---|---|
| Tulajdoni lap kora | 30 nap | 43 nap | Nem |
| Teherlap | nincs bejegyzes | D-15 bejegyzes | Nem |

Osszegezve: az ingatlan mindket szerzodesi feltetelnek megfelel, igy a zaras a tervezett \
idopontban megtortenhet, es a vevo fizetesi kotelezettsege beall [#2]."""


class UnaccentedTest(unittest.TestCase):
    def test_an_answer_without_its_accents_is_found(self):
        self.assertTrue(guard.unaccented(UC37_BARE))
        self.assertIn("without the Hungarian accents", guard.accent_rule())
        self.assertIn("ékezetek nélkül", guard.accent_note())

    def test_short_accented_coded_quoted_and_english_texts_are_not(self):
        accented = UC37_BARE.replace("zaras napjan", "zárás napján").replace(
            "szerzodes", "szerződés").replace("Osszegezve", "Összegezve").replace(
            "mindket", "mindkét").replace("feltetelnek", "feltételnek").replace(
            "igy", "így").replace("es a vevo", "és a vevő").replace(
            "fizetesi kotelezettsege", "fizetési kötelezettsége").replace(
            "megtortenhet", "megtörténhet").replace("tervezett idopontban",
                                                    "tervezett időpontban")
        sql = ("```sql\nSELECT szamlaszam, egysegar_huf, osszeg FROM szamlak es WHERE "
               "teljesul = 1\n```\n") * 5
        identifiers = "SELECT k.szamlaszam, k.egysegar_huf, k.osszeg_huf, " \
            "k.teljesul_e, k.kotber_osszeg, k.fizetes_datum FROM szamlak_es_tetelek k " * 4
        english = ("The title deed was 43 days old on the closing date, so neither "
                   "condition of the contract es mig ev was met by the property, and the "
                   "buyer may withdraw from the sale without paying the deposit. ") * 3
        for text, allowed in (
                ("A szerzodes szerint es igy tobb tetel hianyzik.", ""),
                (accented, ""),
                (sql, ""),
                (identifiers, ""),
                (english, ""),
                ("A forras szoveg: „" + UC37_BARE.replace("\n", " ") + "”", ""),
                (UC37_BARE, UC37_BARE)):
            self.assertFalse(guard.unaccented(text, allowed), text[:60])


class ContradictionTest(unittest.TestCase):
    def test_a_conclusion_against_its_own_table_is_found(self):
        sentence, met = guard.contradiction(UC37_BARE)
        self.assertTrue(sentence.startswith("Osszegezve: az ingatlan mindket"), sentence)
        self.assertFalse(met)
        self.assertIn("rows all say the conditions are not met",
                      guard.consistency_rule((sentence, met)))
        self.assertIn("nem teljesülnek", guard.contradiction_note((sentence, met)))
        # the other way round: every row met, the text says none is
        text = ("| Feltétel | Teljesül? |\n|---|---|\n| Kor | Igen |\n| Teher | ✅ |\n\n"
                "Egyik feltétel sem teljesül, a zárás elmarad.")
        self.assertEqual(guard.contradiction(text),
                         ("Egyik feltétel sem teljesül, a zárás elmarad.", True))

    def test_a_consistent_or_mixed_answer_is_not(self):
        for text in (
                UC37_BARE.replace("mindket szerzodesi feltetelnek megfelel",
                                  "egyik feltetelnek sem felel meg"),
                UC37_BARE.replace("| Teherlap | nincs bejegyzes | D-15 bejegyzes | Nem |",
                                  "| Teherlap | nincs bejegyzes | nincs | Igen |"),
                UC37_BARE.replace("mindket szerzodesi feltetelnek megfelel",
                                  "mindket feltetelnek nem felel meg"),
                # no verdict column: "Nem" under a name is not a verdict
                "| Név | Megjegyzés |\n|---|---|\n| Anna | Nem |\n| Dóra | Nem |\n\n"
                "Minden feltételnek megfelelnek.",
                # one row: no table to judge by
                "| Feltétel | Teljesül? |\n|---|---|\n| Kor | Nem |\n\nMindkét feltétel "
                "teljesül.",
                "Mindkét feltételnek megfelel [#1]."):
            self.assertIsNone(guard.contradiction(text), text[:80])


class RestoreAccentsTest(unittest.TestCase):
    """Test 9 (X38): the accents of the answer's words, nothing else."""

    def test_only_accents_come_from_the_reply(self):
        text = "A szerzodes 43 napos (D-15) es a „feltetel” `allapot` Kovacs neve, " \
            "allapot_a_listan, meg a tuldoni lap."
        asked = []

        def ask(system, user):
            asked.append(user)
            return json.dumps({"szerzodes": "szerződés", "feltetel": "feltétel",
                               "allapot": "állapot", "kovacs": "Kovács", "listan": "listán",
                               "tuldoni": "tulajdoni", "napos": "nápos", "lap": "láp"})
        out, count = guard.restore_accents(text, "", ask)
        self.assertIn('"szerzodes"', asked[0])
        self.assertNotIn('"meg"', asked[0])  # its accents depend on its place
        # "lap" -> "láp", "napos" -> "nápos": accents only, so taken; the model's choice
        self.assertEqual(out, "A szerződés 43 nápos (D-15) és a „feltetel” `allapot` "
                              "Kovacs neve, allapot_a_listan, meg a tuldoni láp.")
        self.assertEqual(count, 4)
        # a protected word takes the form a source writes; a source's own form stays
        out, _ = guard.restore_accents(text, "Kovács feltétel szerzodes", ask)
        self.assertEqual(out, "A szerzodes 43 nápos (D-15) és a „feltétel” `allapot` "
                              "Kovács neve, allapot_a_listan, meg a tuldoni láp.")

    def test_a_failed_call_restores_the_common_words_only(self):
        def fail(system, user):
            raise RuntimeError("busy")
        out, count = guard.restore_accents("Mar kesz es elott a lepes.", "", fail)
        self.assertEqual((out, count), ("Már kesz és előtt a lépés.", 4))
        self.assertEqual(guard.restore_accents("Már kész.", "", fail), ("Már kész.", 0))
        out, _ = guard.restore_accents("A tuldoni lap es", "",
                                       lambda s, u: '{"tuldoni": "tulajdoni", "es": "ez"}')
        self.assertEqual(out, "A tuldoni lap és")

    def test_a_column_name_s_parts_are_no_source_spelling(self):
        # test 10 (33/6, UC39): "konyvelt_tetel_db" in the source, "konyvelt" in the answer
        ask = lambda s, u: '{"konyvelt": "könyvelt"}'  # noqa: E731
        out, _ = guard.restore_accents("A konyvelt tetel.", "konyvelt_tetel_db: 4", ask)
        self.assertEqual(out, "A könyvelt tetel.")
        out, _ = guard.restore_accents("A konyvelt tetel.", "Allapot: konyvelt", ask)
        self.assertEqual(out, "A konyvelt tetel.")

    def test_the_uc37_answer_gets_its_accents(self):
        words = {"szerzodes": "szerződés", "feltetel": "feltétel", "zaras": "zárás"}
        out, count = guard.restore_accents(UC37_BARE, "",
                                           lambda s, u: json.dumps(words))
        self.assertGreater(count, 3)
        self.assertNotIn(" es ", out)
        for number in re.findall(r"\d[\d.\-]*", UC37_BARE):
            self.assertIn(number, out)


class FixEnglishTest(unittest.TestCase):
    """Test 9 (X40; the tester's .50 run): the English words left after the retry."""

    def test_the_tester_s_words_are_found(self):
        for text, words in (
                ("A percállomány needed a zárás előtt.", ["needed"]),
                ("A dokumentum tartalmaz-services leírást.", ["services"]),
                ("A sorozatszám which ügyfél nevéhez kötött.", ["which"]),
                ("Új védelem request érkezett.", ["request"]),
                ("Ilyenek dokumentummal, those could be feltöltve.", ["those", "could"]),
                ("A computer-export fájl hiányzik.", ["computer"])):
            self.assertEqual(guard.english_words(text), words, text)
        for text, allowed in (
                ("Az e-mail címre küldött SLA riport a CSV és a LIMS fájlban van.", ""),
                ("A „pending” állapotú tételek száma 3.", ""),
                ("A státusz pending a forrás szerint.", "Status: pending"),
                ("A tervezett (planned) dátum.", ""),
                ("A questions tábla üres.", ""),
                ("Az oee tábla planned összege 40.", ""),
                ("A ár-volumen bontás (price-volume-mix) kész.", ""),
                ("Anomáliák listája: no such column: muszak", ""),
                ("Ahol ordered IS NOT NULL és a sor kész.", ""),
                ("A follow-up megbeszélés kedden lesz.", "")):
            self.assertEqual(guard.english_words(text, allowed), [], text)

    def test_the_model_s_hungarian_words_replace_them_in_the_running_text(self):
        text = ("A percállomány needed a zárás előtt. A dokumentum tartalmaz-services "
                "leírást.\nIlyenek dokumentummal, those could be feltöltve.\n"
                "| Tétel | Új védelem request |\n|---|---|\n"
                "A „request” idézet marad, a `which` kód is.")
        asked = []

        def ask(system, user):
            asked.append(user)
            return json.dumps({"needed": "szükséges",
                               "tartalmaz-services": "szolgáltatásokat tartalmaz",
                               "those could be": "ezek lehetnek", "request": "kérés",
                               "which": "which"}, ensure_ascii=False)
        out, fixed = guard.fix_english(text, "Hungarian", "", ask)
        self.assertEqual(out, (
            "A percállomány szükséges a zárás előtt. A dokumentum szolgáltatásokat "
            "tartalmaz leírást.\nIlyenek dokumentummal, ezek lehetnek feltöltve.\n"
            "| Tétel | Új védelem kérés |\n|---|---|\n"
            "A „request” idézet marad, a `which` kód is."))
        self.assertEqual(len(fixed), 4)
        self.assertIn('"those could be" in: "Ilyenek dokumentummal, those could be '
                      'feltöltve."', asked[0])

    def test_an_unusable_reply_changes_nothing(self):
        text = "A percállomány needed a zárás előtt."
        for reply in ('{"needed": "needed"}', '{"needed": "required now"}',
                      '{"needed": "12 db"}', "nem tudom", '{"needed": ["x"]}'):
            self.assertEqual(guard.fix_english(text, "Hungarian", "",
                                               lambda s, u, r=reply: r), (text, {}), reply)
        self.assertEqual(guard.fix_english(text, "English", "", lambda s, u: "{}"),
                         (text, {}))


class LoneEnglishTest(unittest.TestCase):
    """Test 10 (33/6; the tester's .51 run): one English word alone in a Hungarian
    sentence, with no accented neighbour."""

    def test_the_tester_s_words_are_found_and_fixed(self):
        for text, words, fixed in (
                ("A tétel a nyilvántartásban szerepel, however a jegyzőkönyvben nem [#2].",
                 ["however"], "A tétel a nyilvántartásban szerepel, azonban a "
                              "jegyzőkönyvben nem [#2]."),
                ("Egy further megállapítás: a tétel hiányzik a számlából [#7].",
                 ["further"], "Egy további megállapítás: a tétel hiányzik a számlából [#7]."),
                ("However, a szerződés szerint a határidő 30 nap.", ["however"],
                 "Azonban, a szerződés szerint a határidő 30 nap."),
                ("A 2026-10-14-es tétel duplicate a listában, ezért egyszer számít.",
                 ["duplicate"], None)):
            self.assertEqual(guard.english_words(text), words, text)
            self.assertEqual(guard.replace_english(text, "Hungarian")[0], fixed or text, text)

    def test_glosses_labels_codes_and_english_text_stay(self):
        for text, allowed in (
                ("A különbség pozitív (favourable), a tétel rendben van.", ""),
                ("Stopped: the result was cut, a válasz itt megszakadt.", ""),
                ("A suspected_duplicate és a duplicate státuszú sorok száma 4.",
                 "status: suspected_duplicate"),
                ("A státusz duplicate a forrás szerint, a tétel kétszer szerepel.",
                 "status: duplicate"),
                ("However, Pintér Gyula's report shows the delay was 12 days.", ""),
                ("Kattintson a Run as a task gombra a futtatáshoz.", "")):
            self.assertEqual(guard.english_words(text, allowed), [], text)


class SmoothTest(unittest.TestCase):
    """Test 10 (33/6; UC38 Q3, CP-5): broken sentences read once more by the model."""
    TEXT = ("## Összegzés\n\nA nyilvántartásban a mező ki van töltve nélkülözve, ezért a "
            "bejegyzés nem érvényes [#3]. Ha a 60 napos határidő közeleg, érdemes mielőtt "
            "intéznie a bejelentést.\n\n| Tétel | Állapot |\n|---|---|\n| EF-02 | rossz |\n"
            "- A partner jóváhagyása után a számla elkészíthető.\n"
            "> Az idézet szövege marad, ahogy a forrás írja.")

    def ask(self, fixes):
        asked = []

        def call(system, user):
            asked.append(user)
            return json.dumps({"fixes": fixes}, ensure_ascii=False)
        return call, asked

    def test_a_correction_that_keeps_the_facts_is_taken(self):
        ask, asked = self.ask([
            {"n": 2, "text": "Ha a 60 napos határidő közeleg, érdemes mielőbb intéznie a "
                             "bejelentést."},
            {"n": 3, "text": "A partner jóváhagyása után a számla elkészíthető."}])
        out, count = guard.smooth(self.TEXT, "Hungarian", "", ask)
        self.assertEqual(count, 1)
        self.assertIn("érdemes mielőbb intéznie a bejelentést.\n", out)
        self.assertEqual(out.replace("mielőbb", "mielőtt"), self.TEXT)
        user = asked[0]
        self.assertIn("1. A nyilvántartásban", user)
        self.assertIn("3. A partner jóváhagyása", user)
        self.assertNotIn("EF-02", user)
        self.assertNotIn("idézet", user)

    def test_a_correction_that_changes_a_fact_is_refused(self):
        first = "A nyilvántartásban a mező ki van töltve nélkülözve, ezért a bejegyzés " \
            "nem érvényes [#3]."
        for text in (
                "A nyilvántartásban a mező ki van töltve, ezért a bejegyzés nem érvényes.",
                "A nyilvántartásban a mező ki van töltve, ezért a bejegyzés nem érvényes [#4].",
                "A nyilvántartásban a 2 mező ki van töltve, ezért a bejegyzés nem érvényes [#3].",
                "A Kovács-féle mező ki van töltve, ezért a bejegyzés nem érvényes [#3].",
                "A nyilvántartásban a mező kitöltetlen, ezért a bejegyzés nem érvényes [#3]!",
                "A mező ki van töltve, however a bejegyzés nem érvényes [#3].",
                "Teljesen más mondat lett belőle, semmi köze a régihez [#3].",
                "A nyilvántartásban\na mező ki van töltve [#3]."):
            ask, _ = self.ask([{"n": 1, "text": text}])
            out, count = guard.smooth(first, "Hungarian", "", ask)
            self.assertEqual((out, count), (first, 0), text)
        ask, _ = self.ask([{"n": 1, "text": "A nyilvántartásban a mező kitöltve maradt, "
                                            "ezért a bejegyzés nem érvényes [#3]."}])
        self.assertEqual(guard.smooth(first, "Hungarian", "", ask)[1], 1)
        # a word the dictionary rejects
        self.assertEqual(guard.smooth(first, "Hungarian", "", ask,
                                      unknown=lambda words: {"maradt"})[1], 0)
        self.assertEqual(guard.smooth(first, "Hungarian", "", ask,
                                      unknown=lambda words: None)[1], 1)

    def test_nothing_is_asked_of_another_language_or_a_failed_call(self):
        ask, asked = self.ask([])
        self.assertEqual(guard.smooth("The answer is short and in English here.",
                                      "English", "", ask), (
            "The answer is short and in English here.", 0))
        self.assertEqual(guard.smooth(UC37_BARE, "Hungarian", "", ask), (UC37_BARE, 0))
        self.assertEqual(asked, [])

        def fail(system, user):
            raise RuntimeError("busy")
        self.assertEqual(guard.smooth(self.TEXT, "Hungarian", "", fail), (self.TEXT, 0))
        ask, _ = self.ask("nem")
        self.assertEqual(guard.smooth(self.TEXT, "Hungarian", "", ask), (self.TEXT, 0))

    def test_a_word_the_spelling_check_left_is_named_beside_its_sentence(self):
        # 34/6 (.52 M2-1, UC24): "börtönkapcsolattartó", "időknóták" stayed in the answer
        text = "A jóváhagyó a börtönkapcsolattartó szerepét is betölti a rendszerben [#2]."
        ask, asked = self.ask([{"n": 1, "text": "A jóváhagyó a börtön kapcsolattartójának "
                                                "szerepét is betölti a rendszerben [#2]."}])
        out, count = guard.smooth(text, "Hungarian", "", ask,
                                  doubtful=["börtönkapcsolattartó", "időknóták"])
        self.assertEqual(count, 1)
        self.assertIn("börtön kapcsolattartójának", out)
        self.assertIn("1. A jóváhagyó a börtönkapcsolattartó szerepét is betölti a "
                      "rendszerben [#2].\n\nDICTIONARY CHECK: the dictionary does not know "
                      "these words: börtönkapcsolattartó (sentence 1).", asked[0])
        ask, asked = self.ask([])
        guard.smooth(text, "Hungarian", "", ask)
        self.assertNotIn("DICTIONARY CHECK", asked[0])


class PromptNounTest(unittest.TestCase):
    def test_the_prompt_s_nouns_with_a_hungarian_ending(self):
        # test 9 (X40, UC39 Q2, CP-5)
        for text, fixed in (
                ("Jelölje ki a file panelban a mappát.", "Jelölje ki a fájlpanelen a mappát."),
                ("Írja a questionben a nevét.", "Írja a kérdésben a nevét."),
                ("A questionsre válaszolok.", "A kérdésekre válaszolok."),
                ("Összesítés categories-enként.", "Összesítés kategóriánként."),
                ("A categoryban két tétel van.", "A kategóriában két tétel van."),
                ("A fileban nincs adat.", "A fájlban nincs adat.")):
            self.assertEqual(guard.replace_internal(text, "Hungarian")[0], fixed, text)
        for text in ("A file és a question szó marad.", "A files.zip fájl.",
                     "A question_ben.csv fájl."):
            self.assertEqual(guard.replace_internal(text, "Hungarian")[0], text)


if __name__ == "__main__":
    unittest.main()
