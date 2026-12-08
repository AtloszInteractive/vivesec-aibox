"""The Office chat on a product FAQ, measured without a box, a model or a GPU
(test report 4, R-K11).

    python usecase_eval.py faq --out <folder> [--code <source tree>] [--saved]

The tester's drive held a reseller knowledge pack: a technical FAQ (many short
question-answer pairs in one file), product and sales material beside it, and
other files. "Milyen titkosítással dolgozik a vivesecbox?" did not bring the
FAQ's pair to the chat, and the answer came from general knowledge.

This builds a synthetic pack of the same shape (no text of the real one), indexes
it with the RAG service's own store (the fallback hashing embedding, no model),
and asks short product questions the way the Office chat asks them:

- `found`: the passage holding the answer (its key phrase, e.g. "AES-SIV") is
  among the passages that go to the model;
- `route`: where the answer would come from: `sources` (the grounded path: the
  passages or the box's "not found" text), `general` (the hybrid path, where
  general knowledge may fill a gap), `refused` (no passage, the box's text);
- `unsourced`: the answer passage is missing and the route is `general`: the
  model may answer from general knowledge, as on the tester's box.

`--code` measures another source tree (an older commit's `git archive`): its
rag_service, poc and adapter; its retrieval is the one it has (chat_focus when it
exists, else the top 5 then the own-output filter), its route the one it has
(office_grounding when it exists, else hybrid for every question: the Spark's
ADAPTER_CHAT_POLICY=locked_hybrid). The embedding is not the box's (bge-m3): the
figures compare versions on the same pack.
"""
from __future__ import annotations

import os
import sys

import usecase_select

DRIVE = "/storage/drives/jay-ban"
CORPUS = "faq-chat"
TOP_K = 5
MAX_TOKENS = 4000
RESULT_FOLDER = "agent_outputs"
SAVE_FOLDER = "ViveSec/2026-12"

# -- the pack --------------------------------------------------------------------------

FAQ = [
    ("Általános", [
        ("Mi az a ViVeSecBox?",
         "A ViVeSecBox egy irodai biztonsági eszköz, amely a cég fájljait helyben, titkosítva "
         "tárolja és szinkronizálja a munkatársak gépei között. Nem igényel külön szervert."),
        ("Kinek ajánljuk a ViVeSecBoxot?",
         "Elsősorban 5–250 fős irodáknak, ügyvédi és könyvelőirodáknak, egészségügyi "
         "praxisoknak, ahol a személyes adatok nem kerülhetnek külső szolgáltatóhoz."),
        ("Hány felhasználót kezel egy ViVeSecBox?",
         "Egy box legfeljebb 250 felhasználót és 40 egyidejű szinkronizáló klienst kezel. "
         "Nagyobb szervezetnél több box fűzhető össze egy fiókba."),
        ("Mekkora a tárhely?",
         "A ViVeSecBox Standard 4 TB, a ViVeSecBox Pro 8 TB nyers tárhellyel érkezik, tükrözött "
         "lemezpárral; a hasznos kapacitás a nyers fele."),
    ]),
    ("Biztonság", [
        ("Milyen titkosítást használ a ViVeSecBox?",
         "A fájlok tartalmát és nevét AES-SIV titkosítja. A kulcscsere Curve25519-cel, az "
         "aláírás Ed25519-cel történik, a kulcsokat HKDF származtatja, a jelszóból PBKDF2 "
         "képez kulcsot, az integritást SHA-2 és SHA-3 kivonat ellenőrzi."),
        ("Hol tárolja az adatokat a ViVeSecBox?",
         "Minden adat a helyszínen, a box lemezein marad, nem kerül felhőbe. A box csak "
         "titkosított formában szinkronizál a munkatársak gépeivel."),
        ("Van kétlépcsős azonosítás?",
         "Igen, a belépéshez a jelszó mellett TOTP alapú hitelesítő alkalmazás is "
         "bekapcsolható, a rendszergazda kötelezővé is teheti."),
        ("Mi történik, ha elfelejtem a jelszavamat?",
         "A jelszó nem állítható vissza e-mailben, mert a box sem ismeri. A fiók kizárólag a "
         "regisztrációkor kapott 24 szavas helyreállítási kulccsal nyitható meg újra; "
         "helyreállítási kulcs nélkül a titkosított adat nem érhető el."),
        ("Mi a teendő, ha ellopják a boxot?",
         "A partnerportálon a box távoli zárolással letiltható; a lemezeken lévő adat a "
         "helyreállítási kulcs nélkül olvashatatlan."),
        ("Látja a ViVeSec a cég fájljait?",
         "Nem. A gyártó nem fér hozzá a fájlokhoz és a kulcsokhoz, a távoli támogatás csak "
         "az eszköz állapotadatait látja."),
    ]),
    ("Hozzáférés és megosztás", [
        ("Ki fér hozzá egy megosztott meghajtóhoz?",
         "Csak az, akit a meghajtó tulajdonosa felvesz a meghajtó hozzáférési listájára; a "
         "jogosultság olvasás, szerkesztés vagy kezelés lehet."),
        ("Lehet külső partnerrel megosztani egy fájlt?",
         "Igen, lejárati idős, jelszóval védett megosztási hivatkozással; a hivatkozás "
         "bármikor visszavonható."),
        ("Működik mobilon?",
         "Igen, iOS és Android alkalmazással; a mobil kliens ugyanúgy végponttól végpontig "
         "titkosít, mint az asztali."),
    ]),
    ("Mentés és helyreállítás", [
        ("Hogyan készül mentés a ViVeSecBoxon?",
         "A box óránként pillanatképet készít, ezekből 30 napig bármely fájl korábbi változata "
         "visszaállítható. Külső mentéshez egy második box vagy USB-lemez köthető be."),
        ("Mi történik lemezhiba esetén?",
         "A tükrözött lemezpár miatt egy lemez kiesése nem okoz adatvesztést; a box jelzi a "
         "hibát, a cserelemezt a partner szállítja."),
    ]),
    ("Licenc és frissítés", [
        ("Hogyan működik a licenc?",
         "A licenc eszközönként szól, éves vagy hároméves előfizetéssel; a felhasználók "
         "száma a box korlátjáig nem módosítja az árat."),
        ("Hogyan frissül a box szoftvere?",
         "A box csak a gyártó által aláírt frissítést telepíti, a rendszergazda jóváhagyása "
         "után, éjszakai karbantartási ablakban."),
        ("Mennyi a garancia?",
         "A hardverre 36 hónap garancia jár, előre csere szolgáltatással a következő munkanapra."),
        ("Megfelel a GDPR-nak?",
         "A box segíti a GDPR-megfelelést: az adatkezelő a cég marad, az adat nem hagyja el "
         "a telephelyet, a hozzáférések naplózottak."),
        ("Mi történik, ha lejár az előfizetés?",
         "A fájlok olvashatók maradnak, de a szinkronizálás és a frissítések szünetelnek, "
         "amíg az előfizetést meg nem hosszabbítják."),
        ("Átvihető a licenc másik boxra?",
         "Igen, hardvercserénél a partner a portálon átírja a licencet az új eszközre."),
    ]),
    ("Telepítés és hálózat", [
        ("Mennyi idő a telepítés?",
         "Egy tipikus iroda telepítése egy óra alatt kész: bekapcsolás, párosítás a "
         "partnerportálon, a meghajtók és a felhasználók felvétele."),
        ("Milyen hálózati kapcsolat kell?",
         "Gigabites helyi hálózat ajánlott; a távoli eléréshez a box kimenő kapcsolatot "
         "használ, bejövő port nyitása nem kell."),
        ("Működik a box internet nélkül?",
         "Igen, a helyi hálózaton a szinkronizálás internet nélkül is megy; a frissítéshez "
         "és a távoli eléréshez kell internet."),
        ("Kell tűzfalat állítani?",
         "Általában nem; szigorú tűzfal mögött a 443-as kimenő portot kell engedélyezni a "
         "partnerportál felé."),
        ("Lehet a boxot rackbe szerelni?",
         "A Pro változathoz rack-konzol rendelhető, a Standard asztali kivitelű."),
        ("Mennyi áramot fogyaszt?",
         "Üzem közben átlagosan 25 W-ot, készenlétben 8 W-ot."),
    ]),
    ("Kliensek", [
        ("Milyen operációs rendszereken fut a kliens?",
         "Windows 10 és 11, macOS 13-tól, valamint iOS és Android rendszeren."),
        ("Kell a kliens a böngészős eléréshez?",
         "Nem, a webes felület böngészőből is elérhető a helyi hálózaton."),
        ("Mekkora fájlt lehet szinkronizálni?",
         "Egy fájl legfeljebb 100 GB lehet; a nagy fájlokat a kliens darabolva viszi át."),
        ("Mi történik ütköző módosításnál?",
         "Ha ketten egyszerre módosítják ugyanazt a fájlt, mindkét változat megmarad, az "
         "egyik ütközési másolatként."),
        ("Lehet offline dolgozni?",
         "Igen, a kliens a kijelölt mappákat helyben is tartja, a változások a következő "
         "kapcsolódáskor szinkronizálódnak."),
    ]),
    ("Adminisztráció", [
        ("Hogyan veszek fel új felhasználót?",
         "A rendszergazda a webes felületen meghívót küld, a felhasználó a meghívó "
         "elfogadásakor állítja be a jelszavát és kapja meg a helyreállítási kulcsát."),
        ("Lehet csoportokat létrehozni?",
         "Igen, a jogosultságok csoportokhoz is rendelhetők, például Könyvelés vagy Vezetőség."),
        ("Van naplózás?",
         "A box minden belépést, megosztást és törlést naplóz, a napló 365 napig megmarad "
         "és exportálható."),
        ("Hogyan törlök egy kilépett munkatársat?",
         "A fiók letiltásával a hozzáférése azonnal megszűnik; a fájljai a meghajtón maradnak, "
         "a tulajdonjog átadható."),
        ("Van Active Directory integráció?",
         "Igen, a Pro változat LDAP-on keresztül szinkronizálja a felhasználókat."),
    ]),
    ("Támogatás", [
        ("Hogyan kérek támogatást?",
         "Az első szintű támogatást a viszonteladó partner adja, a második szintet a ViVeSec "
         "ügyfélszolgálata munkanapokon 8 és 17 óra között."),
        ("Van távoli segítségnyújtás?",
         "A partner az ügyfél engedélyével távolról látja a box állapotát, a fájlokat nem."),
        ("Hol találom a dokumentációt?",
         "A felhasználói és a rendszergazdai kézikönyv a partnerportálon érhető el, magyarul "
         "és angolul."),
    ]),
    ("Értékesítés", [
        ("Lehet kipróbálni a boxot?",
         "A partnerek 30 napos bemutató eszközt kérhetnek, amelyet az ügyfélnél telepíthetnek."),
        ("Van oktatás a partnereknek?",
         "Negyedévente online partneroktatás van, a vizsgát tett partner Arany szintre léphet."),
        ("Mi a különbség a Standard és a Pro között?",
         "A Pro nagyobb tárhellyel, LDAP-integrációval, rack-konzollal és két hálózati porttal "
         "érkezik."),
    ]),
]

PRODUCT = """# ViVeSecBox termékleírás

A ViVeSecBox a kis- és középvállalatok biztonságos fájltára. A ViVeSecBox egyszerűen
telepíthető, a ViVeSecBox kezelőfelülete magyar nyelvű, és a ViVeSecBox a meglévő
Windows és macOS gépekkel együttműködik.

## Biztonság

A ViVeSecBox katonai szintű, erős titkosítással védi a cég adatait, végponttól végpontig.
A ViVeSecBox biztonsága független auditon esett át. A ViVeSecBox biztonsági
funkciói: titkosított szinkronizálás, naplózás, jogosultságkezelés.

## Mentés

A ViVeSecBox automatikus biztonsági mentést készít, így a ViVeSecBox mellett nincs szükség
külön mentőszoftverre.

## Licenc

A ViVeSecBox licence egyszerű és átlátható; a részleteket a viszonteladói kézikönyv tartalmazza.
"""

RESELLER = """# ViVeSec viszonteladói kézikönyv

## Partnerprogram

A ViVeSec partnerprogramban a viszonteladó a ViVeSecBox eszközöket és licenceket
értékesíti, a telepítést és az első szintű támogatást végzi. Az árrés a partnerszinttől
függ: Ezüst 18%, Arany 24%, Platina 30%.

## Értékesítési érvek

Az ügyfélnek a ViVeSecBox helyi tárolását és erős titkosítását emeljük ki. A
ViVeSecBox nem felhőszolgáltatás, ezért a GDPR-kérdések egyszerűbbek. A demóban
mutassuk meg a ViVeSecBox gyors telepítését és a mobil alkalmazást.

## Rendelés

A ViVeSecBox rendelése a partnerportálon történik; a szállítási idő 5 munkanap.
"""

COMPETITORS = """# Versenytárs-összehasonlítás (belső)

| Termék | Tárolás | Titkosítás | Ár |
| --- | --- | --- | --- |
| CloudSafe Business | felhő | TLS 1.3 és AES-256 a szerveren | havidíjas |
| NasPro 4 | helyi | AES-256 kötetszinten | egyszeri |
| ViVeSecBox | helyi | lásd technikai GYIK | előfizetés |

A CloudSafe elfelejtett jelszó esetén e-mailes visszaállító linket küld; a NasPro a
rendszergazdán keresztül állít vissza jelszót.
"""

DEMO_SCRIPT = """# ViVeSecBox demó forgatókönyv

1. Bemutatkozás: mi a ViVeSecBox, kinek szól.
2. A ViVeSecBox telepítése: bekapcsolás, párosítás a partnerportálon.
3. Fájl feltöltése és szinkronizálás két gép között.
4. Jogosultságok: meghajtó megosztása egy kollégával.
5. Kérdések: titkosítás, mentés, licenc – a válaszokat a technikai GYIK tartalmazza.
"""

IT_POLICY = """# Informatikai szabályzat

## Jelszavak

A céges levelezés és a CRM jelszava legalább 12 karakter. Elfelejtett jelszó esetén a
helpdesk e-mailben küld visszaállító linket, amely 24 óráig érvényes.

## Eszközök

Laptop elvesztését azonnal jelezni kell az IT-nak. A céges telefonokon képernyőzár kötelező.
"""

NOISE = {
    "HR/Szabadsag_szabalyzat.md": "# Szabadság\n\nA szabadságot a HR-rendszerben kell kérni "
                                  "legalább 5 munkanappal előre. A ki nem vett szabadság a "
                                  "következő év március 31-ig vehető ki.\n",
    "HR/Belepes_onboarding.md": "# Belépés\n\nAz új kolléga az első napon megkapja a laptopot, "
                                "a belépőkártyát és a fiókjait. A mentor két hétig segíti.\n",
    "Penzugy/Arlista_2026.csv": "Termék;Kiszerelés;Nettó ár (HUF)\nViVeSecBox Standard;4 TB;"
                                "489000\nViVeSecBox Pro;8 TB;749000\nÉves licenc;eszközönként;"
                                "96000\nTelepítés;alkalom;45000\n",
    "Projektek/Ugyfeltalalkozo_2026-11.md": "# Ügyféltalálkozó, 2026. november\n\nAz ügyfél "
                                            "a mentést és a mobil elérést kérdezte. Következő "
                                            "lépés: ajánlat két ViVeSecBox Pro eszközre.\n",
}

# A chat answer the tester saved earlier: our own output, never a source.
SAVED_ANSWER = ("# ViVeSecBox titkosítás\n\nA dokumentumok között nincs erről információ. "
                "Általában az ilyen eszközök TLS-t és AES-256 titkosítást használnak. Elfelejtett "
                "jelszó esetén e-mailes visszaállító link kérhető.\n")

FAQ_NAME = "ViVeSec_GYIK_technikai.md"
PACK_FOLDER = "Vivesec"


def faq_text():
    lines = ["# ViVeSec GYIK – technikai kérdések", ""]
    for section, pairs in FAQ:
        lines += ["## " + section, ""]
        for question, answer in pairs:
            lines += ["**%s**" % question, "", answer, ""]
    return "\n".join(lines)


def pack(saved=False, folder=PACK_FOLDER) -> dict:
    """{path: bytes} of the drive; `folder` the top-level folder of the reseller
    pack (the tester's was "Vivesec", the name of the box's save folder)."""
    files = {
        FAQ_NAME: faq_text(),
        "ViVeSecBox_termekleiras.md": PRODUCT,
        "ViVeSec_viszontelado_kezikonyv.md": RESELLER,
        "Versenytars_osszehasonlitas.md": COMPETITORS,
        "ViVeSecBox_demo_forgatokonyv.md": DEMO_SCRIPT,
    }
    files = {"%s/%s" % (folder, name): text for name, text in files.items()}
    files["IT/Informatikai_szabalyzat.md"] = IT_POLICY
    files.update(NOISE)
    if saved:
        files[SAVE_FOLDER + "/2026-12-04 1012 ViVeSecBox titkositas.md"] = SAVED_ANSWER
    return {"%s/%s" % (DRIVE, path): text.encode("utf-8") for path, text in files.items()}


# (question, the key phrase of the answer, the FAQ question it answers)
QUESTIONS = [
    ("Milyen titkosítással dolgozik a vivesecbox?", "AES-SIV",
     "Milyen titkosítást használ a ViVeSecBox?"),
    ("Milyen titkosítást használ a box?", "AES-SIV", "Milyen titkosítást használ a ViVeSecBox?"),
    ("What encryption does the ViVeSecBox use?", "AES-SIV",
     "Milyen titkosítást használ a ViVeSecBox?"),
    ("Mi van, ha elfelejtettem a jelszavam?", "helyreállítási kulccsal",
     "Mi történik, ha elfelejtem a jelszavamat?"),
    ("Hogyan lehet visszaállítani az elfelejtett jelszót a vivesecboxon?",
     "helyreállítási kulccsal", "Mi történik, ha elfelejtem a jelszavamat?"),
    ("Hogyan készül a mentés?", "pillanatképet", "Hogyan készül mentés a ViVeSecBoxon?"),
    ("Ki fér hozzá a megosztott meghajtóhoz?", "hozzáférési listájára",
     "Ki fér hozzá egy megosztott meghajtóhoz?"),
    ("Hogyan működik a vivesecbox licence?", "eszközönként szól", "Hogyan működik a licenc?"),
    ("Hol vannak az adataim, felhőben?", "nem kerül felhőbe",
     "Hol tárolja az adatokat a ViVeSecBox?"),
    ("Van kétfaktoros azonosítás?", "TOTP", "Van kétlépcsős azonosítás?"),
    ("Hány felhasználót bír a vivesecbox?", "250 felhasználót",
     "Hány felhasználót kezel egy ViVeSecBox?"),
    ("Hogyan frissül a vivesecbox?", "aláírt frissítést", "Hogyan frissül a box szoftvere?"),
    ("Mit tegyek, ha ellopták a boxot?", "távoli zárolással", "Mi a teendő, ha ellopják a boxot?"),
    ("Mennyi a garancia a vivesecboxra?", "36 hónap", "Mennyi a garancia?"),
    ("Megfelel a vivesecbox a GDPR-nak?", "adatkezelő a cég marad", "Megfelel a GDPR-nak?"),
]

# General questions: general knowledge may answer them (the hybrid route stays).
GENERAL_QUESTIONS = [
    "Miért kék az ég?",
    "Mi a különbség a TCP és az UDP között?",
    "Hogyan írjak jó motivációs levelet?",
    "Írj egy rövid jelszó-szabályzat tervezetet egy kis irodának!",
    "What is a good way to structure a project kickoff meeting?",
    "Hogyan számoljam ki a kamatos kamatot?",
]


# -- the code measured -----------------------------------------------------------------

def use_code(root):
    """Import the RAG service, poc and adapter of `root` (default: this tree)."""
    if root:
        root = os.path.abspath(root)
        usecase_select.ROOT = root
        usecase_select.ADAPTER = os.path.join(root, "adapter")
    usecase_select._paths()


class Search:
    def __init__(self, store, options=None):
        self.store = store
        self.options = dict(options or {})

    def __call__(self, question, top_k, max_tokens, source_paths=None):
        contexts, _ = self.store.search_context(CORPUS, question, top_k=top_k,
                                                max_context_tokens=max_tokens,
                                                source_paths=source_paths or None,
                                                **self.options)
        return contexts


def search_options():
    """What the measured tree's Office chat asks the RAG for besides the question."""
    try:
        import chat_focus
    except ImportError:
        return {}
    return dict(getattr(chat_focus, "SEARCH_OPTIONS", {}))


def retrieve(question, paths, search, mirror):
    """The Office chat's passages as the measured tree's service takes them."""
    import named_files
    import workpack
    named = named_files.resolve(mirror, [DRIVE], question)
    try:
        import chat_focus
    except ImportError:
        chat_focus = None
    keep = lambda path: bool(named) or not workpack.is_ai_output(  # noqa: E731
        path or "", RESULT_FOLDER, [DRIVE])
    if chat_focus is None:
        contexts = search(question, TOP_K, MAX_TOKENS, named)
        return [c for c in contexts if keep(c.get("source_path"))], "top5"
    files = [p for p in paths if not workpack.is_ai_output(p, RESULT_FOLDER, [DRIVE])]
    contexts, info = chat_focus.retrieve(question, search, TOP_K, MAX_TOKENS, files, [DRIVE],
                                         named=named, keep=keep)
    return contexts, info.get("basis") or "-"


def route(question, contexts, basis=None):
    """Where the measured tree's Office chat takes the answer from, on the Spark's
    locked_hybrid policy: `general`, `sources` or `refused`."""
    try:
        import office_grounding
    except ImportError:
        return "general"
    if office_grounding.reason(question, (), pointed=basis in ("named", "code", "folder")):
        return "sources" if contexts else "refused"
    return "general"


def measure(out, write, code=None, saved=False, setup=None, folder=PACK_FOLDER) -> int:
    use_code(code)
    import store  # noqa: F401 -- the RAG service's, before sqlite_store puts poc/ first
    import sqlite_store
    files = pack(saved, folder)
    index = sqlite_store.SqliteVecStore()
    for path, raw in sorted(files.items()):
        index.ingest_content(CORPUS, "default", path, path.rsplit("/", 1)[-1], raw,
                             {"size": len(raw)})
    search = Search(index, search_options())
    paths = sorted(files)
    mirror = usecase_select.Mirror(paths)
    rows = []
    try:
        for question, key, asked in QUESTIONS:
            contexts, basis = retrieve(question, paths, search, mirror)
            texts = [(c.get("text") or "").casefold() for c in contexts]
            found = any(key.casefold() in text for text in texts)
            pair = any(key.casefold() in text and asked.casefold() in text for text in texts)
            way = route(question, contexts, basis)
            rows.append({"question": question, "key": key, "found": found, "pair": pair,
                         "route": way, "unsourced": not found and way == "general",
                         "basis": basis, "passages": len(contexts),
                         "files": [(c.get("source_path") or "").rsplit("/", 1)[-1]
                                   for c in contexts]})
        general = []
        for question in GENERAL_QUESTIONS:
            contexts, basis = retrieve(question, paths, search, mirror)
            general.append({"question": question, "route": route(question, contexts, basis)})
    finally:
        index._conn.close()
    totals = {"questions": len(rows), "found": sum(r["found"] for r in rows),
              "pair": sum(r["pair"] for r in rows),
              "general": sum(r["route"] == "general" for r in rows),
              "unsourced": sum(r["unsourced"] for r in rows),
              "general_questions": len(general),
              "general_kept": sum(g["route"] == "general" for g in general)}
    setup = dict(setup or {}, code=code or "this tree", saved=saved, files=len(files),
                 top_k=TOP_K, folder=folder, faq_pairs=sum(len(p) for _, p in FAQ))
    lines = ["# Office chat on a product FAQ (R-K11)", ""]
    lines += ["- %s: %s" % item for item in sorted(setup.items())]
    lines += ["", "Found %(found)d/%(questions)d (question and answer in one passage "
              "%(pair)d), general route %(general)d, unsourced %(unsourced)d." % totals, "",
              "| Question | Found | Pair | Route | Basis | Files |",
              "| --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            r["question"], "yes" if r["found"] else "**no**", "yes" if r["pair"] else "no",
            r["route"], r["basis"], ", ".join(r["files"])))
    lines += ["", "General questions on the general-knowledge route: %(general_kept)d/"
              "%(general_questions)d." % totals, "", "| General question | Route |",
              "| --- | --- |"]
    lines += ["| %s | %s |" % (g["question"], g["route"]) for g in general]
    summary = "\n".join(lines) + "\n"
    write(os.path.join(out, "faq-summary.json"), {"setup": setup, "totals": totals,
                                                  "rows": rows, "general": general})
    write(os.path.join(out, "faq-summary.md"), summary)
    sys.stdout.write(summary)
    return 0
