# harness — paritás- / eval-harness (átvételi kapu)

Ez a **dev/CI eszköz**, amivel eldöntjük, hogy egy RAG-motor elég jó-e. **Nem
kerül** a készülékre. Pontosan a CoLearn-modell kapuja:

> Mi szállítjuk a **baseline** motort. A CoLearn motorját **csak akkor** cseréljük
> be, ha a harness bizonyítja, hogy **legalább olyan jó** ÉS **semmit nem szivárogtat**.

Ugyanazt a **v1 retrieval-kontraktust** hajtja, amit a híd (adapter) használ a
`rag_service` felé (`ViVeSec_AIBox_RAG_Interfesz_Spec.md` /
`drive_sync_api_spec.txt`): `/health`, `/ingest`, `/rag/search_context`,
`/index/drop/tree` — így pontosan úgy mér, ahogy az éles hívás.

Az izoláció **`corpus_id` szerinti** (egy drive = egy korpusz); ez a korpusz-határ
**maga az ACL elő-szűrő**. A harness ezt közvetlenül teszteli: minden fixture-dok a
saját korpuszába kerül, és egy gold-eset `allowed_file_ids` mezője dönti el, **mely
korpuszokat** érintheti a kérés. Tiltott dokumentum más korpuszban van, így a
korpusz-szkópú keresés **strukturálisan** nem adhatja vissza.

## Mit mér

**Minőség:** recall@k, precision@k, MRR, citation-rate (megjelent-e releváns passzus).
**Biztonság:** ACL-leak — hány találat esik az engedélyezett halmazon kívülre (vagy a
tiltott halmazba). **Ennek 0-nak kell lennie**; egyetlen szivárgás megbuktatja a futást.
**Teljesítmény:** latency p50 / p95.

## Átvételi kapu (`compare`)

A candidate (CoLearn) akkor cserélheti le a baseline-t, ha a **holdout** spliten:

1. **biztonság:** ACL-leak = 0 (kemény, nem alku tárgya)
2. **recall@k** ≥ baseline − eps
3. **citation-rate** ≥ baseline − eps
4. **latency p95** ≤ budget (alap: 1500 ms)

## Felépítés

| Fájl | Szerep |
|---|---|
| `client.py` | stdlib v1-kliens (`/health`, `/ingest`, `/rag/search_context`, `/index/drop/tree`) |
| `corpus.py` | fixture-korpusz betöltés + ingest; SMOKE: fájlonként egy korpusz, FULL: **drive-onként egy korpusz, sok fájllal** (path-alapú hit-feloldás) |
| `metrics.py` | recall@k / precision@k / MRR / citation / **ACL-leak** / latency |
| `runner.py` | egy motor futtatása egy gold-spliten → eset- és aggregált eredmény |
| `compare.py` | paritás-tábla + átvételi kapu (baseline vs candidate) |
| `cli.py` | belépési pont (`run`, `compare`, `system`), `--profile smoke|full` |
| `gen_corpus.py` | a **FULL profil generátora**: ~44 dok / 3 drive / ~110 kérdés, seed-determinisztikus (ültetett tények → gold-kérdések), mtime-szórás, edge-case fájlok |
| `adapter_client.py` | **2. szintű kliens**: az adapter ÉLES felülete (VVS-Drive header, sync-push check→content, `/ui/ask`+`/ui/poll` long-poll) |
| `system_eval.py` | **2. szintű rendszer-eval**: válasz-szintű metrikák — refusal-helyesség, answer-hit, citáció-validítás, **szám-grounding**, **answer-leak=0**, e2e latency |
| `fixtures/` | SMOKE: kézzel írt mini-korpusz (3 dok) — gyors regresszió |
| `fixtures_full/` | FULL: generált több-fájlos drive-korpusz (finance/hr/board) — a kapu szettje |
| `gold_set/` | `dev.jsonl`, `holdout.jsonl` (smoke) + `dev_full.jsonl`, `holdout_full.jsonl` (generált), governance README |

## Futtatás

```powershell
# 1) indítsd a rag_service-t (másik mappából), pl. fallback-embeddinggel devhez:
#    cd ../rag_service ; $env:VIVESEC_BACKEND="fallback"; python service.py   # :8090

# 2) egy motor kiértékelése a dev spliten (smoke = alapértelmezett profil):
python cli.py --split dev run --engine-url http://127.0.0.1:8090

# 2b) a TELJES (generált) kapu-szett futtatása:
python cli.py --profile full --split holdout run --engine-url http://127.0.0.1:8090

# 2c) a FULL szett újragenerálása (determinisztikus, seed=42):
python gen_corpus.py

# 3) paritás-kapu: candidate (CoLearn, 8091) vs baseline (ours, 8090), holdouton:
python cli.py --profile full --split holdout compare `
    --baseline-url http://127.0.0.1:8090 `
    --candidate-url http://127.0.0.1:8091 `
    --latency-budget-ms 1500

# 4) 2. SZINTŰ rendszer-eval a VALÓS production-úton (adapter /api/v1/ui/*):
#    sync-push ingest -> retrieval -> generálás -> válasz-szintű pontozás.
#    A --cleanup a futás után eldobja az eval-drive-okat a boxról.
python cli.py --profile full --split holdout system `
    --adapter-url http://192.168.0.181:8088 --cleanup
#    gyors minta:  --limit 12   ·   generálás nélküli környezetben (nincs
#    Ollama) a válasz-metrikák kihagyódnak, a transport/leak/citáció élő.
```

A kilépési kód nem-nulla, ha van ACL-leak vagy a kapu blokkolja a candidate-et —
így a CI elbukik. Token (opcionális): `--token` vagy `RAG_API_KEY` env (`X-API-Key`).

> Csak stdlib — nincs külső függőség. A `fixtures/` korpusz szintetikus
> (nem valós adat), hogy a kapu reprodukálható legyen.

## Use case kiértékelő (agent-tesztkészlet)

Az agent use case tesztkészletet (`docs/usecase/`, csak a fejlesztőgépen: 47 use case és a
bővített v2 UC01–10) futtatja egy önálló módú boxon, és az eredményt az etalonhoz méri. A
készlet bizalmas: a kimeneti mappa (`--out`) csak a repón kívül vagy a `docs/` alatt lehet,
mert a mentett válaszok idéznek a tesztdokumentumokból.

| Fájl | Szerep |
|---|---|
| `usecase_set.py` | a készlet beolvasása az index-munkafüzetből: tesztprompt, forrásfájlok, etalontáblák, kulcsellenőrzések (`openpyxl` kell hozzá) |
| `usecase_score.py` | pontozás: etalontáblák sorai és cellái érték szerint (a számcellák külön), kulcsellenőrzések fogódzói |
| `usecase_box.py` | az önálló box felülete: feltöltés a tárba, indexelés megvárása, kérdés külön beszélgetésben, törlés |
| `usecase_eval.py` | belépési pont: `list`, `score`, `run`, `report`, `pack`, `engine`, `engine-report`, `leaks`, `suggest`, `select`, `chat` |
| `usecase_pack.py` | az office agent munkacsomagja (A3, `adapter/workpack.py`) a use case-ekre, box nélkül |
| `usecase_engine.py` | az office agent (A4–A5, `adapter/office_agent.py`) a munkacsomagokon, egy modellszerverrel; a G1/G2 mérés |
| `usecase_variant.py` | egy eset változatai (átnevezett, átfogalmazott, hiányzó adat) egy helyi spec alapján |
| `usecase_leaks.py` | szivárgás-ellenőrzés: a készletek nevei és értékei nem lehetnek a módszertárban és a promptokban |
| `usecase_suggest.py` | a mappa nélküli feladat (E30 A8b) javaslatának mérése önálló boxon: a javaslat pontossága és a feladattá váló sima kérdések |
| `usecase_select.py` | a javaslat fájlválasztása box, modell és GPU nélkül (R-M6 / P3): a teszt meghajtójához hasonló szoba folyamaton belül, a RAG saját tárával |
| `usecase_chat.py` | az Office chat visszakeresése ugyanazon a szobán, az R-K9 előtt és után (K2): melyik eset fájljaiból jönnének a részletek |
| `usecase_leaks_allow.json` | a szivárgás-ellenőrzés engedélylistája: általános szavak, mindegyik indoklással |
| `usecase_holdout.json` | a félretett esetek: ezekre nem hangolunk, a `run`/`engine` csak `--holdout`-tal méri őket |

**Mit mér**

- **Táblák** (csak a v2-ben van etalontábla): az etalon minden sorát a kulcscellái alapján
  keresi az eredmény tábláiban és szövegsoraiban; a többi cellát érték szerint veti össze, az
  oszlopnevektől függetlenül. Tűrés: HUF ±1, százalék ±0,1 százalékpont, darabszám pontosan.
- **Kulcsellenőrzések:** az elvárt megállapítás azonosítóinak és számainak szerepelniük kell az
  eredményben. Ha egy hiányzik, a megállapítás biztosan nincs meg. Ha mind megvan, az még nem
  bizonyítja, hogy az állítás helyes, ezért ez **felső becslés**; a végső szót az index
  „Megfelelt / Nem” oszlopa mondja ki. Fogódzó nélküli tétel kézi ellenőrzésre marad.
- A megfogalmazást, az indoklást és a tiltott kimeneteket nem pontozza.

```powershell
python usecase_eval.py list --set v2

# egy máshol készült eredmény pontozása (a box válasza, táblás eredményleírás vagy markdown):
python usecase_eval.py score --set v2 --uc UC07 --result D:\eval\uc07.json

# futtatás boxon: a forrásmappa feltöltése, a tesztprompt megkérdezése, pontozás, törlés.
# A szobát csak a mérésre használd; egyszerre egy use case fájljai vannak benne.
python usecase_eval.py run --set v2 --out D:\eval\alap `
    --base-url http://127.0.0.1:8088 --user <felhasználó> --room <szoba> `
    --token-command "<azonosító tokent kiíró parancs>"
# A --lang (run, suggest; alapérték: Hungarian) kódot (hu, en, da, de) vagy nyelvnevet fogad; a
# box a nyelvnevet várja ("Hungarian"), ezért a harness azt küldi, az ismeretlen értéket
# elutasítja. Kóddal az adapter magyar-specifikus lépései kimaradnának, a megjegyzések angolul jönnének. válaszok újrapontozása (a pontozó változása után):
python usecase_eval.py report --out D:\eval\alap

# munkacsomagok box és modell nélkül: leltár, korlátok, kinyerés, táblabetöltés
# (--describe: a tervezőnek szánt leírás; --out: <eset>.pack.json és .pack.txt)
python usecase_eval.py pack --set v2 [--uc UC07] [--describe] [--out D:\eval\pack]

# az office agent a munkacsomagokon (box nélkül, csak modellszerver kell), futásonként
# pontozva; a kapu: use case-enként 10 futás, a számcellák >= 95%-a a futások többségében
# (legalább 6-ban). G2: szabálykinyeréssel és módszertárral (alapértelmezés), és módszertár
# nélkül is:
python usecase_eval.py engine --set v2 --uc UC07 UC09 UC10 --out D:\eval\g2 `
    --ollama-url http://127.0.0.1:18099 --model <modell> --num-ctx <a box num_ctx-e> --think off
python usecase_eval.py engine --set v2 --uc UC07 UC09 UC10 --out D:\eval\g2-nomethods `
    --methods off ...
# G1 (A4) megismétlése: --methods off --rules off
# a 3. lépés (receptek nélkül) megismétlése: --recipes off
# futásonként a riport is (A7; egy szerkesztőhívással több): --report on
# a mentett futások újrapontozása (a pontozó változása után; --spec a változat-spec, a
# régi, átnevezett futásokhoz):
python usecase_eval.py engine-report --out D:\eval\g2 [--spec <spec.json>]
```

Az `engine` minden futásról `<eset>.engine-<n>.json` eredményleírást (terv, követett módszerek,
paraméterek, kinyert szabályok, kérdések, lépések SQL-lel, motornapló, modellhívások ideje) és
`.score.json` pontszámot ír, a végén `engine-summary.md` összesítést: a módszertár és a
szabálykinyerés állása, futásonként a jó számcellák aránya, medián, legrosszabb futás, kapu, a
futások fajtája, a megfogalmazás-cellák medián aránya (csak tájékoztató), a követett módszerek,
a lefuttatott receptek, a javítókörök (bukott kontroll után) és a modellhívások száma,
hívásonkénti ideje. A hívás- és
időkorlát alapértelmezésben az agenté (`--max-model-calls`, `--max-seconds` felülírja).
**Receptek** (`--recipes on|off`, alapértelmezés `on`): a módszer tesztelt SQL-receptjében
(`adapter/office_recipes.py`) a modell csak a munkacsomag tábláit és oszlopait köti a recept
szerepeihez, a számokat a recept számolja. A Recipes oszlop módszerenként a kötés állását
mutatja: `done` (lefutott), `missing` (kötelező szerep nincs a csomagban, vagy egy megállító
ellenőrzés a javítás után is bukik: a futás `data_missing`-gel megáll), `failed` (a recept
lekérdezése hibára futott), `not_fitting` vagy `invalid` (a kötés nem illik vagy hibás; e
háromnál a tervező recept nélkül dolgozik).
**Riport** (`--report on|off`, alapértelmezés `off`): minden futás után az
`adapter/task_report.py` megírja a feladat riportját a futás modelljével (egy szerkesztőhívás és
legfeljebb egy javítás). A táblákat a kód veszi át az eredményből, a szerkesztő csak a köréjük
írt szöveget adja. A riport leírása a futás JSON-jába kerül (`report`), mellé
`<eset>.engine-<n>.docx` és `.xlsx`, az összesítőbe pedig egy Report tábla: a szerkesztő
állapota (`written`, `failed`, `error`), futásonként a szöveg számai közül a
megalapozottak (az eredményben, a kérésben vagy a csomag forrásaiban megtalálhatók) az első
válaszban és a javítás után, valamint a kitörölt mondatok száma. A riport szövegében a törlés
után nem marad megalapozatlan szám; a mérőszám az, hogy a szerkesztő mennyiszer próbálkozik
ilyennel.
`--think on` mellett a modell gondolkodása minden hívásban saját tokenkeretet kap a válaszé
fölött (`--think-budget`, alapértelmezés az agent `THINK_NUM_PREDICT`-je); ha kifogy, a hívás
válasz nélkül bukik. A
**számcellák** az etalontáblák számai: ezeket
számolja az agent. A többi cella (címke, név) megfogalmazás, jórészt a forrásból másolható; a
kapu nem nézi (a fejlesztési terv 5.2 pontja). A futás **fajtája** az első, ami illik rá:
`error` (a munkacsomag vagy az agent el sem indult), `ok` (a számok jók, akkor is, ha egy
mellékes lépés elbukott), `model` (modellszerver-hiba vagy használhatatlan terv), `limit`
(hívás- vagy időkorlát), `stop` (kérdéssel vagy üzenettel megállt: hiányzó bemenet,
`data_missing` – K1 óta a többit kiszámolja, részleges eredménnyel –; javítás után is bukó kontroll, `check_failed`, ekkor a táblák megmaradnak), `sql`
(egy lépés lekérdezése az utolsó próbálkozásig hibás), `done` (minden lépés lefutott, etalontábla
nincs), `silent` (lefutott, de a számok rosszak vagy hiányoznak, figyelmeztetés nélkül). A mért
futás nem áll meg a
tervező kérdésénél: a tervező alapértelmezett válaszával számol (`ask="assume"`), a kérdést
nyitottként jelzi. Az `--ask answer` kapcsolóval (K1) a box kérdés-útját követi: a futás a
kérdésnél megáll, a mért felhasználó a kérdés alapértelmezett válaszával (ennek híján az első
lehetőséggel, végül „nem tudom, dolgozz a fájlokkal”) válaszol, és a feladat új munkacsomaggal,
a válasszal mint paraméterrel és a kérdés szövegével újra fut, mint a `/ui/task/answer`; a box
köreinek száma (`ADAPTER_TASK_QUESTION_ROUNDS` alapértéke, 2) után feltételezéssel számol. A
futás leírása a köröket is tartalmazza (`rounds`). A `--num-ctx` legyen a boxon futó érték: más kontextusméret a közös
modellszervert a modell újratöltésére kényszeríti. A modellhívások „task” GPU-osztállyal mennek
(mint a boxon). A kilépési kód 1, ha valamelyik eset nem
teljesíti a kaput.

**Túlillesztés ellen (a fejlesztési terv 5.1 pontja).** Az alábbiak szabják meg, mikor
mondható el, hogy egy javítás általános szabály, és nem a mért esethez készült.

- **Szivárgás:** `python usecase_eval.py leaks [--sets v1 v2]`. A készletek fájl-, lap- és
  oszlopneveit, címkéit, azonosítóit, dátumait és jellemző számait keresi az
  `adapter/methods/*.json` szövegeiben és az `office_agent.py`, `office_extract.py`,
  `office_methods.py`, `office_recipes.py`, `task_report.py`, `office_suggest.py`
  szövegkonstansaiban (a riport kódból
  írt, négynyelvű állandó szövegei nélkül, ezeket modell nem látja), ékezettől és
  kis-nagybetűtől függetlenül. A
  kilépési kód 1, ha van találat. A riport bizalmas kifejezéseket nevez meg: ne írd követett
  fájlba.
- **Félretett esetek:** a `usecase_holdout.json` esetei kimaradnak a `run` és az `engine`
  alapfutásából. A `--holdout` kapcsolóval csak őket méri, ritkán, a hangolás lezárása után.
- **Változatok:** `--probe renamed|reworded|missing --spec <spec.json>`. A spec megnevezi a
  készlet fájljait és oszlopait, ezért bizalmas, mint maga a készlet: a `docs/` alatt tartsd. A
  formátuma a `usecase_variant.py` fejében van. A `renamed` változatban a fájlok, a lapok és
  az oszlopok új nevet kapnak, az oszlopok és a sorok sorrendje megváltozik, és bekerül egy
  felesleges oszlop. A `reworded` változat minden megfogalmazása külön eset. Az értékek
  nem változnak, így az etalon is marad. A `missing` változatból kimarad egy szükséges oszlop.
  Ez a próba megállítja a futást a tervező kérdésénél (`ask="stop"`), és akkor sikeres, ha a
  futás kérdéssel vagy hibával áll meg, és nem ad számot, vagy (K1 óta) a többit kiszámolja,
  de a kivett bemenetet hiányként nevezi meg, és az eredmény részleges (`data_missing` vagy
  `missing_input` nyitott pont). Hogy a kivett oszlop helyett nem áll-e be más szám, azt a
  futás kézi átnézése dönti el. A G2 akkor teljesül, ha a számcellák
  95%-a a változatokon is megvan.
- **Próbaidős módszerek:** a `"status": "trial"` módszert az adapter nem tölti be. A
  harness `--methods trial` kapcsolója hozzáveszi, így a módszer kipróbálható, mielőtt a
  státusza `active` lesz.

```powershell
python usecase_eval.py engine --set v2 --uc UC07 UC09 UC10 --out D:\eval\g2-renamed `
    --probe renamed --spec ..\docs\hu\eszkozok\office_agent\valtozatok\<spec>.json ...
```

A `pack` a készlet mappáját egy meghajtóra képezi le (`/storage/drives/usecase-<készlet>`), a
use case mappáját nevezi meg, és az `elvart_eredmeny` mappát eredménymappának adja meg, ahogy az
adapter teszi. A kinyerés folyamaton belül fut (`rag_service/document_extract.py`, ugyanaz a kód,
mint a `/rag/extract_document` mögött), ezért a `rag_service` csomagjai kellenek hozzá. Egy eset
akkor rendben, ha a csomag fájljai pontosan a `forras/` fájljai: semmi az elvárt eredményből vagy
másik use case-ből. A kilépési kód 1, ha bármelyik eset eltér vagy hibára fut.

A `--token-command` ott kell, ahol az adapter azonosítást követel
(`ADAPTER_IDENTITY_MODE=require`): a parancs a megadott felhasználó azonosító tokenjét írja ki.
A harness kulcsot nem kezel, a tokent nem naplózza, és a lejárat előtt újra lefuttatja a
parancsot. Tesztek: `python -m unittest usecase_eval_test` (szintetikus adat, box nélkül).

**Mappa nélküli feladat (E30 A8b).** A `suggest` az office agent feladatfelismerését és
fájljavaslatát méri egy önálló boxon (`ADAPTER_APP_MODE=workspace`,
`ADAPTER_OFFICE_AGENT=on`). Minden nem félretett eset `forras/` mappája egyszerre kerül a
szobába (`<szoba>/usecase-suggest/<eset>/`), így a javaslatnak a sok mappa közül kell a jót
megtalálnia. Esetenként a tesztprompt a `/api/v1/ui/task/suggest`-re megy: először `force`
nélkül (ez a felismerés: feladat, kérdés vagy bizonytalan, és mi döntött), és ha nem lett
javaslat, `force`-szal is (a felhasználó „futtasd feladatként” válasza). **Találat**, ha a
javaslat az eset minden forrásfájlját tartalmazza; a többletfájl nem rontja, a forrásfájlok
aránya a javaslatban a **pontosság**. Utána a `--questions` sima kérdései (alapból
`gold_set/dev_full.jsonl`) mennek `force` nélkül: a „task” hamis feladat, az „uncertain” a
választ kapja az ajánlattal. Semmi nem fut, a javaslatot rögtön elveti. A kimenet esetenként
`<eset>.suggest.json`, `questions.json`, `summary.json` és `summary.md`; az eset rekordjai
fájlneveket idéznek, ezért az `--out` a repón kívül vagy a `docs/` alatt legyen. A
félretett esetek sosem részei.

```powershell
python usecase_eval.py suggest --out D:\eval\a8b --user <felhasználó> --room <szoba> `
    --token-command "<azonosító tokent kiíró parancs>" --keep
# ugyanazokon a feltöltött fájlokon, más beállítású adapterrel (pl. modellel):
python usecase_eval.py suggest --out D:\eval\a8b-model ... --no-upload
```

A felismerés modellhívása (osztályozó) csak akkor fut, ha az adapter éri a modellt; modell
nélkül (`ADAPTER_GENERATE=off`) a jelzéses üzenet „uncertain”, a javaslat pontossága így is
mérhető.

**Fájlválasztás box nélkül (R-M6 / P3).** A `select` ugyanazt a fájlválasztást méri, de
box, modell és GPU nélkül: a nem félretett esetek forrásfájljai egy meghajtóra kerülnek
folyamaton belül, a RAG saját tára indexeli őket (`rag_service/sqlite_store.py`, a
fallback hash-beágyazással és a teljes szöveges indexszel), és minden eset tesztpromptja
az adapter javaslat-útján megy át (megnevezett fájl/mappa, tartalomkeresés 20 passzusa,
a táblák fejlécei a `/rag/table_headers` kódjával, a passzusok vektoros pontszáma és nyelve
(AK13), `office_suggest.propose`). Mér:
**fedés** (az eset forrásfájljainak aránya a javaslatban; találat, ha mind), **pontosság**
(a javasolt fájlok közül a forrásfájlok aránya), **idegen mappák** (a javaslat mappái,
amelyekben az esetnek nincs fájlja), és a kimaradt fájlok típusonként. Elrendezések:
`--layout cases` (esetenként egy mappa, mint a `suggest`-nél) és `--layout market` (a
2026-12-03-i újrateszt meghajtója: piaconként egy mappa a v1 index célpiaca szerint, az
esetek fájljai egymás mellett `UCnn__<név>` néven), `--layout flat` (a 2026-12-06-i teszt
meghajtója: minden eset fájljai egyetlen mappában, ugyanígy elnevezve), `--layout tree` (a
2026-12-06-i visszamérés „AI Use Case Teszt” szobája: esetenként egy `<UCnn_név>/forras/`
mappa a meghajtó gyökerén, a mappanév szavai is számítanak; X27); `--csv` a
munkafüzeteket lapra bontott CSV-kké alakítja, `--distractors` általános mappákat tesz
melléjük (itt írt tartalommal: sablonok, fájltípus-minták, a 2026-12-06-i meghajtó
`11_Sablon_E32b` és `12_Injekcio_teszt` mappájának mása; X22), `--all` a félretett eseteket is
méri. Az összesítő az idegen fájl nélküli eseteket és az idegen fájlok számát is írja. `--suggest-module` egy régebbi `office_suggest.py`-t mér
(pl. `git show <commit>:adapter/office_suggest.py` kimenetét), így a régi és az új
ugyanazon a szobán vethető össze. A beágyazás alapból nem a boxé (bge-m3); valódi
beágyazással `VIVESEC_BACKEND=ollama` és `OLLAMA_URL` (pl. a Spark GPU-kapuja tunnelen,
csak `/api/embed` hívások) mellett fut. A javaslat a passzusok pontszámát is súlyozza (AK13),
ezért a fallback-beágyazás pontszámai ott zajnak számítanak: változatok összevetéséhez a
valódi beágyazás a mérvadó. Az abszolút számokat valódi box dönti el, ez két
változat összevetésére való. A kimenet
`<eset>.select.json`, `select-summary.json` és `.md`; fájlneveket idéz, ezért az `--out`
a repón kívül vagy a `docs/` alatt legyen.

```powershell
python usecase_eval.py select --out D:\eval\select-market --layout market --csv --distractors
python usecase_eval.py select --out D:\eval\select-old --suggest-module D:\eval\office_suggest_old.py
python usecase_eval.py select --out D:\eval\select-holdout --holdout
python usecase_eval.py select --out D:\eval\select-flat --layout flat --csv --distractors --all
```

**Chat-visszakeresés box nélkül (K2 / R-K9).** A `chat` ugyanezen a szobán (`select`
elrendezései, `--csv`, `--distractors`) az Office chat visszakeresését méri: minden eset
tesztpromptja kétszer megy át (ahogy írva van, és az eset kódjával az elején: „UC11: …”),
két úton: `old` (az R-K9 előtti út: megnevezett fájlok, egy top-5 keresés 4000 tokenen,
utána a saját korábbi kimenetek kiszűrése) és `new` (az adapter `chat_focus.retrieve`
útja). Esetenként: a modellhez kerülő részletek közül a saját forrásfájlokból jövők aránya,
és a kimenet: `own` (csak a saját fájlokból), `mixed` (sajátból és más esetéből), `wrong`
(más esetéből, sajátból nem), `empty` (nincs részlet). `--saved` minden eset etalonját a
box mentési mappájába (`ViveSec/2026-12/`) teszi, mintha a tesztelő korábban elmentette
volna a választ; `--all` a félretett esetekkel együtt mér. A végén külön tábla a tesztelő
eseteiről (v1-UC03, v1-UC11, v1-UC19, v2-UC03). Kimenet: `<eset>.chat.json`,
`chat-summary.json` és `.md` (fájlneveket idéz: `--out` a repón kívül vagy a `docs/`
alatt). A beágyazás itt sem a boxé.

```powershell
python usecase_eval.py chat --out D:\eval\chat-market --csv --distractors --all
python usecase_eval.py chat --out D:\eval\chat-saved --csv --distractors --saved --all
```

**Termék-GYIK a chatben (R-K11).** A `faq` egy szintetikus viszonteladói csomagot épít
(egy technikai GYIK sok rövid kérdés–válasz párral, mellette termékleírás, viszonteladói
kézikönyv, versenytárs-összehasonlítás, demó-forgatókönyv, informatikai szabályzat és zaj;
a valódi csomag szövege nincs benne), a RAG saját tárával indexeli (fallback-beágyazás), és
15 rövid termékkérdést tesz fel úgy, ahogy az Office chat: `found` (a választ hordozó
részlet a modellhez kerül), `pair` (a GYIK kérdése és válasza egy részletben), `route`
(`sources`: a grounded út; `general`: a hybrid út, ahol általános tudás pótolhatja a hiányt;
`refused`: nincs részlet, a box „nem találtam” szövege), `unsourced` (nincs meg a részlet,
és az út `general`). Hat általános kérdésen azt is, hogy hybrid marad-e. `--folder` a
csomag gyökérmappája (alapértelmezés: `Vivesec`, mint a tesztelőnél – a box mentési
mappájának neve), `--saved` egy korábban elmentett, kitalált választ tesz a mentési
mappába, `--code` egy másik forrásfát mér (egy régebbi commit `git archive`-ja: annak
rag_service-e, poc-ja és adaptere, a saját visszakeresésével és útválasztásával; ha nincs
benne `office_grounding`, minden kérdés hybrid, mint a Sparkon a `locked_hybrid`-del).
Kimenet: `faq-summary.json` és `.md`.

```powershell
python usecase_eval.py faq --out D:\eval\faq-new
python usecase_eval.py faq --out D:\eval\faq-35 --code D:\eval\code-cd5f91f
python usecase_eval.py faq --out D:\eval\faq-35-tudastar --code D:\eval\code-cd5f91f --folder Tudastar
```

**Tudáscsomag v3, angol és német kérdés magyar forráson.** A
`knowledge_pack_v3.json` 14 angol, 10 magyar és 6 német kérdést, valamint a K24
kifogáskezelési esetet tartalmazza, mindet `must_find` forráskódokkal és független
`traps` csapdákkal. Az `knowledge_pack_eval.py` a megadott HU csomag összes
markdown fájlját egy RAG `sqlite-vec` tárba indexeli, az adapter
`chat_focus` útját futtatja, és jelenti a top-k forrásteljesítést. `VIVESEC_BACKEND=ollama`
és `OLLAMA_URL` mellett a valódi bge-m3 beágyazást használja; `--answers` a qwen
válaszát, nyelvét és a „nem találtam” kaput is méri.

```powershell
python knowledge_pack_eval.py --pack D:\forras\HU --out D:\eval\knowledge-v3 `
  --persist D:\eval\knowledge-v3.sqlite --answers
python knowledge_pack_eval.py --pack D:\forras\HU --out D:\eval\knowledge-en11 `
  --persist D:\eval\knowledge-v3.sqlite --answers --ids en11 en12
```

## Sablon-mintakészlet (E32, S0)

Szintetikus mintakészlet és pontozó a sablonkitöltéshez (R-M2, R-Kö5, R-M1). Kitalált cég
(Északi Fény Logisztika Kft.), öt eset: napi jelentés (DOCX-minta + napi CSV + jegyzet), heti
pénzügyi jelentés (XLSX képletekkel, három lap + a W48 adatai), jegyzőkönyv, szállítói
szerződés (saját cégadatok, üres e-mail/telefon a cégprofilból, 10%-os kötbérplafon, két fél)
és prezentáció a céges `.potx` mesteren; a napi jelentés „Szállított tömeg” sora a kiszállított
rendelések tömege. Két mérési eset még (E32b): `heti_penzugyi_osszesen` (a heti munkafüzet
„Összesen” sorral, 5 napos minta, 7 napos új hét: a tartomány bővül, a sor lejjebb csúszik; a
pontozó itt az etalon képleteit és tárolt értékeit méri, `formulas_vs: etalon`) és
`prezentacio_kereses` (a prezentáció, a vázlat a kérésben, nem fájlban; `slide_titles`: a diák
címe és sorrendje). Esetenként `minta/` (az előző időszak kitöltött mintája
vagy a céges sablon), `adat/` (az új időszak adatai), `etalon/` (az elvárt kimenet) és
`case.json` (prompt, mód, állandók, régi és új értékek, cégadatok, fő számok); a gyökérben
`company.json` (cégprofil-tények, a `company_profile.SCHEMA` kulcsaival).

A fájlokat a szkript írja (stdlib, determinisztikus: minden futás ugyanazokat a bájtokat adja),
a repóban nincsenek; az alapértelmezett kimenet, a `harness/template_out/` git-ignored.

| Fájl | Szerep |
|---|---|
| `template_set.py` | a készlet generálása (`generate`), és az önellenőrzés (`selfcheck`): minden etalon a mintájához mérve tiszta |
| `template_score.py` | egy eredményfájl pontozása az eset mintájához (és etalonjához) |
| `template_set_test.py` | determinizmus, a zárt OOXML-ellenőrzőn (`adapter/ooxml_guard.py`) átmenő fájlok, tiszta etalonok, szivárgó és képlet nélküli rossz eredmények |

```powershell
python template_set.py generate                     # -> template_out/
python template_set.py selfcheck --out C:\temp\tset
python template_score.py --case template_out\heti_penzugyi --output eredmeny.xlsx [--json]
```

A pontozó mérőszámai: **szerkezet** (DOCX: a blokksor – címsor stílus szerint, bekezdés,
felsorolás, tábla oszlopszámmal –, az ismétlődő felsorolás egy blokk; XLSX: a lapok sorrendben;
PPTX: mester, téma, elrendezések, képek megmaradtak és a diák a minta elrendezésein), **képletek**
(a minta képletcellái ugyanazzal a képlettel), **bemenő cellák** (a képletek által olvasott
konstans cellák: hány változott, hány egyezik az etalonnal), **szivárgás** (`leaks`: a minta
régi időszakának értékei a kimenetben; 0 kell), **állandók**, **új értékek**, **cégadatok**,
kitöltetlen **helyőrzők**, XLSX-nél a **fő számok**. Tiszta az eredmény, ha semmi nem szivárog,
a szerkezet 100%, és minden képlet, állandó, új érték és cégadat megvan. Az önellenőrzés a
mintát önmagához is méri (szerkezet 100%). A valódi modellel mért pontszám az S9 dolga.

A valódi modelles mérés (`template_eval.py`, S9) a készlet eseteit a box feladat- és chat-útján
futtatja (lásd a modul leírását), a Spark brókerén alagúton át, „task” GPU-osztállyal, egymás
után; a `--trace` kapcsoló a feladat-futás minden modellhívásának promptját és válaszát a
`run-<n>/trace.json`-ba is kiírja (hibakereséshez: mit látott a tervező, a jelölő, a kitöltő):

```powershell
python template_eval.py run --out <mappa> --runs 5 --scenarios napi_jelentes.task --trace
python template_eval.py run --out <mappa> --runs 3 --scenarios napi_jelentes.task --ask answer  # a kérdés-út (K1)
python template_eval.py summary --out <mappa> --before <korábbi mérés mappája>
python template_eval.py rescore --out <mappa> --set template_out   # a mentett kimenetek újrapontozása
```

A `--deck-render-url http://127.0.0.1:8086` kapcsolóval (a deck renderer, `deck_render/`) a
modell által tervezett deck a box vizuális ellenőrzésén is átmegy (`deck_vision`, egy modellhívás
a diák képeivel, `deck_check` fázis); a `run.json` `deck_vision` mezője a talált és a javított
hibákat mutatja. Nélküle nincs ellenőrzés, ahogy a renderer nélküli boxon.

## Prezentációk mérése (Office AI, 8. pont)

A `deck_set.py` 8 prezentációs esetet generál, determinisztikusan. Az esetek magyar és angol
kérést, táblás (CSV, XLSX) és szöveges (TXT, DOCX) forrást, vázlatfájlt (`*vazlat*`,
`*outline*`) és kért diacímeket fednek le, céges `.potx` mintával és a box saját mesterével. Az
esetek `case.json` fájljának `deck` blokkja írja le, mit kell mutatnia a decknek: a nyelvet, a
diaszám sávját, és hogy elvárt-e diagram, tábla és KPI. A `deck_eval.py` az eseteket a box
feladatútján futtatja (`template_eval.run_task`), és minden kimenetet két szempontból pontoz: a
tények a `template_score`, a kinézet a `deck_score` szerint (diák, pontok diánként, diagram,
tábla, KPI, üres és zsúfolt diák, kilógó szöveg, a box jegyzete a levágott tábla alatt, idegen
nyelvű szavak, ismétlődés, helyőrző, nyers oszlopnév, nyers szám a táblában (`0.9351`,
`63.0000`), belső útvonal (`/storage/...`), és félrevezető diagram: vonaldiagram, amelynek
sorozatai az időszakok, a tengelyén pedig nincs időszak, vagy ismétlődő kategória). Rögzíti a
`deck_vision` találatait is. A deck jegy 5-ről indul, és
problémafajtánként eggyel csökken. A végső ítéletet a kontaktlapok (`run-<n>/sheet.png`) kézi
átnézése adja.

```powershell
ssh -N -L 18094:127.0.0.1:8094 vvsaibadmin@192.168.0.161   # a Spark GPU-kapuja, külön ablakban
$env:PYTHONIOENCODING = "utf-8"
python deck_set.py generate --out C:\temp\deckmeres\set     # alapértelmezés: harness/deck_out
python deck_eval.py run --set C:\temp\deckmeres\set --out <mappa> --soffice --runs 2
python deck_eval.py run --set ... --out ... --scenarios hu_tabla_terv en_table_plan --no-vision
python deck_eval.py summary --out <mappa> --before <korábbi mérés mappája>
python deck_eval.py rescore --set C:\temp\deckmeres\set --out <mappa> --soffice
```

A `--soffice [PATH]` kapcsoló a helyi LibreOffice-t használja (alapértelmezés: `C:\Program
Files\LibreOffice\program\soffice.exe`; PyMuPDF kell hozzá). Ezzel készülnek a `deck_vision`
képei, az `output.pdf` (a lapról kilógó szöveget ebből méri) és a kontaktlap. A
`--deck-render-url` helyette a box rendererét használja alagúton át; ekkor csak képek készülnek,
kilógásmérés nincs. Renderelő nélkül a deck pontozása megmarad, de nincs vizuális ellenőrzés és
nincs kontaktlap. Az alapértelmezett modell: `qwen4:35b-a3b`, num_ctx 65536, think off (mint a
boxon). A `summary.md` esetenként és futásonként sorolja fel az eredményeket. A unit tesztek
(`deck_*_test.py`) mockolt modellel futnak, ezért a valódi modell deckjeiről nem mondanak semmit.
A nyelvi és a zsúfoltsági jelzés heurisztika.
