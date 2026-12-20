import type { Lang } from "./i18n";
import { SCHEDULE_TEXT } from "./schedule-i18n";

/* Exact full-string translations for agents, quick actions, sub-actions
   and AI agent output text. Keyed by the English source string. */
export type Tri = [hu: string, da: string, de: string];
const M: Record<string, Tri> = {
  // ---- F2 (R-M12): scheduled tasks ----
  "Weekly on {days}, ready by {time}": [
    "Hetente: {days}, kész: {time}",
    "Ugentligt: {days}, klar kl. {time}",
    "Wöchentlich: {days}, fertig um {time}",
  ],
  "On the last day of each month, ready by {time}": [
    "Minden hónap utolsó napján, kész: {time}",
    "Den sidste dag i hver måned, klar kl. {time}",
    "Am letzten Tag jedes Monats, fertig um {time}",
  ],
  "Monthly on day {day}, ready by {time}": [
    "Havonta, a hónap {day}. napján, kész: {time}",
    "Månedligt den {day}., klar kl. {time}",
    "Monatlich am {day}., fertig um {time}",
  ],
  "Monday to Friday, ready by {time}": [
    "Hétfőtől péntekig, kész: {time}",
    "Mandag til fredag, klar kl. {time}",
    "Montag bis Freitag, fertig um {time}",
  ],
  "Every day, ready by {time}": [
    "Minden nap, kész: {time}",
    "Hver dag, klar kl. {time}",
    "Jeden Tag, fertig um {time}",
  ],
  "the box was off at the time": [
    "a box akkor ki volt kapcsolva",
    "boksen var slukket på det tidspunkt",
    "die Box war zu der Zeit ausgeschaltet",
  ],
  "the previous run was still going": [
    "az előző futás még tartott",
    "den forrige kørsel var stadig i gang",
    "der vorherige Lauf lief noch",
  ],
  "you no longer have access to a drive of the task": [
    "már nincs hozzáférése a feladat egyik meghajtójához",
    "du har ikke længere adgang til et af opgavens drev",
    "Sie haben keinen Zugriff mehr auf ein Laufwerk der Aufgabe",
  ],
  "your access is locked": [
    "a hozzáférése zárolva van",
    "din adgang er spærret",
    "Ihr Zugang ist gesperrt",
  ],
  "the files could not be reached": [
    "a fájlok nem voltak elérhetők",
    "filerne kunne ikke nås",
    "die Dateien waren nicht erreichbar",
  ],
  "your access could not be checked": [
    "a hozzáférését nem lehetett ellenőrizni",
    "din adgang kunne ikke kontrolleres",
    "Ihr Zugang konnte nicht geprüft werden",
  ],
  "too many tasks were waiting": [
    "túl sok feladat várakozott",
    "for mange opgaver ventede",
    "zu viele Aufgaben warteten",
  ],
  "paused by you": ["Ön szüneteltette", "sat på pause af dig", "von Ihnen pausiert"],
  "unknown reason": ["ismeretlen ok", "ukendt årsag", "unbekannter Grund"],
  "Scheduled task completed and saved: {path}": [
    "Az ütemezett feladat elkészült és mentve: {path}",
    "Den planlagte opgave er færdig og gemt: {path}",
    "Die geplante Aufgabe ist fertig und gespeichert: {path}",
  ],
  "Scheduled task completed and saved.": [
    "Az ütemezett feladat elkészült és mentve.",
    "Den planlagte opgave er færdig og gemt.",
    "Die geplante Aufgabe ist fertig und gespeichert.",
  ],
  "Scheduled task completed, but it could not be saved to the drive: download it.": [
    "Az ütemezett feladat elkészült, de nem került a meghajtóra: töltse le.",
    "Den planlagte opgave er færdig, men kunne ikke gemmes på drevet: download den.",
    "Die geplante Aufgabe ist fertig, konnte aber nicht auf dem Laufwerk gespeichert werden: Laden Sie sie herunter.",
  ],
  "Scheduled task completed; the drive could not be reached, so the box sends it there when the connection is back. You can also download it.":
    [
      "Az ütemezett feladat elkészült; a meghajtó nem volt elérhető, ezért a box odaküldi, amint helyreáll a kapcsolat. Addig is letöltheti.",
      "Den planlagte opgave er færdig; drevet kunne ikke nås, så boksen sender den dertil, når forbindelsen er tilbage. Du kan også downloade den.",
      "Die geplante Aufgabe ist fertig; das Laufwerk war nicht erreichbar, daher sendet die Box sie dorthin, sobald die Verbindung wieder steht. Sie können sie auch herunterladen.",
    ],
  "Scheduled task: partial result, review and approve it.": [
    "Ütemezett feladat: részeredmény, nézze át és hagyja jóvá.",
    "Planlagt opgave: delvist resultat, gennemgå og godkend det.",
    "Geplante Aufgabe: Teilergebnis, bitte prüfen und freigeben.",
  ],
  "The scheduled task asked a question: answer it and it continues.": [
    "Az ütemezett feladat kérdést tett fel: válaszoljon, és a futás folytatódik.",
    "Den planlagte opgave har stillet et spørgsmål: svar, så fortsætter den.",
    "Die geplante Aufgabe hat eine Frage gestellt: Antworten Sie, dann läuft sie weiter.",
  ],
  "Scheduled task completed, but it was not saved: open it to save it.": [
    "Az ütemezett feladat elkészült, de nem lett mentve: nyissa meg a mentéshez.",
    "Den planlagte opgave er færdig, men blev ikke gemt: åbn den for at gemme den.",
    "Die geplante Aufgabe ist fertig, wurde aber nicht gespeichert: Öffnen Sie sie zum Speichern.",
  ],
  "The scheduled task did not run {n} times: {reason}.": [
    "Az ütemezett feladat {n} alkalommal nem futott: {reason}.",
    "Den planlagte opgave kørte ikke {n} gange: {reason}.",
    "Die geplante Aufgabe lief {n}-mal nicht: {reason}.",
  ],
  "The scheduled task did not run: {reason}.": [
    "Az ütemezett feladat nem futott: {reason}.",
    "Den planlagte opgave kørte ikke: {reason}.",
    "Die geplante Aufgabe lief nicht: {reason}.",
  ],
  "The scheduled task was interrupted (the box restarted).": [
    "Az ütemezett feladat megszakadt (a box újraindult).",
    "Den planlagte opgave blev afbrudt (boksen genstartede).",
    "Die geplante Aufgabe wurde unterbrochen (die Box wurde neu gestartet).",
  ],
  "The scheduled task did not complete.": [
    "Az ütemezett feladat nem készült el.",
    "Den planlagte opgave blev ikke færdig.",
    "Die geplante Aufgabe wurde nicht fertig.",
  ],
  "Completed late ({time})": [
    "Késve készült el ({time})",
    "Færdig for sent ({time})",
    "Verspätet fertig ({time})",
  ],
  "Scheduling is available only in the Office AI opened from the ViVeSecBox for now.": [
    "Ütemezni egyelőre csak a ViVeSecBoxból megnyitott Office AI-ban lehet.",
    "Planlægning er indtil videre kun mulig i Office AI åbnet fra ViVeSecBox.",
    "Die Planung ist vorerst nur in der aus der ViVeSecBox geöffneten Office AI möglich.",
  ],
  "Scheduling is not switched on on this box.": [
    "Az ütemezés ezen a boxon nincs bekapcsolva.",
    "Planlægning er ikke slået til på denne boks.",
    "Die Planung ist auf dieser Box nicht eingeschaltet.",
  ],
  "Approve the result before scheduling the task.": [
    "Az ütemezés előtt hagyja jóvá az eredményt.",
    "Godkend resultatet, før du planlægger opgaven.",
    "Geben Sie das Ergebnis frei, bevor Sie die Aufgabe planen.",
  ],
  "The schedule is not valid: check the days and the time.": [
    "Az ütemezés nem érvényes: ellenőrizze a napokat és az időpontot.",
    "Planen er ikke gyldig: kontrollér dagene og tidspunktet.",
    "Der Zeitplan ist ungültig: Prüfen Sie die Tage und die Uhrzeit.",
  ],
  "A drive of the task is outside the rooms you may use.": [
    "A feladat egyik meghajtója kívül esik az Ön által használható termeken.",
    "Et af opgavens drev ligger uden for de rum, du må bruge.",
    "Ein Laufwerk der Aufgabe liegt außerhalb der Räume, die Sie nutzen dürfen.",
  ],
  "You have reached the number of schedules allowed on this box.": [
    "Elérte az ezen a boxon engedélyezett ütemezések számát.",
    "Du har nået det antal planer, der er tilladt på denne boks.",
    "Sie haben die auf dieser Box erlaubte Anzahl von Zeitplänen erreicht.",
  ],
  "The schedule was not found: it may have been deleted.": [
    "Az ütemezés nem található: lehet, hogy törölték.",
    "Planen blev ikke fundet: den er muligvis slettet.",
    "Der Zeitplan wurde nicht gefunden: Er wurde möglicherweise gelöscht.",
  ],
  "Task scheduled": ["Feladat ütemezve", "Opgave planlagt", "Aufgabe geplant"],
  "The next result is ready by {time}.": [
    "A következő eredmény elkészül: {time}.",
    "Næste resultat er klar kl. {time}.",
    "Das nächste Ergebnis ist fertig um {time}.",
  ],
  "{time} (your time: {local})": [
    "{time} (az Ön ideje: {local})",
    "{time} (din tid: {local})",
    "{time} (Ihre Zeit: {local})",
  ],
  "Schedule…": ["Ütemezés…", "Planlæg…", "Planen…"],
  "Schedule the task": ["A feladat ütemezése", "Planlæg opgaven", "Aufgabe planen"],
  Repeat: ["Ismétlés", "Gentag", "Wiederholen"],
  Daily: ["Naponta", "Dagligt", "Täglich"],
  Weekly: ["Hetente", "Ugentligt", "Wöchentlich"],
  Monthly: ["Havonta", "Månedligt", "Monatlich"],
  "Only on weekdays (Monday to Friday)": [
    "Csak hétköznap (hétfőtől péntekig)",
    "Kun på hverdage (mandag til fredag)",
    "Nur an Werktagen (Montag bis Freitag)",
  ],
  "Day of the month": ["A hónap napja", "Dag i måneden", "Tag des Monats"],
  "Last day of the month": [
    "A hónap utolsó napja",
    "Månedens sidste dag",
    "Letzter Tag des Monats",
  ],
  "Ready by": ["Kész legyen", "Klar kl.", "Fertig um"],
  "time of the box ({zone})": [
    "a box ideje ({zone})",
    "boksens tid ({zone})",
    "Zeit der Box ({zone})",
  ],
  "Your browser is in {zone}: enter the time in the box's time zone.": [
    "A böngészője időzónája: {zone}. Az időt a box időzónájában adja meg.",
    "Din browser er i {zone}: angiv tidspunktet i boksens tidszone.",
    "Ihr Browser steht auf {zone}: Geben Sie die Zeit in der Zeitzone der Box ein.",
  ],
  "The box starts the task earlier, at about {time}.": [
    "A box korábban, kb. {time}-kor indítja a feladatot.",
    "Boksen starter opgaven tidligere, ca. kl. {time}.",
    "Die Box startet die Aufgabe früher, gegen {time}.",
  ],
  "During the working day the run waits in line with the other tasks: an early-morning time is better.":
    [
      "Napközben a futás a többi feladattal együtt sorban áll: jobb egy kora reggeli időpont.",
      "I arbejdstiden venter kørslen i kø med de andre opgaver: et tidligt morgentidspunkt er bedre.",
      "Tagsüber wartet der Lauf mit den anderen Aufgaben in der Warteschlange: Eine frühe Morgenzeit ist besser.",
    ],
  "Choose a time in steps of 5 minutes.": [
    "Az időpontot 5 perces lépésben válassza.",
    "Vælg et tidspunkt i trin på 5 minutter.",
    "Wählen Sie eine Uhrzeit in 5-Minuten-Schritten.",
  ],
  "Save as": ["Mentés formája", "Gem som", "Speichern als"],
  "The filled sample ({format})": [
    "A kitöltött minta ({format})",
    "Den udfyldte skabelon ({format})",
    "Die ausgefüllte Vorlage ({format})",
  ],
  "Report as DOCX": ["Jelentés DOCX-ként", "Rapport som DOCX", "Bericht als DOCX"],
  "Report as XLSX": ["Jelentés XLSX-ként", "Rapport som XLSX", "Bericht als XLSX"],
  "Report as PPTX": ["Jelentés PPTX-ként", "Rapport som PPTX", "Bericht als PPTX"],
  "The request that runs": ["A futó kérés", "Anmodningen, der køres", "Die ausgeführte Anfrage"],
  "A week, month or quarter named in the request moves with each run and keeps its distance from the run's day; words like 'last week' are read from the run's day.":
    [
      "A kérésben megnevezett hét, hónap vagy negyedév minden futással eltolódik, és megtartja a távolságát a futás napjától; az olyan szavakat, mint a „múlt hét”, a futás napjától értelmezi.",
      "En uge, måned eller et kvartal nævnt i anmodningen flyttes med hver kørsel og bevarer afstanden til kørselsdagen; ord som »sidste uge« læses ud fra kørselsdagen.",
      "Eine in der Anfrage genannte Woche, ein Monat oder ein Quartal verschiebt sich mit jedem Lauf und behält den Abstand zum Tag des Laufs; Wörter wie „letzte Woche“ werden vom Tag des Laufs aus gelesen.",
    ],
  "Only a complete result is saved automatically, marked 'Scheduled run, without human approval'. A partial result waits for your approval; a question or an error only shows in the task list.":
    [
      "Csak a hibátlan (Kész) eredményt menti automatikusan, „Ütemezett futás, emberi jóváhagyás nélkül” jelöléssel. A részeredmény az Ön jóváhagyására vár; a kérdés vagy a hiba csak a feladatlistában jelenik meg.",
      "Kun et fuldstændigt resultat gemmes automatisk, mærket »Planlagt kørsel, uden menneskelig godkendelse«. Et delvist resultat venter på din godkendelse; et spørgsmål eller en fejl vises kun i opgavelisten.",
      "Nur ein vollständiges Ergebnis wird automatisch gespeichert, gekennzeichnet mit „Geplanter Lauf, ohne menschliche Freigabe“. Ein Teilergebnis wartet auf Ihre Freigabe; eine Frage oder ein Fehler erscheint nur in der Aufgabenliste.",
    ],
  "Each run reads the folders as they are then and checks your access again; without access to a drive the schedule pauses.":
    [
      "Minden futás a mappák akkori tartalmát olvassa, és újra ellenőrzi a hozzáférését; egy meghajtóhoz való jog nélkül az ütemezés szünetel.",
      "Hver kørsel læser mapperne, som de er på det tidspunkt, og kontrollerer din adgang igen; uden adgang til et drev sættes planen på pause.",
      "Jeder Lauf liest die Ordner so, wie sie dann sind, und prüft Ihren Zugriff erneut; ohne Zugriff auf ein Laufwerk wird der Zeitplan pausiert.",
    ],
  Schedule: ["Ütemezés", "Planlæg", "Planen"],
  "Last run: saved": [
    "Legutóbbi futás: mentve",
    "Sidste kørsel: gemt",
    "Letzter Lauf: gespeichert",
  ],
  "Paused: {reason}": ["Szünetel: {reason}", "På pause: {reason}", "Pausiert: {reason}"],
  "Next result ready by {time}, starts at about {start}": [
    "Következő eredmény: {time}, indulás kb. {start}",
    "Næste resultat klar {time}, starter ca. {start}",
    "Nächstes Ergebnis fertig {time}, Start gegen {start}",
  ],
  "Resume the schedule": ["Ütemezés folytatása", "Genoptag planen", "Zeitplan fortsetzen"],
  "Pause the schedule": ["Ütemezés szüneteltetése", "Sæt planen på pause", "Zeitplan pausieren"],
  "Delete the schedule": ["Ütemezés törlése", "Slet planen", "Zeitplan löschen"],
  Schedules: ["Ütemezések", "Planer", "Zeitpläne"],
  "Times are the box's time ({zone}).": [
    "Az időpontok a box idejében értendők ({zone}).",
    "Tidspunkterne er boksens tid ({zone}).",
    "Die Zeiten sind die Zeit der Box ({zone}).",
  ],
  "Saved by the schedule at {time}, without human approval.": [
    "Az ütemezés mentette ekkor: {time}, emberi jóváhagyás nélkül.",
    "Gemt af planen {time}, uden menneskelig godkendelse.",
    "Vom Zeitplan gespeichert am {time}, ohne menschliche Freigabe.",
  ],
  "Scheduled task run": ["Ütemezett futás", "Planlagt kørsel", "Geplanter Lauf"],
  "Scheduled task": ["Ütemezett feladat", "Planlagt opgave", "Geplante Aufgabe"],
  "Did not run: {reason}": [
    "Nem futott: {reason}",
    "Kørte ikke: {reason}",
    "Nicht gelaufen: {reason}",
  ],
  Scheduled: ["Ütemezett", "Planlagt", "Geplant"],
  "Ready: the schedule saved it without human approval.": [
    "Kész: az ütemezés emberi jóváhagyás nélkül mentette.",
    "Klar: planen gemte det uden menneskelig godkendelse.",
    "Fertig: Der Zeitplan hat es ohne menschliche Freigabe gespeichert.",
  ],
  // ---- F2 (R-M12) 2nd round: run now, edit, target, preview, run and schedule ----
  "The previous run of this schedule is still going.": [
    "Az ütemezés előző futása még tart.",
    "Planens forrige kørsel er stadig i gang.",
    "Der vorige Lauf dieses Zeitplans läuft noch.",
  ],
  "The schedule switches on when you approve the first result.": [
    "Az ütemezés akkor kapcsol be, amikor jóváhagyja az első eredményt.",
    "Planen slås til, når du godkender det første resultat.",
    "Der Zeitplan wird aktiv, wenn Sie das erste Ergebnis freigeben.",
  ],
  "The schedule paused: your access is locked.": [
    "Az ütemezés szünetel: a hozzáférése zárolva van.",
    "Planen er sat på pause: din adgang er låst.",
    "Der Zeitplan ist pausiert: Ihr Zugang ist gesperrt.",
  ],
  "Too many tasks are waiting: try again later.": [
    "Túl sok feladat várakozik: próbálja újra később.",
    "For mange opgaver venter: prøv igen senere.",
    "Zu viele Aufgaben warten: Versuchen Sie es später erneut.",
  ],
  "The files cannot be reached right now: try again later.": [
    "A fájlok most nem érhetők el: próbálja újra később.",
    "Filerne kan ikke nås lige nu: prøv igen senere.",
    "Die Dateien sind gerade nicht erreichbar: Versuchen Sie es später erneut.",
  ],
  "Your access cannot be checked right now: try again later.": [
    "A hozzáférését most nem lehet ellenőrizni: próbálja újra később.",
    "Din adgang kan ikke kontrolleres lige nu: prøv igen senere.",
    "Ihr Zugang kann gerade nicht geprüft werden: Versuchen Sie es später erneut.",
  ],
  "The filled sample": ["A kitöltött minta", "Den udfyldte skabelon", "Die ausgefüllte Vorlage"],
  "Save to": ["Mentés ide", "Gem i", "Speichern in"],
  "only the drives you may use": [
    "csak az Ön számára elérhető meghajtók",
    "kun de drev, du må bruge",
    "nur die Laufwerke, die Sie nutzen dürfen",
  ],
  "The next run asks (run date: {date})": [
    "A következő futás kérése (a futás napja: {date})",
    "Næste kørsel spørger (kørselsdato: {date})",
    "Der nächste Lauf fragt (Laufdatum: {date})",
  ],
  "Periods moved to the run: {shifts}": [
    "A futáshoz eltolt időszakok: {shifts}",
    "Perioder flyttet til kørslen: {shifts}",
    "Auf den Lauf verschobene Zeiträume: {shifts}",
  ],
  "Run and schedule": ["Futtatás és ütemezés", "Kør og planlæg", "Ausführen und planen"],
  "The task runs now; the schedule switches on when you approve its first result.": [
    "A feladat most lefut; az ütemezés akkor kapcsol be, amikor jóváhagyja az első eredményét.",
    "Opgaven kører nu; planen slås til, når du godkender dens første resultat.",
    "Die Aufgabe läuft jetzt; der Zeitplan wird aktiv, wenn Sie ihr erstes Ergebnis freigeben.",
  ],
  "The schedule did not switch on": [
    "Az ütemezés nem kapcsolt be",
    "Planen blev ikke slået til",
    "Der Zeitplan wurde nicht aktiviert",
  ],
  "Schedule switched on": ["Az ütemezés bekapcsolt", "Planen er slået til", "Zeitplan aktiviert"],
  "Schedule saved": ["Ütemezés mentve", "Planen er gemt", "Zeitplan gespeichert"],
  "Save the schedule": ["Ütemezés mentése", "Gem planen", "Zeitplan speichern"],
  "The scheduled task started": [
    "Az ütemezett feladat elindult",
    "Den planlagte opgave er startet",
    "Die geplante Aufgabe wurde gestartet",
  ],
  "The result appears in the task list.": [
    "Az eredmény a feladatlistában jelenik meg.",
    "Resultatet vises i opgavelisten.",
    "Das Ergebnis erscheint in der Aufgabenliste.",
  ],
  "Waiting: it switches on when you approve the first result.": [
    "Várakozik: akkor kapcsol be, amikor jóváhagyja az első eredményt.",
    "Venter: slås til, når du godkender det første resultat.",
    "Wartet: wird aktiv, wenn Sie das erste Ergebnis freigeben.",
  ],
  "Run now (the next scheduled time stays)": [
    "Futtatás most (a következő ütemezett időpont nem változik)",
    "Kør nu (næste planlagte tidspunkt bevares)",
    "Jetzt ausführen (der nächste geplante Zeitpunkt bleibt)",
  ],
  "Edit the schedule": ["Ütemezés szerkesztése", "Rediger planen", "Zeitplan bearbeiten"],
  "The task started, but the schedule was not kept": [
    "A feladat elindult, de az ütemezés nem jött létre",
    "Opgaven er startet, men planen blev ikke gemt",
    "Die Aufgabe wurde gestartet, aber der Zeitplan wurde nicht gespeichert",
  ],
  "Task started and scheduled": [
    "A feladat elindult és ütemezve van",
    "Opgaven er startet og planlagt",
    "Aufgabe gestartet und geplant",
  ],
  // ---- F1 (R-M11): the user's own profile in the settings menu ----
  "My profile": ["Saját profil", "Min profil", "Mein Profil"],
  "Edit my profile": ["Profil szerkesztése", "Rediger min profil", "Profil bearbeiten"],
  "Fill in your personal profile for a personalised result.": [
    "A személyre szabott eredmény érdekében töltsd ki a személyes profilodat.",
    "Udfyld din personlige profil for at få et personligt tilpasset resultat.",
    "Füllen Sie Ihr persönliches Profil aus, um ein personalisiertes Ergebnis zu erhalten.",
  ],
  "Fill in now": ["Kitöltöm most", "Udfyld nu", "Jetzt ausfüllen"],
  Later: ["Később", "Senere", "Später"],
  "The assistant uses your profile only as background: who you are and how you like answers. It is never quoted as a source, and only you can see or change it.":
    [
      "Az asszisztens a profilját csak háttérként használja: hogy kicsoda, és milyen válaszokat szeret. Forrásként soha nem idézi, és csak Ön láthatja vagy módosíthatja.",
      "Assistenten bruger kun din profil som baggrund: hvem du er, og hvordan du foretrækker svar. Den citeres aldrig som kilde, og kun du kan se eller ændre den.",
      "Der Assistent nutzt Ihr Profil nur als Hintergrund: wer Sie sind und welche Antworten Sie bevorzugen. Es wird nie als Quelle zitiert, und nur Sie können es sehen oder ändern.",
    ],
  Responsibilities: ["Felelősségi kör", "Ansvarsområder", "Verantwortungsbereich"],
  "Frequent tasks": ["Gyakori feladatok", "Hyppige opgaver", "Häufige Aufgaben"],
  "One task per line, at most {n}.": [
    "Soronként egy feladat, legfeljebb {n}.",
    "Én opgave pr. linje, højst {n}.",
    "Eine Aufgabe pro Zeile, höchstens {n}.",
  ],
  "Answer style": ["Válaszstílus", "Svarstil", "Antwortstil"],
  Default: ["Alapértelmezett", "Standard", "Standard"],
  Concise: ["Tömör", "Kortfattet", "Knapp"],
  Detailed: ["Részletes", "Detaljeret", "Ausführlich"],
  "Bullet points": ["Felsorolás", "Punktopstilling", "Stichpunkte"],
  "Form of address": ["Megszólítás", "Tiltaleform", "Anrede"],
  Informal: ["Tegező", "Uformel (du)", "Informell (du)"],
  Formal: ["Magázó", "Formel (De)", "Formell (Sie)"],
  "Base language": ["Alapnyelv", "Grundsprog", "Grundsprache"],
  "Not set": ["Nincs megadva", "Ikke angivet", "Nicht festgelegt"],
  "Always answer in this language, even when I ask in another one": [
    "Mindig ezen a nyelven válaszoljon, akkor is, ha más nyelven kérdezek",
    "Svar altid på dette sprog, også når jeg spørger på et andet",
    "Immer in dieser Sprache antworten, auch wenn ich in einer anderen frage",
  ],
  "Profile saved.": ["Profil mentve.", "Profil gemt.", "Profil gespeichert."],
  "Your profile was changed in another window. The latest version is shown; make your changes again.":
    [
      "A profilja egy másik ablakban módosult. A legfrissebb változat látható; végezze el újra a módosításait.",
      "Din profil blev ændret i et andet vindue. Den nyeste version vises; foretag dine ændringer igen.",
      "Ihr Profil wurde in einem anderen Fenster geändert. Die neueste Version wird angezeigt; nehmen Sie Ihre Änderungen erneut vor.",
    ],
  "Check this field: {field}.": [
    "Ellenőrizze ezt a mezőt: {field}.",
    "Kontrollér dette felt: {field}.",
    "Prüfen Sie dieses Feld: {field}.",
  ],
  "The profile could not be loaded.": [
    "A profil nem tölthető be.",
    "Profilen kunne ikke indlæses.",
    "Das Profil konnte nicht geladen werden.",
  ],
  "The profile could not be saved.": [
    "A profil nem menthető.",
    "Profilen kunne ikke gemmes.",
    "Das Profil konnte nicht gespeichert werden.",
  ],
  // ---- E32 S8b: the sample of an office task ----
  "Not the sample: use it as data": [
    "Nem minta: adatként használja",
    "Ikke skabelonen: brug den som data",
    "Nicht die Vorlage: als Daten verwenden",
  ],
  "Use as the sample": ["Használja mintaként", "Brug som skabelon", "Als Vorlage verwenden"],
  "{name} looks like a sample by its folder. Use it as the sample?": [
    "A(z) {name} a mappája alapján mintának látszik. Használjam mintaként?",
    "{name} ligner en skabelon ud fra sin mappe. Skal den bruges som skabelon?",
    "{name} sieht nach seinem Ordner wie eine Vorlage aus. Als Vorlage verwenden?",
  ],
  "{name} is a template file. Use it as the sample?": [
    "A(z) {name} sablonfájl. Használjam mintaként?",
    "{name} er en skabelonfil. Skal den bruges som skabelon?",
    "{name} ist eine Vorlagendatei. Als Vorlage verwenden?",
  ],
  "{name} looks like a sample by its name. Use it as the sample?": [
    "A(z) {name} a neve alapján mintának látszik. Használjam mintaként?",
    "{name} ligner en skabelon ud fra sit navn. Skal den bruges som skabelon?",
    "{name} sieht nach seinem Namen wie eine Vorlage aus. Als Vorlage verwenden?",
  ],
  "No, it is data": ["Nem, adat", "Nej, det er data", "Nein, das sind Daten"],
  "Remove the sample": ["Minta eltávolítása", "Fjern skabelonen", "Vorlage entfernen"],
  "Template from the library": [
    "Sablon a sablontárból",
    "Skabelon fra skabelonbiblioteket",
    "Vorlage aus der Vorlagenbibliothek",
  ],
  "Default master": ["Alapértelmezett mester", "Standardmaster", "Standardmaster"],
  "The result follows this sample's structure and wording and is saved in its format. The sample itself is never used as data.":
    [
      "Az eredmény e minta szerkezetét és szövegezését követi, és a minta formátumában mentődik. Magát a mintát soha nem használja adatként.",
      "Resultatet følger skabelonens struktur og ordlyd og gemmes i dens format. Selve skabelonen bruges aldrig som data.",
      "Das Ergebnis folgt Aufbau und Wortlaut dieser Vorlage und wird in ihrem Format gespeichert. Die Vorlage selbst wird nie als Daten verwendet.",
    ],
  "Also make the task's own report": [
    "A feladat saját riportja is",
    "Lav også opgavens egen rapport",
    "Auch den eigenen Bericht der Aufgabe erstellen",
  ],
  "The own report holds the computation trail and the controls. Off: only the filled sample is made.":
    [
      "A saját riport a számítás nyomvonalát és a kontrollokat tartalmazza. Kikapcsolva csak a kitöltött minta készül.",
      "Den egen rapport indeholder beregningssporet og kontrollerne. Slået fra: kun den udfyldte skabelon laves.",
      "Der eigene Bericht enthält den Rechenweg und die Kontrollen. Aus: Es wird nur die ausgefüllte Vorlage erstellt.",
    ],
  "Choose at least one data file besides the sample.": [
    "Válasszon legalább egy adatfájlt a mintán kívül.",
    "Vælg mindst én datafil ud over skabelonen.",
    "Wählen Sie neben der Vorlage mindestens eine Datendatei.",
  ],
  "A sample gives the result's structure and wording.": [
    "A minta adja az eredmény szerkezetét és szövegezését.",
    "En skabelon giver resultatets struktur og ordlyd.",
    "Eine Vorlage gibt dem Ergebnis Aufbau und Wortlaut.",
  ],
  "A sample gives the result's structure and wording. Mark one chosen file as the sample (the others stay data), or take a template from the library.":
    [
      "A minta adja az eredmény szerkezetét és szövegezését. Jelöljön meg egy kiválasztott fájlt mintának (a többi adat marad), vagy válasszon sablont a sablontárból.",
      "En skabelon giver resultatets struktur og ordlyd. Markér én valgt fil som skabelon (de andre forbliver data), eller tag en skabelon fra biblioteket.",
      "Eine Vorlage gibt dem Ergebnis Aufbau und Wortlaut. Markieren Sie eine gewählte Datei als Vorlage (die anderen bleiben Daten) oder nehmen Sie eine Vorlage aus der Bibliothek.",
    ],
  "A sample gives the result's structure and wording. Mark one chosen file as the sample; the others stay data.":
    [
      "A minta adja az eredmény szerkezetét és szövegezését. Jelöljön meg egy kiválasztott fájlt mintának; a többi adat marad.",
      "En skabelon giver resultatets struktur og ordlyd. Markér én valgt fil som skabelon; de andre forbliver data.",
      "Eine Vorlage gibt dem Ergebnis Aufbau und Wortlaut. Markieren Sie eine gewählte Datei als Vorlage; die anderen bleiben Daten.",
    ],
  "Sample: {name}": ["Minta: {name}", "Skabelon: {name}", "Vorlage: {name}"],
  "with the own report": ["a saját riporttal", "med den egen rapport", "mit dem eigenen Bericht"],
  "{filled} places filled, {unfilled} left open.": [
    "{filled} hely kitöltve, {unfilled} nyitva hagyva.",
    "{filled} steder udfyldt, {unfilled} efterladt åbne.",
    "{filled} Stellen ausgefüllt, {unfilled} offen gelassen.",
  ],
  "{ranges} data ranges and {cells} input cells filled; {formulas} formulas kept.": [
    "{ranges} adattartomány és {cells} bemenő cella kitöltve; {formulas} képlet megtartva.",
    "{ranges} dataområder og {cells} inputceller udfyldt; {formulas} formler bevaret.",
    "{ranges} Datenbereiche und {cells} Eingabezellen ausgefüllt; {formulas} Formeln beibehalten.",
  ],
  "{slides} slides on the layouts of the master.": [
    "{slides} dia a mester elrendezésein.",
    "{slides} slides på mesterens layouts.",
    "{slides} Folien auf den Layouts des Masters.",
  ],
  "Filled sample: {name}": [
    "Kitöltött minta: {name}",
    "Udfyldt skabelon: {name}",
    "Ausgefüllte Vorlage: {name}",
  ],
  "The sample {name} was not filled; the own report was made instead.": [
    "A(z) {name} minta nem lett kitöltve; helyette a saját riport készült el.",
    "Skabelonen {name} blev ikke udfyldt; i stedet blev den egen rapport lavet.",
    "Die Vorlage {name} wurde nicht ausgefüllt; stattdessen wurde der eigene Bericht erstellt.",
  ],
  "From the template library.": [
    "A sablontárból.",
    "Fra skabelonbiblioteket.",
    "Aus der Vorlagenbibliothek.",
  ],
  "From your files.": ["A saját fájlokból.", "Fra dine filer.", "Aus Ihren Dateien."],
  "Values of the earlier period": [
    "A korábbi időszak értékei",
    "Værdier fra den tidligere periode",
    "Werte des früheren Zeitraums",
  ],
  "Matches the task": [
    "Egyezik a feladattal",
    "Stemmer med opgaven",
    "Stimmt mit der Aufgabe überein",
  ],
  "Differs from the task": [
    "Eltér a feladattól",
    "Afviger fra opgaven",
    "Weicht von der Aufgabe ab",
  ],
  "Not computed here": ["Itt nem számolt", "Ikke beregnet her", "Hier nicht berechnet"],
  Corrected: ["Javítva", "Rettet", "Korrigiert"],
  "Filling a sample is switched off on this box, so the task made its own report.": [
    "A minta kitöltése ki van kapcsolva ezen a boxon, ezért a feladat a saját riportját készítette el.",
    "Udfyldning af skabeloner er slået fra på denne boks, så opgaven lavede sin egen rapport.",
    "Das Ausfüllen von Vorlagen ist auf dieser Box ausgeschaltet, daher hat die Aufgabe ihren eigenen Bericht erstellt.",
  ],
  "A sample of this type ({format}) cannot be filled (only Word, Excel and PowerPoint), so the task made its own report.":
    [
      "Az ilyen típusú ({format}) minta nem tölthető ki (csak Word, Excel és PowerPoint), ezért a feladat a saját riportját készítette el.",
      "En skabelon af denne type ({format}) kan ikke udfyldes (kun Word, Excel og PowerPoint), så opgaven lavede sin egen rapport.",
      "Eine Vorlage dieses Typs ({format}) kann nicht ausgefüllt werden (nur Word, Excel und PowerPoint), daher hat die Aufgabe ihren eigenen Bericht erstellt.",
    ],
  "The sample did not pass the box's safety check ({reason}), so it was not used and the task made its own report.":
    [
      "A minta nem ment át a box biztonsági ellenőrzésén ({reason}), ezért nem lett felhasználva, és a feladat a saját riportját készítette el.",
      "Skabelonen bestod ikke boksens sikkerhedskontrol ({reason}), så den blev ikke brugt, og opgaven lavede sin egen rapport.",
      "Die Vorlage hat die Sicherheitsprüfung der Box nicht bestanden ({reason}); sie wurde nicht verwendet, und die Aufgabe hat ihren eigenen Bericht erstellt.",
    ],
  "The sample could not be filled ({reason}), so the task made its own report.": [
    "A mintát nem sikerült kitölteni ({reason}), ezért a feladat a saját riportját készítette el.",
    "Skabelonen kunne ikke udfyldes ({reason}), så opgaven lavede sin egen rapport.",
    "Die Vorlage konnte nicht ausgefüllt werden ({reason}); daher hat die Aufgabe ihren eigenen Bericht erstellt.",
  ],
  "Filling the sample did not finish within its time limit, so the task made its own report.": [
    "A minta kitöltése nem készült el az időkorláton belül, ezért a feladat a saját riportját készítette el.",
    "Udfyldningen af skabelonen blev ikke færdig inden for tidsgrænsen, så opgaven lavede sin egen rapport.",
    "Das Ausfüllen der Vorlage wurde nicht innerhalb des Zeitlimits fertig; daher hat die Aufgabe ihren eigenen Bericht erstellt.",
  ],
  "The sample could not be filled, so the task made its own report.": [
    "A mintát nem sikerült kitölteni, ezért a feladat a saját riportját készítette el.",
    "Skabelonen kunne ikke udfyldes, så opgaven lavede sin egen rapport.",
    "Die Vorlage konnte nicht ausgefüllt werden; daher hat die Aufgabe ihren eigenen Bericht erstellt.",
  ],
  "Input cells left empty because the task has no value for them: {cells}.": [
    "Üresen hagyott bemenő cellák, mert a feladatnak nincs hozzájuk értéke: {cells}.",
    "Inputceller efterladt tomme, fordi opgaven ikke har nogen værdi til dem: {cells}.",
    "Leer gelassene Eingabezellen, weil die Aufgabe keinen Wert dafür hat: {cells}.",
  ],
  "Columns left empty because the task has no matching data: {columns}.": [
    "Üresen maradt oszlopok, mert a feladatnak nincs hozzájuk illő adata: {columns}.",
    "Kolonner efterladt tomme, fordi opgaven ikke har passende data: {columns}.",
    "Leer gelassene Spalten, weil die Aufgabe keine passenden Daten hat: {columns}.",
  ],
  "It was not clear which of the task's data belongs in these columns, so they were left empty. Name the data in a refinement to fill them: {columns}.":
    [
      "Nem volt egyértelmű, hogy a feladat melyik adata való ezekbe az oszlopokba, ezért üresen maradtak. Az eredmény finomításában nevezze meg az adatot, és kitöltöm őket: {columns}.",
      "Det var ikke klart, hvilke af opgavens data der hører til i disse kolonner, så de blev efterladt tomme. Angiv dataene i en finjustering for at udfylde dem: {columns}.",
      "Es war nicht klar, welche Daten der Aufgabe in diese Spalten gehören, daher blieben sie leer. Nennen Sie die Daten in einer Verfeinerung, damit sie ausgefüllt werden: {columns}.",
    ],
  "A data range of the sample stays empty: the task has no rows for it.": [
    "A minta egyik adattartománya üres marad: a feladatnak nincs hozzá sora.",
    "Et dataområde i skabelonen forbliver tomt: opgaven har ingen rækker til det.",
    "Ein Datenbereich der Vorlage bleibt leer: Die Aufgabe hat keine Zeilen dafür.",
  ],
  "The period named in the sample's texts was changed to the new one: {cells}.": [
    "A minta szövegeiben szereplő időszak az újra módosult: {cells}.",
    "Perioden i skabelonens tekster blev ændret til den nye: {cells}.",
    "Der in den Texten der Vorlage genannte Zeitraum wurde auf den neuen geändert: {cells}.",
  ],
  "Kept word for word from the sample, as it is your own organisation's data or its maker: {slots}. Check it if it changed.":
    [
      "A mintából szó szerint megmaradt, mert a saját szervezet adata vagy a készítője: {slots}. Ellenőrizze, ha változott.",
      "Bevaret ordret fra skabelonen, da det er jeres egen organisations data eller dens udarbejder: {slots}. Kontrollér det, hvis det er ændret.",
      "Wörtlich aus der Vorlage übernommen, da es Daten Ihrer eigenen Organisation oder deren Ersteller sind: {slots}. Prüfen Sie es, falls es sich geändert hat.",
    ],
  "The new period could not be told from the request or the data, so the earlier period's text was left open: {cells}.":
    [
      "Az új időszak sem a kérésből, sem az adatokból nem volt egyértelmű, ezért a korábbi időszak szövege kitöltendő maradt: {cells}.",
      "Den nye periode kunne ikke udledes af anmodningen eller dataene, så den tidligere periodes tekst blev efterladt åben: {cells}.",
      "Der neue Zeitraum ließ sich weder aus der Anfrage noch aus den Daten ermitteln, daher blieb der Text des früheren Zeitraums offen: {cells}.",
    ],
  "{count} formulas were not computed here; Excel calculates them when the file is opened.": [
    "{count} képletet itt nem számoltunk ki; az Excel a fájl megnyitásakor számolja ki őket.",
    "{count} formler blev ikke beregnet her; Excel beregner dem, når filen åbnes.",
    "{count} Formeln wurden hier nicht berechnet; Excel berechnet sie beim Öffnen der Datei.",
  ],
  "A formula of the sample gives another figure than the task's own at: {cells}. Check them before using the file.":
    [
      "A minta képlete más számot ad, mint a feladat saját számítása itt: {cells}. A fájl használata előtt ellenőrizze őket.",
      "En formel i skabelonen giver et andet tal end opgavens eget ved: {cells}. Kontrollér dem, før filen bruges.",
      "Eine Formel der Vorlage ergibt eine andere Zahl als die der Aufgabe bei: {cells}. Prüfen Sie diese, bevor Sie die Datei verwenden.",
    ],
  "A value of the earlier period may still be in the document. Check it before using the file.": [
    "A korábbi időszak egy értéke még a dokumentumban lehet. A fájl használata előtt ellenőrizze.",
    "En værdi fra den tidligere periode kan stadig stå i dokumentet. Kontrollér det, før filen bruges.",
    "Ein Wert des früheren Zeitraums könnte noch im Dokument stehen. Prüfen Sie das, bevor Sie die Datei verwenden.",
  ],
  "Left open for you to fill in, as no value was found: {slots}.": [
    "Önnek kell kitöltenie, mert nem találtunk értéket: {slots}.",
    "Efterladt åbne, så du kan udfylde dem, da der ikke blev fundet nogen værdi: {slots}.",
    "Zum Ausfüllen offen gelassen, da kein Wert gefunden wurde: {slots}.",
  ],
  "A value of the earlier period was replaced by a placeholder, as the sources do not support it: {slots}.":
    [
      "A korábbi időszak egy értékét helyőrző váltotta fel, mert a források nem támasztják alá: {slots}.",
      "En værdi fra den tidligere periode blev erstattet af en pladsholder, da kilderne ikke understøtter den: {slots}.",
      "Ein Wert des früheren Zeitraums wurde durch einen Platzhalter ersetzt, da die Quellen ihn nicht belegen: {slots}.",
    ],
  "A name not found word for word in the sources or the company profile was left open: {slots}.": [
    "Nyitva hagytam egy nevet, mert sem a forrásokban, sem a cégprofilban nem szerepel szó szerint: {slots}.",
    "Et navn, der ikke findes ordret i kilderne eller virksomhedsprofilen, blev efterladt åbent: {slots}.",
    "Ein Name, der weder in den Quellen noch im Firmenprofil wörtlich vorkommt, wurde offen gelassen: {slots}.",
  ],
  "No data was found in the files for these, so they were left open: {inputs}.": [
    "Ezekhez nem találtam adatot a fájlokban, nyitva hagytam: {inputs}.",
    "Der blev ikke fundet data om disse i filerne, så de blev efterladt åbne: {inputs}.",
    "Dafür wurden in den Dateien keine Daten gefunden, daher blieben sie offen: {inputs}.",
  ],
  "From the company profile: {fields}.": [
    "Cégprofilból: {fields}.",
    "Fra virksomhedsprofilen: {fields}.",
    "Aus dem Firmenprofil: {fields}.",
  ],
  "Not filled from the company profile, as it is not clear which party is yours: {fields}.": [
    "Nem töltöttük ki a cégprofilból, mert nem egyértelmű, melyik fél az Öné: {fields}.",
    "Ikke udfyldt fra virksomhedsprofilen, da det ikke er klart, hvilken part der er din: {fields}.",
    "Nicht aus dem Firmenprofil ausgefüllt, da unklar ist, welche Partei die Ihre ist: {fields}.",
  ],
  "No rows for the repeated part: {repeats}.": [
    "Nincs sor az ismétlődő részhez: {repeats}.",
    "Ingen rækker til den gentagne del: {repeats}.",
    "Keine Zeilen für den sich wiederholenden Teil: {repeats}.",
  ],
  "Slides cut to keep the deck within its limit: {count}.": [
    "A korlát betartásához elhagyott diák: {count}.",
    "Slides fjernet for at holde præsentationen inden for grænsen: {count}.",
    "Zur Einhaltung der Grenze weggelassene Folien: {count}.",
  ],
  "Table rows not shown because the deck reached its slide limit: {count}.": [
    "A diák számának korlátja miatt nem látható táblázatsorok: {count}.",
    "Tabelrækker, der ikke vises, fordi præsentationen nåede grænsen for antal slides: {count}.",
    "Wegen des Folienlimits nicht angezeigte Tabellenzeilen: {count}.",
  ],
  "The sample was linked to an external Word template. The box never follows such a link, so it was removed from the file.":
    [
      "A minta külső Word-sablonra hivatkozott. A box ilyen hivatkozást soha nem követ, ezért eltávolítottuk a fájlból.",
      "Skabelonen var knyttet til en ekstern Word-skabelon. Boksen følger aldrig sådanne links, så linket blev fjernet fra filen.",
      "Die Vorlage war mit einer externen Word-Vorlage verknüpft. Die Box folgt solchen Verknüpfungen nie, daher wurde sie aus der Datei entfernt.",
    ],
  "The sample is not valid: name one file or one library template.": [
    "A minta érvénytelen: egy fájlt vagy egy sablontár-sablont nevezzen meg.",
    "Skabelonen er ikke gyldig: angiv én fil eller én skabelon fra biblioteket.",
    "Die Vorlage ist ungültig: Nennen Sie eine Datei oder eine Bibliotheksvorlage.",
  ],
  "The sample must be a file, not a folder.": [
    "A minta fájl kell legyen, nem mappa.",
    "Skabelonen skal være en fil, ikke en mappe.",
    "Die Vorlage muss eine Datei sein, kein Ordner.",
  ],
  "This box has no template library.": [
    "Ezen a boxon nincs sablontár.",
    "Denne boks har intet skabelonbibliotek.",
    "Diese Box hat keine Vorlagenbibliothek.",
  ],
  "You may not use this template.": [
    "Ezt a sablont nem használhatja.",
    "Du må ikke bruge denne skabelon.",
    "Sie dürfen diese Vorlage nicht verwenden.",
  ],
  "The template was not found: it may have been removed from the library.": [
    "A sablon nem található: lehet, hogy eltávolították a sablontárból.",
    "Skabelonen blev ikke fundet: den kan være fjernet fra biblioteket.",
    "Die Vorlage wurde nicht gefunden: Sie wurde möglicherweise aus der Bibliothek entfernt.",
  ],
  "The template library cannot be read right now. Try again later.": [
    "A sablontár most nem olvasható. Próbálja újra később.",
    "Skabelonbiblioteket kan ikke læses lige nu. Prøv igen senere.",
    "Die Vorlagenbibliothek kann gerade nicht gelesen werden. Versuchen Sie es später erneut.",
  ],
  "This output was not made for the task: the filled sample or the own report.": [
    "Ez a kimenet nem készült el a feladathoz: a kitöltött minta vagy a saját riport.",
    "Dette output blev ikke lavet til opgaven: den udfyldte skabelon eller den egen rapport.",
    "Diese Ausgabe wurde für die Aufgabe nicht erstellt: die ausgefüllte Vorlage oder der eigene Bericht.",
  ],
  "The sample changed since the task ran. Run the task again.": [
    "A minta megváltozott a feladat futása óta. Futtassa újra a feladatot.",
    "Skabelonen er ændret, siden opgaven kørte. Kør opgaven igen.",
    "Die Vorlage hat sich seit dem Lauf der Aufgabe geändert. Führen Sie die Aufgabe erneut aus.",
  ],
  "The sample can no longer be filled: it changed or no longer passes the safety check. Run the task again.":
    [
      "A minta már nem tölthető ki: megváltozott, vagy már nem felel meg a biztonsági ellenőrzésnek. Futtassa újra a feladatot.",
      "Skabelonen kan ikke længere udfyldes: den er ændret eller består ikke længere sikkerhedskontrollen. Kør opgaven igen.",
      "Die Vorlage kann nicht mehr ausgefüllt werden: Sie wurde geändert oder besteht die Sicherheitsprüfung nicht mehr. Führen Sie die Aufgabe erneut aus.",
    ],
  "Check the result above. It can be saved only after you approved it.": [
    "Ellenőrizze a fenti eredményt. Csak jóváhagyás után menthető.",
    "Kontrollér resultatet ovenfor. Det kan kun gemmes, når du har godkendt det.",
    "Prüfen Sie das Ergebnis oben. Es kann erst nach Ihrer Freigabe gespeichert werden.",
  ],
  "Save the filled sample ({format})": [
    "Kitöltött minta mentése ({format})",
    "Gem den udfyldte skabelon ({format})",
    "Ausgefüllte Vorlage speichern ({format})",
  ],
  "The task's own report, with the computation trail and the controls:": [
    "A feladat saját riportja a számítás nyomvonalával és a kontrollokkal:",
    "Opgavens egen rapport med beregningssporet og kontrollerne:",
    "Der eigene Bericht der Aufgabe mit Rechenweg und Kontrollen:",
  ],
  "Save as PPTX": ["Mentés PPTX-ként", "Gem som PPTX", "Als PPTX speichern"],
  "Encrypted channel · Edge inference only": [
    "Titkosított csatorna · Csak helyi (edge) feldolgozás",
    "Krypteret kanal · Kun lokal (edge) inferens",
    "Verschlüsselter Kanal · Nur lokale (Edge-)Inferenz",
  ],
  "Preview the slides (PPTX)": [
    "Diák előnézete (PPTX)",
    "Vis diasene (PPTX)",
    "Folien ansehen (PPTX)",
  ],
  "Preview the slides of the filled sample": [
    "A kitöltött minta diáinak előnézete",
    "Vis diasene i den udfyldte skabelon",
    "Folien der ausgefüllten Vorlage ansehen",
  ],
  "Drawing the slides…": ["A diák rajzolása…", "Diasene tegnes…", "Die Folien werden gezeichnet…"],
  "The slide preview is not available now. The file can still be saved.": [
    "A diák előnézete most nem érhető el. A fájl ettől még menthető.",
    "Forhåndsvisningen af diasene er ikke tilgængelig lige nu. Filen kan stadig gemmes.",
    "Die Folienvorschau ist gerade nicht verfügbar. Die Datei kann trotzdem gespeichert werden.",
  ],
  "The deck has no slides to show.": [
    "A prezentációban nincs megjeleníthető dia.",
    "Præsentationen har ingen dias at vise.",
    "Die Präsentation hat keine Folien zum Anzeigen.",
  ],
  "Slide preview: this is how the saved file will look.": [
    "A diák előnézete: így fog kinézni a mentett fájl.",
    "Forhåndsvisning af diasene: sådan kommer den gemte fil til at se ud.",
    "Folienvorschau: So wird die gespeicherte Datei aussehen.",
  ],
  "Slide {n} of {total}": ["{n}. dia / {total}", "Dias {n} af {total}", "Folie {n} von {total}"],
  "Previous slide": ["Előző dia", "Forrige dias", "Vorherige Folie"],
  "Next slide": ["Következő dia", "Næste dias", "Nächste Folie"],
  "Close the preview": ["Előnézet bezárása", "Luk forhåndsvisningen", "Vorschau schließen"],
  "The result follows the sample {name}.": [
    "Az eredmény a(z) {name} mintát követi.",
    "Resultatet følger skabelonen {name}.",
    "Das Ergebnis folgt der Vorlage {name}.",
  ],
  "Based on the sample: {name}": [
    "A minta alapján: {name}",
    "Baseret på skabelonen: {name}",
    "Auf Grundlage der Vorlage: {name}",
  ],
  "Company profile – approved by an administrator": [
    "Cégprofil – adminisztrátor által jóváhagyva",
    "Virksomhedsprofil – godkendt af en administrator",
    "Firmenprofil – von einem Administrator freigegeben",
  ],
  "Own profile – provided by the user": [
    "Saját profil – a felhasználó adta meg",
    "Egen profil – angivet af brugeren",
    "Eigenes Profil – vom Benutzer angegeben",
  ],
  "it contains macros": ["makrókat tartalmaz", "den indeholder makroer", "sie enthält Makros"],
  "it contains embedded objects": [
    "beágyazott objektumokat tartalmaz",
    "den indeholder indlejrede objekter",
    "sie enthält eingebettete Objekte",
  ],
  "it links to content outside the file": [
    "a fájlon kívüli tartalomra hivatkozik",
    "den linker til indhold uden for filen",
    "sie verweist auf Inhalte außerhalb der Datei",
  ],
  "it refers to external data": [
    "külső adatokra hivatkozik",
    "den henviser til eksterne data",
    "sie verweist auf externe Daten",
  ],
  "it has a formula that fetches or runs something": [
    "olyan képlete van, amely valamit letölt vagy futtat",
    "den har en formel, der henter eller kører noget",
    "sie hat eine Formel, die etwas abruft oder ausführt",
  ],
  "it has a Word field that fetches or runs something": [
    "olyan Word-mezője van, amely valamit letölt vagy futtat",
    "den har et Word-felt, der henter eller kører noget",
    "sie hat ein Word-Feld, das etwas abruft oder ausführt",
  ],
  "it has a pivot table": [
    "kimutatást (pivot) tartalmaz",
    "den indeholder en pivottabel",
    "sie enthält eine Pivot-Tabelle",
  ],
  "it has tracked changes": [
    "követett módosításokat tartalmaz",
    "den indeholder sporede ændringer",
    "sie enthält nachverfolgte Änderungen",
  ],
  "it has comments": [
    "megjegyzéseket tartalmaz",
    "den indeholder kommentarer",
    "sie enthält Kommentare",
  ],
  "it has content the box does not read": [
    "olyan tartalma van, amelyet a box nem olvas",
    "den har indhold, som boksen ikke læser",
    "sie hat Inhalte, die die Box nicht liest",
  ],
  "it has a picture of an unsupported type": [
    "nem támogatott típusú képet tartalmaz",
    "den har et billede af en ikke understøttet type",
    "sie enthält ein Bild eines nicht unterstützten Typs",
  ],
  "its layout is not supported": [
    "az elrendezése nem támogatott",
    "dens layout understøttes ikke",
    "ihr Layout wird nicht unterstützt",
  ],
  "it is damaged, gone or changed since it was stored": [
    "sérült, eltűnt vagy megváltozott a tárolás óta",
    "den er beskadiget, væk eller ændret, siden den blev gemt",
    "sie ist beschädigt, verschwunden oder seit dem Speichern geändert",
  ],
  "it is too large": ["túl nagy", "den er for stor", "sie ist zu groß"],
  "it cannot be used": [
    "nem használható",
    "den kan ikke bruges",
    "sie kann nicht verwendet werden",
  ],
  "the sample has no variable place to fill (it needs a header row with blank formatted rows under it, or cells the formulas read)": [
    "a mintában nincs kitölthető változó hely (kell egy fejlécsor alatta üres, formázott sorokkal, vagy olyan cellák, amelyeket a képletek olvasnak)",
    "skabelonen har ingen variable steder at udfylde (den skal have en overskriftsrække med tomme, formaterede rækker under, eller celler som formlerne læser)",
    "die Vorlage hat keine variable Stelle zum Ausfüllen (sie braucht eine Kopfzeile mit leeren, formatierten Zeilen darunter oder Zellen, die die Formeln lesen)",
  ],
  "the box could not tell which places of the sample change": [
    "a box nem tudta megállapítani, a minta mely helyei változnak",
    "boksen kunne ikke afgøre, hvilke steder i skabelonen der ændres",
    "die Box konnte nicht bestimmen, welche Stellen der Vorlage sich ändern",
  ],
  "the box could not work out the values for the sample": [
    "a box nem tudta meghatározni a minta értékeit",
    "boksen kunne ikke finde værdierne til skabelonen",
    "die Box konnte die Werte für die Vorlage nicht ermitteln",
  ],
  "the sample's layout is not one the box can fill yet": [
    "a minta elrendezését a box még nem tudja kitölteni",
    "skabelonens layout kan boksen endnu ikke udfylde",
    "das Layout der Vorlage kann die Box noch nicht ausfüllen",
  ],
  "a data range of the sample cannot be resized safely": [
    "a minta egy adattartománya nem méretezhető át biztonságosan",
    "et dataområde i skabelonen kan ikke ændres sikkert i størrelse",
    "ein Datenbereich der Vorlage lässt sich nicht sicher in der Größe ändern",
  ],
  "a reference of the sample cannot be moved safely": [
    "a minta egy hivatkozása nem helyezhető át biztonságosan",
    "en reference i skabelonen kan ikke flyttes sikkert",
    "ein Verweis der Vorlage lässt sich nicht sicher verschieben",
  ],
  "the box could not match the task's tables to the sample": [
    "a box nem tudta a feladat tábláit a mintához rendelni",
    "boksen kunne ikke matche opgavens tabeller med skabelonen",
    "die Box konnte die Tabellen der Aufgabe nicht der Vorlage zuordnen",
  ],
  "the result has more rows than a sample may take": [
    "az eredménynek több sora van, mint amennyit egy minta felvehet",
    "resultatet har flere rækker, end en skabelon kan rumme",
    "das Ergebnis hat mehr Zeilen, als eine Vorlage aufnehmen darf",
  ],
  "the sample changed while the task ran": [
    "a minta megváltozott a feladat futása közben",
    "skabelonen blev ændret, mens opgaven kørte",
    "die Vorlage hat sich während des Laufs der Aufgabe geändert",
  ],
  "the presentation has no layout with a title and a body": [
    "a prezentációban nincs cím- és szövegmezős elrendezés",
    "præsentationen har intet layout med titel og brødtekst",
    "die Präsentation hat kein Layout mit Titel und Textteil",
  ],
  "the presentation's master cannot be used as it is": [
    "a prezentáció mestere nem használható ebben a formában",
    "præsentationens master kan ikke bruges, som den er",
    "der Master der Präsentation kann so nicht verwendet werden",
  ],
  "the presentation's master did not pass the safety check": [
    "a prezentáció mestere nem ment át a biztonsági ellenőrzésen",
    "præsentationens master bestod ikke sikkerhedskontrollen",
    "der Master der Präsentation hat die Sicherheitsprüfung nicht bestanden",
  ],
  "the box gave up on it": ["a box feladta", "boksen opgav det", "die Box hat es aufgegeben"],
  // ---- end of E32 S8b ----
  "Chat profile": ["Beszélgetési profil", "Chatprofil", "Chatprofil"],
  Grounded: ["Dokumentumalapú", "Dokumentbaseret", "Dokumentbasiert"],
  Hybrid: ["Hibrid", "Hybrid", "Hybrid"],
  // ---- Agent names ----
  "Operations Assistant": ["Műveleti asszisztens", "Driftsassistent", "Betriebsassistent"],
  "Legal Operations": ["Jogi műveletek", "Juridiske operationer", "Rechtsabteilung"],
  "Financial Desk": ["Pénzügyi részleg", "Finansafdeling", "Finanzabteilung"],
  "Talent & Workforce": ["Tehetség és munkaerő", "Talent & arbejdsstyrke", "Talent & Belegschaft"],
  "Grant Strategist": ["Pályázati stratéga", "Bevillingsstrateg", "Förderstratege"],
  "Sales Operations": ["Értékesítési műveletek", "Salgsoperationer", "Vertriebsoperationen"],
  "Compliance Officer": ["Megfelelőségi tiszt", "Compliance-ansvarlig", "Compliance-Beauftragter"],
  "Chief of Staff": ["Stábfőnök", "Stabschef", "Stabschef"],
  // ---- Agent descriptions ----
  "Day-to-day operations & playbooks": [
    "Napi műveletek és forgatókönyvek",
    "Daglig drift & drejebøger",
    "Tagesgeschäft & Playbooks",
  ],
  "Contracts, clauses & legal risk": [
    "Szerződések, záradékok és jogi kockázat",
    "Kontrakter, klausuler & juridisk risiko",
    "Verträge, Klauseln & Rechtsrisiko",
  ],
  "Budgets, forecasts & invoicing": [
    "Költségvetések, előrejelzések és számlázás",
    "Budgetter, prognoser & fakturering",
    "Budgets, Prognosen & Rechnungsstellung",
  ],
  "Hiring, policies & people ops": [
    "Toborzás, szabályzatok és HR",
    "Ansættelse, politikker & people ops",
    "Einstellung, Richtlinien & People Ops",
  ],
  "Grants, proposals & impact": [
    "Pályázatok, javaslatok és hatás",
    "Bevillinger, forslag & effekt",
    "Förderungen, Anträge & Wirkung",
  ],
  "Pipeline, accounts & outreach": [
    "Pipeline, ügyfelek és megkeresés",
    "Pipeline, kunder & outreach",
    "Pipeline, Kunden & Ansprache",
  ],
  "Controls, audits & regulation": [
    "Kontrollok, auditok és szabályozás",
    "Kontroller, revisioner & regulering",
    "Kontrollen, Audits & Regulierung",
  ],
  "Executive decisions & board briefs": [
    "Vezetői döntések és igazgatósági tájékoztatók",
    "Ledelsesbeslutninger & bestyrelsesoplæg",
    "Führungsentscheidungen & Vorstandsbriefings",
  ],

  // ---- Sub-action labels ----
  "Last board meeting": [
    "Legutóbbi igazgatósági ülés",
    "Seneste bestyrelsesmøde",
    "Letzte Vorstandssitzung",
  ],
  "Action items only": ["Csak teendők", "Kun handlingspunkter", "Nur Aufgaben"],
  "Follow-up email": ["Utánkövető e-mail", "Opfølgnings-e-mail", "Follow-up-E-Mail"],
  "Risk highlights": ["Kockázati kiemelések", "Risikohøjdepunkter", "Risiko-Highlights"],
  "Weekly status": ["Heti állapot", "Ugentlig status", "Wöchentlicher Status"],
  "Monthly KPI": ["Havi KPI", "Månedlig KPI", "Monatliche KPI"],
  "Incident report": ["Incidensjelentés", "Hændelsesrapport", "Vorfallsbericht"],
  "Compliance posture": ["Megfelelőségi helyzet", "Compliance-status", "Compliance-Lage"],
  "Decision memo": ["Döntési feljegyzés", "Beslutningsnotat", "Entscheidungsmemo"],
  "Policy update": ["Szabályzat frissítése", "Politikopdatering", "Richtlinien-Update"],
  "Investment rationale": [
    "Befektetési indoklás",
    "Investeringsbegrundelse",
    "Investitionsbegründung",
  ],
  "Executive brief": ["Vezetői összefoglaló", "Ledelsesoplæg", "Executive-Briefing"],
  "Across all PDFs": ["Az összes PDF-ben", "På tværs af alle PDF'er", "Über alle PDFs"],
  "Vendor contracts": ["Beszállítói szerződések", "Leverandørkontrakter", "Lieferantenverträge"],
  "ISO 27001 clauses": ["ISO 27001 záradékok", "ISO 27001-klausuler", "ISO 27001-Klauseln"],
  "Open security findings": [
    "Nyitott biztonsági megállapítások",
    "Åbne sikkerhedsfund",
    "Offene Sicherheitsbefunde",
  ],
  "Board update": ["Igazgatósági frissítés", "Bestyrelsesopdatering", "Vorstands-Update"],
  "Vendor pitch": ["Beszállítói prezentáció", "Leverandørpræsentation", "Lieferanten-Pitch"],
  "Quarterly review": ["Negyedéves áttekintés", "Kvartalsgennemgang", "Quartalsrückblick"],
  "Incident retrospective": [
    "Incidens retrospektív",
    "Hændelsesretrospektiv",
    "Vorfall-Retrospektive",
  ],
  "From latest SLA": ["A legújabb SLA-ból", "Fra seneste SLA", "Aus neuestem SLA"],
  "Renewal alerts only": [
    "Csak megújítási riasztások",
    "Kun fornyelsesalarmer",
    "Nur Verlängerungswarnungen",
  ],
  "Critical path": ["Kritikus út", "Kritisk vej", "Kritischer Pfad"],
  "Escalation playbook": [
    "Eszkalációs forgatókönyv",
    "Eskaleringsdrejebog",
    "Eskalations-Playbook",
  ],
  "Contract risk review": [
    "Szerződéses kockázat áttekintés",
    "Kontraktrisikogennemgang",
    "Vertragsrisikoprüfung",
  ],
  "NDA draft": ["NDA tervezet", "NDA-udkast", "NDA-Entwurf"],
  "GDPR clause check": ["GDPR záradék ellenőrzés", "GDPR-klausultjek", "DSGVO-Klauselprüfung"],
  "Litigation brief": ["Peres ügy összefoglaló", "Retssagsoplæg", "Prozess-Briefing"],
  "Cashflow forecast": ["Cashflow előrejelzés", "Pengestrømsprognose", "Cashflow-Prognose"],
  "Budget variance": ["Költségvetési eltérés", "Budgetafvigelse", "Budgetabweichung"],
  "Invoice reconciliation": ["Számla egyeztetés", "Fakturaafstemning", "Rechnungsabgleich"],
  "Capex justification": ["Beruházás indoklása", "Capex-begrundelse", "Capex-Begründung"],
  "Job description": ["Munkaköri leírás", "Jobbeskrivelse", "Stellenbeschreibung"],
  "Headcount plan": ["Létszámterv", "Bemandingsplan", "Personalplan"],
  "Performance cycle": ["Teljesítményciklus", "Præstationscyklus", "Leistungszyklus"],
  "Grant landscape scan": [
    "Pályázati környezet feltérképezése",
    "Bevillingslandskab-scanning",
    "Förderlandschaft-Scan",
  ],
  "Proposal outline": ["Javaslat vázlat", "Forslagsdisposition", "Antrags-Gliederung"],
  "Consortium plan": ["Konzorcium terv", "Konsortieplan", "Konsortialplan"],
  "Impact narrative": ["Hatás narratíva", "Effektfortælling", "Wirkungsnarrativ"],
  "Pipeline review": ["Pipeline áttekintés", "Pipeline-gennemgang", "Pipeline-Review"],
  "Account plan": ["Ügyfélterv", "Kundeplan", "Kundenplan"],
  "Outbound sequence": ["Outbound szekvencia", "Outbound-sekvens", "Outbound-Sequenz"],
  "Win/loss analysis": ["Nyertes/vesztes elemzés", "Win/loss-analyse", "Win/Loss-Analyse"],
  "Control gap analysis": ["Kontroll hiányelemzés", "Kontrolgap-analyse", "Kontrolllücken-Analyse"],
  "Audit readiness": ["Audit készültség", "Revisionsparathed", "Audit-Bereitschaft"],
  "Risk register update": [
    "Kockázati nyilvántartás frissítése",
    "Opdatering af risikoregister",
    "Risikoregister-Update",
  ],
  "DPIA draft": ["DPIA tervezet", "DPIA-udkast", "DSFA-Entwurf"],
  "Board brief": ["Igazgatósági összefoglaló", "Bestyrelsesoplæg", "Vorstands-Briefing"],
  "Decision framework": ["Döntési keretrendszer", "Beslutningsramme", "Entscheidungsrahmen"],
  "Strategic bet review": [
    "Stratégiai fogadás áttekintés",
    "Strategisk væddemålsgennemgang",
    "Strategische-Wette-Review",
  ],
  "Org operating rhythm": [
    "Szervezeti működési ritmus",
    "Organisatorisk driftsrytme",
    "Organisations-Betriebsrhythmus",
  ],
  "Full guided tour": [
    "Teljes vezetett bemutató",
    "Fuld guidet rundvisning",
    "Vollständige geführte Tour",
  ],
  "Just the basics": ["Csak az alapok", "Kun det grundlæggende", "Nur die Grundlagen"],

  // ---- Card chrome ----
  Summary: ["Összefoglaló", "Resumé", "Zusammenfassung"],
  "Action Items": ["Teendők", "Handlingspunkter", "Aufgaben"],
  "Follow-up Email": ["Utánkövető e-mail", "Opfølgnings-e-mail", "Follow-up-E-Mail"],
  "Copy to clipboard": [
    "Másolás vágólapra",
    "Kopiér til udklipsholder",
    "In Zwischenablage kopieren",
  ],
  "Copied!": ["Másolva!", "Kopieret!", "Kopiert!"],
  "Export to Drive": ["Exportálás a meghajtóra", "Eksportér til drev", "Auf Laufwerk exportieren"],
  "Save to Drive": ["Mentés a meghajtóra", "Gem på drev", "Auf Laufwerk speichern"],
  "Send for approval": ["Küldés jóváhagyásra", "Send til godkendelse", "Zur Genehmigung senden"],
  match: ["egyezés", "match", "Übereinstimmung"],
  "Show all retrieved passages": [
    "Összes találat mutatása",
    "Vis alle passager",
    "Alle Fundstellen anzeigen",
  ],
  "Show fewer passages": ["Kevesebb találat", "Vis færre passager", "Weniger anzeigen"],
  "Searched 100% locally on ViVeSecBox": [
    "100%-ban helyben keresve a ViVeSecBox-on",
    "Søgt 100% lokalt på ViVeSecBox",
    "100% lokal auf ViVeSecBox durchsucht",
  ],
  // ---- C7 Save-to-drive (ws-fs) ----
  "Save to drive": ["Mentés a meghajtóra", "Gem på drev", "Auf Laufwerk speichern"],
  "Saving…": ["Mentés…", "Gemmer…", "Speichern…"],
  "Saved to drive": ["Mentve a meghajtóra", "Gemt på drevet", "Auf Laufwerk gespeichert"],
  "Save failed": ["A mentés nem sikerült", "Gem mislykkedes", "Speichern fehlgeschlagen"],
  "File name to save to the drive:": [
    "Fájlnév a meghajtóra mentéshez:",
    "Filnavn til at gemme på drevet:",
    "Dateiname zum Speichern auf dem Laufwerk:",
  ],
  "File name": ["Fájlnév", "Filnavn", "Dateiname"],
  Format: ["Formátum", "Format", "Format"],
  Cancel: ["Mégse", "Annullér", "Abbrechen"],
  Close: ["Bezárás", "Luk", "Schließen"],
  "Downloaded from the AI Box": [
    "Letöltve az AI Boxról",
    "Hentet fra AI Box",
    "Von der AI Box heruntergeladen",
  ],
  "Generated, kept on the AI Box": [
    "Generált, az AI Boxon maradt",
    "Genereret, gemt på AI Box",
    "Erzeugt, auf der AI Box verblieben",
  ],
  "Download to this device": [
    "Letöltés erre az eszközre",
    "Hent til denne enhed",
    "Auf dieses Gerät herunterladen",
  ],
  "Save this answer to the ViVeSecBox drive": [
    "A válasz mentése a ViVeSecBox meghajtójára",
    "Gem dette svar på ViVeSecBox-drevet",
    "Diese Antwort auf dem ViVeSecBox-Laufwerk speichern",
  ],
  "No write permission on the drive — downloading the AIBox copy instead.": [
    "Nincs írási jog a meghajtón — helyette az AIBox-példány letöltése.",
    "Ingen skriverettigheder på drevet — henter AIBox-kopien i stedet.",
    "Keine Schreibrechte auf dem Laufwerk — stattdessen wird die AIBox-Kopie heruntergeladen.",
  ],
  "ViVeSecBox not connected — downloading the AIBox copy instead.": [
    "A ViVeSecBox nincs kapcsolódva — helyette az AIBox-példány letöltése.",
    "ViVeSecBox er ikke forbundet — henter AIBox-kopien i stedet.",
    "ViVeSecBox nicht verbunden — stattdessen wird die AIBox-Kopie heruntergeladen.",
  ],
  "The app was not opened from a ViVeSecBox room with a drive — downloading the AIBox copy instead.":
    [
      "Az alkalmazást nem meghajtós ViVeSecBox-szobából nyitották meg — helyette az AIBox-példány letöltése.",
      "Appen blev ikke åbnet fra et ViVeSecBox-rum med et drev — henter AIBox-kopien i stedet.",
      "Die App wurde nicht aus einem ViVeSecBox-Raum mit Laufwerk geöffnet — stattdessen wird die AIBox-Kopie heruntergeladen.",
    ],
  // ---- D1b: AI Box connection state (there is no offline answer mode) ----
  "AI Box connected": ["AI Box csatlakoztatva", "AI Box forbundet", "AI Box verbunden"],
  "AI Box shutting down": ["AI Box leáll", "AI Box lukker ned", "AI Box fährt herunter"],
  "AI Box restarting": ["AI Box újraindul", "AI Box genstarter", "AI Box startet neu"],
  "AI Box offline": ["AI Box offline", "AI Box offline", "AI Box offline"],
  "Connecting…": ["Kapcsolódás…", "Forbinder…", "Verbinden…"],
  "Connecting to the AI Box…": [
    "Kapcsolódás az AI Boxhoz…",
    "Forbinder til AI Box…",
    "Verbindung zur AI Box…",
  ],
  "Connected to the AI Box": [
    "Csatlakoztatva az AI Boxhoz",
    "Forbundet til AI Box",
    "Mit der AI Box verbunden",
  ],
  "AI Box unreachable — click to retry": [
    "Az AI Box nem érhető el — kattints az újrapróbáláshoz",
    "AI Box kan ikke nås — klik for at prøve igen",
    "AI Box nicht erreichbar — zum erneuten Versuch klicken",
  ],
  // ---- E01: release identity (footer version tooltip) ----
  "UI version": ["Felület verziója", "Brugerfladens version", "Version der Oberfläche"],
  "AI Box version": ["AI Box verziója", "AI Box-version", "AI-Box-Version"],
  "not reported": ["nem jelenti", "ikke oplyst", "nicht gemeldet"],
  "AI Box components run different builds": [
    "Az AI Box összetevői eltérő buildet futtatnak",
    "AI Box-komponenterne kører forskellige builds",
    "Die Komponenten der AI Box laufen mit unterschiedlichen Builds",
  ],
  "The UI and the AI Box run different versions": [
    "A felület és az AI Box eltérő verziót futtat",
    "Brugerfladen og AI Box kører forskellige versioner",
    "Oberfläche und AI Box laufen mit unterschiedlichen Versionen",
  ],
  "A new version of the interface is available.": [
    "Elérhető a felület új verziója.",
    "En ny version af brugerfladen er tilgængelig.",
    "Eine neue Version der Oberfläche ist verfügbar.",
  ],
  Reload: ["Újratöltés", "Genindlæs", "Neu laden"],
  "Unsent text is kept.": [
    "Az el nem küldött szöveg megmarad.",
    "Tekst, der ikke er sendt, bevares.",
    "Nicht gesendeter Text bleibt erhalten.",
  ],
  "AI Box unreachable — no answer can be produced.": [
    "Az AI Box nem érhető el — nem készíthető válasz.",
    "AI Box kan ikke nås — der kan ikke laves noget svar.",
    "AI Box nicht erreichbar — es kann keine Antwort erzeugt werden.",
  ],
  "The connection to the ViVeSec page was interrupted. Reload this window to continue.": [
    "Megszakadt a kapcsolat a ViVeSec oldallal. A folytatáshoz töltsd újra ezt az ablakot.",
    "Forbindelsen til ViVeSec-siden blev afbrudt. Genindlæs dette vindue for at fortsætte.",
    "Die Verbindung zur ViVeSec-Seite wurde unterbrochen. Laden Sie dieses Fenster neu, um fortzufahren.",
  ],
  "The connection to the ViVeSecBox was interrupted. Reload this tab to continue.": [
    "A kapcsolat a ViVeSecBoxszal megszakadt – töltse újra a fület.",
    "Forbindelsen til ViVeSecBox blev afbrudt – genindlæs fanen.",
    "Die Verbindung zur ViVeSecBox wurde unterbrochen – laden Sie den Tab neu.",
  ],
  "The AI Box did not answer this request through the ViVeSecBox; the connection itself works. Try again. If it happens again, the AI Box's log has the details.":
    [
      "Az AI Box erre a kérésre nem válaszolt a ViVeSecBoxon keresztül; maga a kapcsolat működik. Próbálja újra. Ha ismét előfordul, a részletek az AI Box naplójában vannak.",
      "AI Box svarede ikke på denne forespørgsel via ViVeSecBox; selve forbindelsen virker. Prøv igen. Sker det igen, står detaljerne i AI Box' log.",
      "Die AI Box hat diese Anfrage über die ViVeSecBox nicht beantwortet; die Verbindung selbst funktioniert. Versuchen Sie es erneut. Tritt es wieder auf, stehen die Details im Protokoll der AI Box.",
    ],
  "Connection lost": [
    "Megszakadt a kapcsolat",
    "Forbindelsen er afbrudt",
    "Verbindung unterbrochen",
  ],
  "Connection to the ViVeSec page lost — click to reload": [
    "Megszakadt a kapcsolat a ViVeSec oldallal — kattints az újratöltéshez",
    "Forbindelsen til ViVeSec-siden er afbrudt — klik for at genindlæse",
    "Verbindung zur ViVeSec-Seite unterbrochen — zum Neuladen klicken",
  ],
  "No drive is available to you. Open the AI Box from a ViVeSecBox room that has a drive, or ask the administrator to give you access to one.":
    [
      "Nincs elérhető meghajtód. Nyisd meg az AI Boxot a ViVeSecBox egy olyan szobájából, amelyhez meghajtó tartozik, vagy kérd a rendszergazdát, hogy adjon hozzáférést egyhez.",
      "Der er intet drev tilgængeligt for dig. Åbn AI Box fra et ViVeSecBox-rum, der har et drev, eller bed administratoren om at give dig adgang til et.",
      "Ihnen ist kein Laufwerk zugänglich. Öffnen Sie die AI Box aus einem ViVeSecBox-Raum mit Laufwerk, oder bitten Sie den Administrator, Ihnen Zugriff auf eines zu geben.",
    ],
  "The AI Box did not answer this question.": [
    "Az AI Box nem válaszolt erre a kérdésre.",
    "AI Box svarede ikke på dette spørgsmål.",
    "Die AI Box hat diese Frage nicht beantwortet.",
  ],
  Retry: ["Újra", "Prøv igen", "Erneut"],
  // ---- Results column (quick actions split out of the chat thread) ----
  "Quick actions": ["Gyors műveletek", "Hurtige handlinger", "Schnellaktionen"],
  Tasks: ["Feladatok", "Opgaver", "Aufgaben"],
  Results: ["Eredmények", "Resultater", "Ergebnisse"],
  Conversation: ["Beszélgetés", "Samtale", "Unterhaltung"],
  // ---- Conversation threads (F1) ----
  Conversations: ["Beszélgetések", "Samtaler", "Unterhaltungen"],
  "Current conversation": ["Aktuális beszélgetés", "Aktuel samtale", "Aktuelle Unterhaltung"],
  "Earlier ongoing conversation": [
    "Korábbi aktuális beszélgetés",
    "Tidligere igangværende samtale",
    "Frühere laufende Unterhaltung",
  ],
  "The selected drives changed, so a new conversation was started.": [
    "A kiválasztott meghajtók megváltoztak, ezért új beszélgetés indult.",
    "De valgte drev er ændret, så en ny samtale er startet.",
    "Die ausgewählten Laufwerke haben sich geändert, daher wurde eine neue Unterhaltung begonnen.",
  ],
  "New conversation": ["Új beszélgetés", "Ny samtale", "Neue Unterhaltung"],
  "Rename conversation": ["Beszélgetés átnevezése", "Omdøb samtale", "Unterhaltung umbenennen"],
  "Delete conversation": ["Beszélgetés törlése", "Slet samtale", "Unterhaltung löschen"],
  "Untitled conversation": [
    "Névtelen beszélgetés",
    "Samtale uden titel",
    "Unbenannte Unterhaltung",
  ],
  "Conversation name": ["A beszélgetés neve", "Samtalens navn", "Name der Unterhaltung"],
  Save: ["Mentés", "Gem", "Speichern"],
  "No saved conversations yet.": [
    "Még nincs mentett beszélgetés.",
    "Der er endnu ingen gemte samtaler.",
    "Noch keine gespeicherten Unterhaltungen.",
  ],
  // R-K10: conversations and tasks kept with other drives.
  "{n} earlier conversations used drives that are not available here, so they are not listed.": [
    "{n} korábbi beszélgetés olyan meghajtókat használt, amelyek itt nem érhetők el, ezért nem látszik.",
    "{n} tidligere samtaler brugte drev, der ikke er tilgængelige her, så de vises ikke.",
    "{n} frühere Unterhaltungen nutzten Laufwerke, die hier nicht verfügbar sind, und werden daher nicht angezeigt.",
  ],
  "{n} more tasks were started on another drive ({drives}). They are listed when that drive is the active one.":
    [
      "További {n} feladat másik meghajtón indult ({drives}). Akkor látszanak, amikor az az aktív meghajtó.",
      "{n} opgaver mere blev startet på et andet drev ({drives}). De vises, når det drev er det aktive.",
      "{n} weitere Aufgaben wurden auf einem anderen Laufwerk gestartet ({drives}). Sie werden angezeigt, wenn dieses Laufwerk das aktive ist.",
    ],
  turns: ["kör", "runder", "Runden"],
  "Delete this conversation? This cannot be undone.": [
    "Törlöd ezt a beszélgetést? A művelet nem vonható vissza.",
    "Vil du slette denne samtale? Handlingen kan ikke fortrydes.",
    "Diese Unterhaltung löschen? Das kann nicht rückgängig gemacht werden.",
  ],
  "This conversation is no longer available.": [
    "Ez a beszélgetés már nem érhető el.",
    "Denne samtale er ikke længere tilgængelig.",
    "Diese Unterhaltung ist nicht mehr verfügbar.",
  ],
  "The conversation could not be opened.": [
    "A beszélgetést nem sikerült megnyitni.",
    "Samtalen kunne ikke åbnes.",
    "Die Unterhaltung konnte nicht geöffnet werden.",
  ],
  "The conversation could not be started.": [
    "A beszélgetést nem sikerült elindítani.",
    "Samtalen kunne ikke startes.",
    "Die Unterhaltung konnte nicht gestartet werden.",
  ],
  "The conversation could not be renamed.": [
    "A beszélgetést nem sikerült átnevezni.",
    "Samtalen kunne ikke omdøbes.",
    "Die Unterhaltung konnte nicht umbenannt werden.",
  ],
  "The conversation could not be deleted.": [
    "A beszélgetést nem sikerült törölni.",
    "Samtalen kunne ikke slettes.",
    "Die Unterhaltung konnte nicht gelöscht werden.",
  ],
  "Open in results": [
    "Megnyitás az eredményeknél",
    "Åbn i resultater",
    "In den Ergebnissen öffnen",
  ],
  Run: ["Indítás", "Kør", "Starten"],
  "What are you looking for?": ["Mit keresel?", "Hvad leder du efter?", "Wonach suchen Sie?"],
  "What should it cover? (optional)": [
    "Miről szóljon? (nem kötelező)",
    "Hvad skal den dække? (valgfrit)",
    "Worum soll es gehen? (optional)",
  ],
  "Pick a quick action above — the generated documents, decks and search results appear here.": [
    "Válassz egy gyors műveletet fent — a generált dokumentumok, prezentációk és keresési találatok itt jelennek meg.",
    "Vælg en hurtig handling ovenfor — de genererede dokumenter, præsentationer og søgeresultater vises her.",
    "Wählen Sie oben eine Schnellaktion — die erzeugten Dokumente, Präsentationen und Suchergebnisse erscheinen hier.",
  ],
  "The tasks you start from the chat and their results appear here.": [
    "A csevegésből indított feladatok és eredményeik itt jelennek meg.",
    "De opgaver, du starter fra chatten, og deres resultater vises her.",
    "Die Aufgaben, die Sie im Chat starten, und ihre Ergebnisse erscheinen hier.",
  ],
  "Status report": ["Státuszjelentés", "Statusrapport", "Statusbericht"],
  "Search result": ["Keresési találat", "Søgeresultat", "Suchergebnis"],
  "Slide deck": ["Prezentáció", "Præsentation", "Foliensatz"],
  Document: ["Dokumentum", "Dokument", "Dokument"],
  "Platform status": ["Platform-állapot", "Platformstatus", "Plattformstatus"],
  // ---- Drive panel (real files from the box mirror) ----
  "Demo only: switch drive": [
    "Csak demóhoz: drive váltása",
    "Kun demo: skift drev",
    "Nur Demo: Laufwerk wechseln",
  ],
  "No drives found on the box.": [
    "Nem található drive a boxon.",
    "Ingen drev fundet på boksen.",
    "Keine Laufwerke auf der Box gefunden.",
  ],
  "Loading files from the box…": [
    "Fájlok betöltése a boxról…",
    "Henter filer fra boksen…",
    "Dateien werden von der Box geladen…",
  ],
  "Could not read the drive from the box.": [
    "A drive nem olvasható a boxról.",
    "Drevet kunne ikke læses fra boksen.",
    "Das Laufwerk konnte nicht von der Box gelesen werden.",
  ],
  "This drive has no indexed files.": [
    "Ezen a meghajtón nincs indexelt fájl.",
    "Dette drev har ingen indekserede filer.",
    "Auf diesem Laufwerk gibt es keine indizierten Dateien.",
  ],
  "Retrieved passages": ["Visszakeresett részletek", "Fundne passager", "Gefundene Passagen"],
  "The document stays on the ViVeSecBox — ask a question to see the passages the AI Box retrieved from it.":
    [
      "A dokumentum a ViVeSecBoxon marad — tegyél fel kérdést, hogy lásd az AI Box által visszakeresett részleteket.",
      "Dokumentet forbliver på ViVeSecBox — stil et spørgsmål for at se de passager, AI Box har fundet.",
      "Das Dokument bleibt auf der ViVeSecBox — stellen Sie eine Frage, um die von der AI Box gefundenen Passagen zu sehen.",
    ],
  "The local model is thinking…": [
    "A helyi modell gondolkodik…",
    "Den lokale model tænker…",
    "Das lokale Modell denkt nach…",
  ],
  "Waiting for the analysis slot…": [
    "Várakozás az elemzési sorra…",
    "Venter på en ledig analyseplads…",
    "Warte auf einen freien Analyseplatz…",
  ],
  "Collecting every matching passage…": [
    "Az összes érintett részlet összegyűjtése…",
    "Samler alle passager, der passer…",
    "Alle passenden Passagen werden gesammelt…",
  ],
  "Reading passages": ["Részletek átnézése", "Gennemgår passager", "Passagen werden gelesen"],
  "Condensing the findings": [
    "Megállapítások összesítése",
    "Sammenfatter fundene",
    "Befunde werden zusammengefasst",
  ],
  "Full analysis": ["Teljes elemzés", "Fuld analyse", "Vollständige Analyse"],
  "Full analysis of the file": [
    "A fájl teljes elemzése",
    "Fuld analyse af filen",
    "Vollständige Analyse der Datei",
  ],
  "Analyse file": ["Fájl elemzése", "Analysér filen", "Datei analysieren"],
  "Audit ID": ["Audit-azonosító", "Audit-id", "Audit-ID"],
  Sampling: ["Mintavételezés", "Sampling", "Sampling"],
  temperature: ["hőmérséklet", "temperatur", "Temperatur"],
  seed: ["véletlenmag", "seed", "Seed"],
  "model calls": ["modellhívások", "modelkald", "Modellaufrufe"],
  off: ["ki", "fra", "aus"],
  at: ["hívás itt:", "kald ved", "Aufrufe bei"],
  "Resume analysis": ["Elemzés folytatása", "Genoptag analysen", "Analyse fortsetzen"],
  "Continues the analysis; the parts already read are not read again": [
    "Folytatja az elemzést; a már elolvasott részeket nem olvassa újra",
    "Fortsætter analysen; de allerede læste dele læses ikke igen",
    "Setzt die Analyse fort; bereits gelesene Teile werden nicht erneut gelesen",
  ],
  "Secondary source": ["Másodlagos forrás", "Sekundær kilde", "Sekundärquelle"],
  "Secondary source: it describes or restates other documents; the documents themselves are authoritative":
    [
      "Másodlagos forrás: más dokumentumokat ír le vagy foglal össze; a döntő maguk a dokumentumok",
      "Sekundær kilde: den beskriver eller gengiver andre dokumenter; dokumenterne selv er afgørende",
      "Sekundärquelle: beschreibt oder fasst andere Dokumente zusammen; maßgeblich sind die Dokumente selbst",
    ],
  "Recognised text (OCR) — may contain recognition errors": [
    "Felismert szöveg (OCR) – felismerési hibákat tartalmazhat",
    "Genkendt tekst (OCR) – kan indeholde genkendelsesfejl",
    "Erkannter Text (OCR) – kann Erkennungsfehler enthalten",
  ],
  // ---- E10b: documents the search cannot read (Relationships › Processing) ----
  "Not readable for search": [
    "A keresés számára nem olvasható",
    "Kan ikke læses af søgningen",
    "Für die Suche nicht lesbar",
  ],
  "The list could not be loaded.": [
    "A listát nem sikerült betölteni.",
    "Listen kunne ikke indlæses.",
    "Die Liste konnte nicht geladen werden.",
  ],
  "Every document in this scope is readable.": [
    "Ebben a körben minden dokumentum olvasható.",
    "Alle dokumenter i dette omfang kan læses.",
    "Alle Dokumente in diesem Bereich sind lesbar.",
  ],
  "These documents are not in the search, or only in part. Each group says why and what to do.": [
    "Ezek a dokumentumok nincsenek a keresőben, vagy csak részben. Minden csoportnál látszik az ok és a teendő.",
    "Disse dokumenter er ikke i søgningen eller kun delvist. Hver gruppe siger hvorfor, og hvad der kan gøres.",
    "Diese Dokumente sind nicht oder nur teilweise in der Suche. Jede Gruppe nennt den Grund und was zu tun ist.",
  ],
  "These documents are not in the search, or only in part. Each group says why; a scan is read again after it is synced again from the ViVeSecBox.":
    [
      "Ezek a dokumentumok nincsenek a keresőben, vagy csak részben. Minden csoportnál látszik az ok; egy szkennelt fájl a ViVeSecBoxból történő újraszinkron után olvasódik be újra.",
      "Disse dokumenter er ikke i søgningen eller kun delvist. Hver gruppe siger hvorfor; en scanning læses igen, når den synkroniseres igen fra ViVeSecBox.",
      "Diese Dokumente sind nicht oder nur teilweise in der Suche. Jede Gruppe nennt den Grund; ein Scan wird nach erneuter Synchronisierung aus der ViVeSecBox neu gelesen.",
    ],
  "The file holds only images of text. Reading it again runs OCR on its pages.": [
    "A fájl csak a szöveg képét tartalmazza. Az újraolvasás OCR-rel olvassa be az oldalait.",
    "Filen indeholder kun billeder af tekst. Genlæsning kører OCR på siderne.",
    "Die Datei enthält nur Bilder von Text. Erneutes Lesen führt OCR auf den Seiten aus.",
  ],
  "OCR is reading it now or soon; nothing to do.": [
    "Az OCR most vagy hamarosan beolvassa; nincs teendő.",
    "OCR læser den nu eller snart; der er intet at gøre.",
    "OCR liest sie gerade oder bald; nichts zu tun.",
  ],
  "A restart stopped the OCR. Reading it again finishes it.": [
    "Egy újraindítás megszakította az OCR-t. Az újraolvasás befejezi.",
    "En genstart stoppede OCR. Genlæsning gør den færdig.",
    "Ein Neustart hat die OCR unterbrochen. Erneutes Lesen schließt sie ab.",
  ],
  "The OCR queue was full when it arrived. Reading it again queues it now.": [
    "Amikor megérkezett, az OCR-sor tele volt. Az újraolvasás most sorba állítja.",
    "OCR-køen var fuld, da den kom. Genlæsning sætter den i kø nu.",
    "Die OCR-Warteschlange war voll, als sie ankam. Erneutes Lesen reiht sie jetzt ein.",
  ],
  "The OCR stopped with an error. Read it again; if it fails again, replace the file.": [
    "Az OCR hibával leállt. Olvasd be újra; ha ismét hibázik, cseréld le a fájlt.",
    "OCR stoppede med en fejl. Læs den igen; fejler den igen, så erstat filen.",
    "Die OCR ist mit einem Fehler abgebrochen. Lies sie erneut; schlägt es wieder fehl, ersetze die Datei.",
  ],
  "OCR found no readable text (a blank or very poor scan). Replace it with a better scan.": [
    "Az OCR sem talált olvasható szöveget (üres vagy nagyon gyenge szkennelés). Cseréld le jobb minőségű szkennelésre.",
    "OCR fandt ingen læsbar tekst (en tom eller meget dårlig scanning). Erstat den med en bedre scanning.",
    "Die OCR hat keinen lesbaren Text gefunden (leerer oder sehr schlechter Scan). Ersetze ihn durch einen besseren Scan.",
  ],
  "Some pages were too poor to read; the rest is searchable. A better scan fixes it.": [
    "Néhány oldal túl gyenge minőségű volt; a többi kereshető. Egy jobb szkennelés megoldja.",
    "Nogle sider var for dårlige til at læse; resten er søgbar. En bedre scanning løser det.",
    "Einige Seiten waren zu schlecht lesbar; der Rest ist durchsuchbar. Ein besserer Scan behebt es.",
  ],
  "The search cannot read this file type. Save it as PDF, DOCX or text.": [
    "A kereső nem tudja olvasni ezt a fájltípust. Mentsd el PDF, DOCX vagy szöveges formában.",
    "Søgningen kan ikke læse denne filtype. Gem den som PDF, DOCX eller tekst.",
    "Die Suche kann diesen Dateityp nicht lesen. Speichere ihn als PDF, DOCX oder Text.",
  ],
  "The file is empty. Delete it or upload it again.": [
    "A fájl üres. Töröld, vagy töltsd fel újra.",
    "Filen er tom. Slet den, eller upload den igen.",
    "Die Datei ist leer. Lösche sie oder lade sie erneut hoch.",
  ],
  "The file is larger than the search reads. Split it into smaller files.": [
    "A fájl nagyobb annál, amit a kereső beolvas. Bontsd kisebb fájlokra.",
    "Filen er større, end søgningen læser. Del den op i mindre filer.",
    "Die Datei ist größer, als die Suche liest. Teile sie in kleinere Dateien auf.",
  ],
  "The content does not match the file type or is damaged. Upload a good copy.": [
    "A tartalom nem felel meg a fájltípusnak, vagy sérült. Tölts fel egy ép példányt.",
    "Indholdet passer ikke til filtypen eller er beskadiget. Upload en god kopi.",
    "Der Inhalt passt nicht zum Dateityp oder ist beschädigt. Lade eine intakte Kopie hoch.",
  ],
  "The AI Box has no reader for this format installed.": [
    "Az AI Boxon nincs telepítve olvasó ehhez a formátumhoz.",
    "AI Boxen har ingen læser til dette format installeret.",
    "Auf der AI Box ist kein Leser für dieses Format installiert.",
  ],
  "Read all again": ["Mind újraolvasása", "Læs alle igen", "Alle erneut lesen"],
  "Show the documents": ["Dokumentumok mutatása", "Vis dokumenterne", "Dokumente anzeigen"],
  "Hide the documents": ["Dokumentumok elrejtése", "Skjul dokumenterne", "Dokumente ausblenden"],
  "Read again": ["Újraolvasás", "Læs igen", "Erneut lesen"],
  "Delete the file?": ["Törlöd a fájlt?", "Slet filen?", "Datei löschen?"],
  "Show more": ["Továbbiak", "Vis flere", "Mehr anzeigen"],
  "Queued to be read again": [
    "Újraolvasásra sorba állítva",
    "Sat i kø til genlæsning",
    "Zum erneuten Lesen eingereiht",
  ],
  "The action failed.": [
    "A művelet nem sikerült.",
    "Handlingen mislykkedes.",
    "Die Aktion ist fehlgeschlagen.",
  ],
  "Waiting to be read again": [
    "Újraolvasásra vár",
    "Venter på genlæsning",
    "Wartet auf erneutes Lesen",
  ],
  "Being read again…": ["Újraolvasás folyamatban…", "Læses igen…", "Wird erneut gelesen…"],
  "Reading again failed": [
    "Az újraolvasás nem sikerült",
    "Genlæsning mislykkedes",
    "Erneutes Lesen fehlgeschlagen",
  ],
  "Reread finished": ["Újraolvasva", "Genlæst", "Erneut gelesen"],
  "Some of these files came from an earlier sync and are not held on the AI Box: upload them again to read them.":
    [
      "Néhány fájl egy korábbi szinkronból származik, és nincs az AI Boxon: töltsd fel újra, hogy beolvasható legyen.",
      "Nogle af filerne kom fra en tidligere synkronisering og ligger ikke på AI Boxen: upload dem igen for at læse dem.",
      "Einige dieser Dateien stammen aus einer früheren Synchronisierung und liegen nicht auf der AI Box: lade sie erneut hoch, um sie zu lesen.",
    ],
  "Pages not read": ["Nem olvasott oldalak", "Sider, der ikke er læst", "Nicht gelesene Seiten"],
  "Only the first documents are listed; the counts cover all.": [
    "Csak az első dokumentumok szerepelnek a listában; a darabszámok mindet lefedik.",
    "Kun de første dokumenter er vist; tallene dækker dem alle.",
    "Nur die ersten Dokumente sind aufgeführt; die Zahlen umfassen alle.",
  ],
  "No text layer (scanned image)": [
    "Nincs szövegréteg (szkennelt kép)",
    "Intet tekstlag (scannet billede)",
    "Keine Textebene (gescanntes Bild)",
  ],
  "Waiting for OCR": ["OCR-re vár", "Venter på OCR", "Wartet auf OCR"],
  "OCR interrupted": ["Az OCR megszakadt", "OCR blev afbrudt", "OCR unterbrochen"],
  "OCR deferred": ["Az OCR elhalasztva", "OCR udsat", "OCR zurückgestellt"],
  "OCR failed": ["Az OCR sikertelen", "OCR mislykkedes", "OCR fehlgeschlagen"],
  "No text recognised": ["Nem ismerhető fel szöveg", "Ingen tekst genkendt", "Kein Text erkannt"],
  "Some pages could not be read": [
    "Egyes oldalak nem olvashatók",
    "Nogle sider kunne ikke læses",
    "Einige Seiten konnten nicht gelesen werden",
  ],
  "Unsupported format": [
    "Nem támogatott formátum",
    "Formatet understøttes ikke",
    "Nicht unterstütztes Format",
  ],
  "Empty file": ["Üres fájl", "Tom fil", "Leere Datei"],
  "Too large": ["Túl nagy", "For stor", "Zu groß"],
  "Invalid content": ["Érvénytelen tartalom", "Ugyldigt indhold", "Ungültiger Inhalt"],
  "No reader for this format on the AI Box": [
    "Ehhez a formátumhoz nincs olvasó az AI Boxon",
    "Ingen læser til dette format på AI Box",
    "Kein Leser für dieses Format auf der AI Box",
  ],
  "low quality": ["gyenge minőség", "lav kvalitet", "geringe Qualität"],
  "no text": ["nincs szöveg", "ingen tekst", "kein Text"],
  failed: ["sikertelen", "mislykkedes", "fehlgeschlagen"],
  // ---- Reprocessing after a domain profile change (Relationships › Processing) ----
  Reprocessing: ["Újrafeldolgozás", "Genbehandling", "Erneute Verarbeitung"],
  "To reprocess": ["Újrafeldolgozandó", "Skal genbehandles", "Neu zu verarbeiten"],
  "Reprocessing reads them again with the current profile and the language model, one at a time, without holding up the questions.":
    [
      "Az újrafeldolgozás az aktuális profillal és a nyelvi modellel olvassa be őket újra, egyenként, a kérdések feltartása nélkül.",
      "Genbehandlingen læser dem igen med den aktuelle profil og sprogmodellen, én ad gangen, uden at forsinke spørgsmålene.",
      "Die erneute Verarbeitung liest sie mit dem aktuellen Profil und dem Sprachmodell neu ein, einzeln, ohne die Fragen aufzuhalten.",
    ],
  "Nothing to reprocess.": [
    "Nincs újrafeldolgozandó dokumentum.",
    "Der er intet at genbehandle.",
    "Nichts neu zu verarbeiten.",
  ],
  "Limit to": ["Szűkítés", "Begræns til", "Beschränken auf"],
  "Current profile": ["Jelenlegi profil", "Nuværende profil", "Aktuelles Profil"],
  "Extracted with an older or unknown profile": [
    "Régebbi vagy ismeretlen profillal feldolgozva",
    "Behandlet med en ældre eller ukendt profil",
    "Mit einem älteren oder unbekannten Profil verarbeitet",
  ],
  "Every document was extracted with the current profile.": [
    "Minden dokumentum a jelenlegi profillal készült.",
    "Alle dokumenter er behandlet med den nuværende profil.",
    "Alle Dokumente wurden mit dem aktuellen Profil verarbeitet.",
  ],
  "Synced files not yet in the graph": [
    "Szinkronizált, de a gráfba még be nem került fájlok",
    "Synkroniserede filer, der endnu ikke er i grafen",
    "Synchronisierte Dateien, die noch nicht im Graphen sind",
  ],
  "Waiting for the language model": [
    "A nyelvi modellre vár",
    "Venter på sprogmodellen",
    "Wartet auf das Sprachmodell",
  ],
  unknown: ["ismeretlen", "ukendt", "unbekannt"],
  "Reprocessing…": ["Újrafeldolgozás…", "Genbehandler…", "Wird neu verarbeitet…"],
  "Reprocessing finished": [
    "Az újrafeldolgozás befejeződött",
    "Genbehandlingen er færdig",
    "Neuverarbeitung abgeschlossen",
  ],
  "Reprocessing stopped": [
    "Az újrafeldolgozás leállt",
    "Genbehandlingen er stoppet",
    "Neuverarbeitung angehalten",
  ],
  "Reprocessing stopped with an error": [
    "Az újrafeldolgozás hibával leállt",
    "Genbehandlingen stoppede med en fejl",
    "Neuverarbeitung mit einem Fehler angehalten",
  ],
  Sent: ["Elküldve", "Sendt", "Gesendet"],
  Missing: ["Hiányzik", "Mangler", "Fehlt"],
  // ---- Folder picker ----
  "Every folder": ["Minden mappa", "Alle mapper", "Alle Ordner"],
  "Not chosen": ["Nincs kiválasztva", "Ikke valgt", "Nicht gewählt"],
  Change: ["Módosítás", "Skift", "Ändern"],
  "The folders could not be listed.": [
    "A mappákat nem sikerült listázni.",
    "Mapperne kunne ikke vises.",
    "Die Ordner konnten nicht aufgelistet werden.",
  ],
  "No subfolders.": ["Nincs almappa.", "Ingen undermapper.", "Keine Unterordner."],
  "Choose this folder": ["Ez a mappa", "Vælg denne mappe", "Diesen Ordner wählen"],
  Stop: ["Leállítás", "Stop", "Anhalten"],
  Reprocess: ["Újrafeldolgozás", "Genbehandl", "Neu verarbeiten"],
  "The ViVeSecBox is not connected: the files cannot be fetched again.": [
    "A ViVeSecBox nincs csatlakozva: a fájlok nem kérhetők le újra.",
    "ViVeSecBox er ikke forbundet: filerne kan ikke hentes igen.",
    "Die ViVeSecBox ist nicht verbunden: die Dateien können nicht erneut abgerufen werden.",
  ],
  // ---- E28: structured import (Relationships › Processing) ----
  "Structured import": ["Strukturált betöltés", "Struktureret import", "Strukturierter Import"],
  "Load a register export (for example a database dump or a spreadsheet). The box reads it by the domain profile's rules, without the language model.":
    [
      "Nyilvántartási export betöltése (például adatbázis-mentés vagy táblázat). A box a szakterületi profil szabályai szerint olvassa be, nyelvi modell nélkül.",
      "Indlæs en registereksport (f.eks. et databasedump eller et regneark). Boksen læser den efter domæneprofilens regler, uden sprogmodel.",
      "Einen Registerexport laden (z. B. einen Datenbank-Dump oder eine Tabelle). Die Box liest ihn nach den Regeln des Domänenprofils, ohne Sprachmodell.",
    ],
  // ---- E28b: learning structured sources from a sample file ----
  "No structured source in the profile yet. Choose a sample file to add one.": [
    "A profilban még nincs strukturált forrás. Válasszon mintafájlt, és vegyen fel egyet.",
    "Profilen har endnu ingen struktureret kilde. Vælg en eksempelfil for at tilføje en.",
    "Das Profil hat noch keine strukturierte Quelle. Wählen Sie eine Beispieldatei, um eine hinzuzufügen.",
  ],
  "Checking the file's columns…": [
    "A fájl oszlopainak ellenőrzése…",
    "Filens kolonner kontrolleres…",
    "Die Spalten der Datei werden geprüft…",
  ],
  "The file has every column of this source.": [
    "A fájlban megvan a forrás minden oszlopa.",
    "Filen har alle kildens kolonner.",
    "Die Datei hat alle Spalten dieser Quelle.",
  ],
  "The file lacks columns this source needs": [
    "A fájlból hiányoznak a forráshoz szükséges oszlopok",
    "Filen mangler kolonner, som kilden kræver",
    "Der Datei fehlen Spalten, die diese Quelle braucht",
  ],
  "Missing columns (the import goes on without them)": [
    "Hiányzó oszlopok (a betöltés nélkülük is lefut)",
    "Manglende kolonner (importen kører uden dem)",
    "Fehlende Spalten (der Import läuft ohne sie)",
  ],
  "Found by another name": [
    "Más néven megtalálva",
    "Fundet under et andet navn",
    "Unter anderem Namen gefunden",
  ],
  "Match the renamed columns": [
    "Átnevezett oszlopok összerendelése",
    "Tilknyt de omdøbte kolonner",
    "Umbenannte Spalten zuordnen",
  ],
  "This file fits no source of the profile. The box can learn a new source from it: you check what each column is.":
    [
      "Ez a fájl a profil egyik forrásához sem illik. A box új forrást tanulhat belőle: Ön ellenőrzi, melyik oszlop mi.",
      "Filen passer ikke til nogen kilde i profilen. Boksen kan lære en ny kilde af den: du kontrollerer, hvad hver kolonne er.",
      "Diese Datei passt zu keiner Quelle des Profils. Die Box kann daraus eine neue Quelle lernen: Sie prüfen, was jede Spalte ist.",
    ],
  "Add a new source from this file": [
    "Új forrás felvétele ebből a fájlból",
    "Tilføj en ny kilde fra denne fil",
    "Neue Quelle aus dieser Datei anlegen",
  ],
  "The column names were saved (profile version {v}).": [
    "Az oszlopnevek mentve (profilverzió: {v}).",
    "Kolonnenavnene er gemt (profilversion {v}).",
    "Die Spaltennamen wurden gespeichert (Profilversion {v}).",
  ],
  "Saved as a new source (profile version {v}). The file can be imported now.": [
    "Új forrásként mentve (profilverzió: {v}). A fájl most már betölthető.",
    "Gemt som en ny kilde (profilversion {v}). Filen kan importeres nu.",
    "Als neue Quelle gespeichert (Profilversion {v}). Die Datei kann jetzt importiert werden.",
  ],
  "Record id": ["Rekordazonosító", "Post-id", "Datensatz-ID"],
  "Person name": ["Személynév", "Personnavn", "Personenname"],
  "Birth date": ["Születési dátum", "Fødselsdato", "Geburtsdatum"],
  "Birth place": ["Születési hely", "Fødested", "Geburtsort"],
  "Mother's name": ["Anyja neve", "Moderens navn", "Name der Mutter"],
  "Personal ID number": ["Személyazonosító szám", "Personnummer", "Persönliche Kennnummer"],
  "Registry number": ["Nyilvántartási szám", "Registreringsnummer", "Registernummer"],
  "Phone number": ["Telefonszám", "Telefonnummer", "Telefonnummer"],
  "E-mail address": ["E-mail-cím", "E-mailadresse", "E-Mail-Adresse"],
  "Start date": ["Kezdő dátum", "Startdato", "Anfangsdatum"],
  "End date": ["Záró dátum", "Slutdato", "Enddatum"],
  "Nature of the relation": ["A kapcsolat jellege", "Relationens art", "Art der Beziehung"],
  "Deleted mark": ["Törlésjelölés", "Sletmarkering", "Löschmarkierung"],
  "Free text": ["Szabad szöveg", "Fritekst", "Freitext"],
  "Not used": ["Nem használt", "Bruges ikke", "Nicht verwendet"],
  "empty in the sample": ["a mintában üres", "tom i eksemplet", "im Beispiel leer"],
  dates: ["dátumok", "datoer", "Daten"],
  numbers: ["számok", "tal", "Zahlen"],
  "e-mail addresses": ["e-mail-címek", "e-mailadresser", "E-Mail-Adressen"],
  "phone numbers": ["telefonszámok", "telefonnumre", "Telefonnummern"],
  text: ["szöveg", "tekst", "Text"],
  "The file could not be read.": [
    "A fájl nem olvasható.",
    "Filen kunne ikke læses.",
    "Die Datei konnte nicht gelesen werden.",
  ],
  "Reading the columns. The local model may take a minute…": [
    "Az oszlopok beolvasása. A helyi modellnek ez egy percig is eltarthat…",
    "Kolonnerne læses. Den lokale model kan bruge et minut…",
    "Die Spalten werden gelesen. Das lokale Modell kann eine Minute brauchen…",
  ],
  "Give the source a name.": [
    "Adjon nevet a forrásnak.",
    "Giv kilden et navn.",
    "Geben Sie der Quelle einen Namen.",
  ],
  "Choose at least one record id column.": [
    "Válasszon legalább egy rekordazonosító oszlopot.",
    "Vælg mindst én post-id-kolonne.",
    "Wählen Sie mindestens eine Datensatz-ID-Spalte.",
  ],
  "No column identifies the rows on its own, so no record id was suggested. Choose the column (or up to 5 together) whose values are different in every row. A file without one cannot be saved: add an id column to the export. Row numbers are not used, they change when rows are reordered or removed.":
    [
      "Egyetlen oszlop sem azonosítja önmagában a sorokat, ezért nem javasoltunk rekordazonosítót. Válassza azt az oszlopot (vagy együtt legfeljebb 5-öt), amelynek értékei minden sorban különbözők. Ilyen nélküli fájl nem menthető: adjon azonosító oszlopot az exporthoz. Sorszámot nem használunk, mert sorok átrendezésekor vagy törlésekor megváltozik.",
      "Ingen kolonne identificerer rækkerne alene, så der er ikke foreslået noget post-id. Vælg den kolonne (eller op til 5 sammen), hvis værdier er forskellige i hver række. En fil uden en sådan kan ikke gemmes: tilføj en id-kolonne til eksporten. Rækkenumre bruges ikke, fordi de ændres, når rækker omordnes eller fjernes.",
      "Keine Spalte identifiziert die Zeilen allein, daher wurde keine Datensatz-ID vorgeschlagen. Wählen Sie die Spalte (oder bis zu 5 zusammen), deren Werte in jeder Zeile verschieden sind. Eine Datei ohne solche kann nicht gespeichert werden: Fügen Sie dem Export eine ID-Spalte hinzu. Zeilennummern werden nicht verwendet, da sie sich beim Umsortieren oder Entfernen von Zeilen ändern.",
    ],
  "The source was not saved.": [
    "A forrás nem lett mentve.",
    "Kilden blev ikke gemt.",
    "Die Quelle wurde nicht gespeichert.",
  ],
  "The local model suggested these roles. Check every column before saving.": [
    "Ezeket a szerepeket a helyi modell javasolta. Mentés előtt ellenőrizzen minden oszlopot.",
    "Den lokale model har foreslået disse roller. Kontrollér hver kolonne, før du gemmer.",
    "Das lokale Modell hat diese Rollen vorgeschlagen. Prüfen Sie vor dem Speichern jede Spalte.",
  ],
  "The local model was not available: the roles come from the column names. Check every column before saving.":
    [
      "A helyi modell nem volt elérhető: a szerepek az oszlopnevekből származnak. Mentés előtt ellenőrizzen minden oszlopot.",
      "Den lokale model var ikke tilgængelig: rollerne kommer fra kolonnenavnene. Kontrollér hver kolonne, før du gemmer.",
      "Das lokale Modell war nicht verfügbar: die Rollen stammen aus den Spaltennamen. Prüfen Sie vor dem Speichern jede Spalte.",
    ],
  "New source from this file": [
    "Új forrás ebből a fájlból",
    "Ny kilde fra denne fil",
    "Neue Quelle aus dieser Datei",
  ],
  "{rows} rows; the sample stays on the AI Box.": [
    "{rows} sor; a minta nem hagyja el az AI Boxot.",
    "{rows} rækker; eksemplet forlader ikke AI Boxen.",
    "{rows} Zeilen; das Beispiel verlässt die AI Box nicht.",
  ],
  Table: ["Táblázat", "Tabel", "Tabelle"],
  "Source name": ["A forrás neve", "Kildens navn", "Name der Quelle"],
  Columns: ["Oszlopok", "Kolonner", "Spalten"],
  "Person's role": ["A személy szerepe", "Personens rolle", "Rolle der Person"],
  "No particular role": ["Nincs külön szerep", "Ingen bestemt rolle", "Keine bestimmte Rolle"],
  "Belongs to": ["Kihez tartozik", "Tilhører", "Gehört zu"],
  "Choose a person": ["Válasszon személyt", "Vælg en person", "Person wählen"],
  "Every person of the row": [
    "A sor minden személye",
    "Alle personer i rækken",
    "Alle Personen der Zeile",
  ],
  "Vehicle (licence plate)": [
    "Jármű (rendszám)",
    "Køretøj (nummerplade)",
    "Fahrzeug (Kennzeichen)",
  ],
  "Bank account": ["Bankszámla", "Bankkonto", "Bankkonto"],
  "Other identifier": ["Egyéb azonosító", "Anden identifikator", "Sonstige Kennung"],
  "Choose the person “{column}” belongs to.": [
    "Válassza ki, melyik személyhez tartozik ez: „{column}”.",
    "Vælg den person, som “{column}” tilhører.",
    "Wählen Sie die Person, zu der „{column}“ gehört.",
  ],
  "“{column}”: the person already has a column in this role. A licence plate, a bank account or another number several people may share is an identifier of its own: choose Vehicle, Bank account or Other identifier.":
    [
      "„{column}”: a személynek már van ilyen szerepű oszlopa. A rendszám, a bankszámla vagy más, több személynél is előforduló szám önálló azonosító: válassza a Jármű, a Bankszámla vagy az Egyéb azonosító szerepet.",
      "“{column}”: personen har allerede en kolonne med denne rolle. En nummerplade, en bankkonto eller et andet nummer, som flere personer kan dele, er en selvstændig identifikator: vælg Køretøj, Bankkonto eller Anden identifikator.",
      "„{column}“: Die Person hat bereits eine Spalte mit dieser Rolle. Ein Kennzeichen, ein Bankkonto oder eine andere Nummer, die mehrere Personen teilen können, ist eine eigene Kennung: Wählen Sie Fahrzeug, Bankkonto oder Sonstige Kennung.",
    ],
  "“{column}” must belong to a person column.": [
    "„{column}”: egy személynév-oszlophoz kell tartoznia.",
    "“{column}” skal høre til en personkolonne.",
    "„{column}“ muss zu einer Personenspalte gehören.",
  ],
  "“{column}”: this relation cannot link a person to it.": [
    "„{column}”: ez a kapcsolat nem köthet hozzá személyt.",
    "“{column}”: denne relation kan ikke knytte en person til den.",
    "„{column}“: Diese Beziehung kann keine Person damit verknüpfen.",
  ],
  "A relation in every row does not fit its columns. Check its type and columns.": [
    "Az egyik, minden sorban szereplő kapcsolat nem illik az oszlopaihoz. Ellenőrizze a típusát és az oszlopait.",
    "En relation i hver række passer ikke til sine kolonner. Kontrollér dens type og kolonner.",
    "Eine Beziehung in jeder Zeile passt nicht zu ihren Spalten. Prüfen Sie ihren Typ und ihre Spalten.",
  ],
  "Choose 1 to 5 record id columns.": [
    "Válasszon 1–5 rekordazonosító oszlopot.",
    "Vælg 1 til 5 post-id-kolonner.",
    "Wählen Sie 1 bis 5 Datensatz-ID-Spalten.",
  ],
  "Choose at least one person, phone, e-mail, address or identifier column.": [
    "Válasszon legalább egy személy-, telefon-, e-mail-, cím- vagy azonosítóoszlopot.",
    "Vælg mindst én person-, telefon-, e-mail-, adresse- eller identifikatorkolonne.",
    "Wählen Sie mindestens eine Personen-, Telefon-, E-Mail-, Adress- oder Kennungsspalte.",
  ],
  "Choose at most one deleted mark column.": [
    "Legfeljebb egy törlésjelölő oszlopot válasszon.",
    "Vælg højst én sletmarkeringskolonne.",
    "Wählen Sie höchstens eine Löschmarkierungsspalte.",
  ],
  "Confirm that the rows marked deleted are left out, or choose another role.": [
    "Erősítse meg, hogy a törlésre jelölt sorok kimaradnak, vagy válasszon másik szerepet.",
    "Bekræft, at rækkerne markeret som slettet udelades, eller vælg en anden rolle.",
    "Bestätigen Sie, dass die als gelöscht markierten Zeilen ausgelassen werden, oder wählen Sie eine andere Rolle.",
  ],
  "Warning: a large part of the file would be left out. Is this really a delete mark, not a yes/no column such as “closed”?":
    [
      "Figyelem: a fájl nagy része kimaradna. Biztosan törlésjelölés ez, nem egy igen/nem oszlop, például a „Lezárva”?",
      "Advarsel: en stor del af filen ville blive udeladt. Er det virkelig en sletmarkering og ikke en ja/nej-kolonne som „Lukket“?",
      "Warnung: ein großer Teil der Datei würde ausgelassen. Ist das wirklich eine Löschmarkierung und keine Ja/Nein-Spalte wie „Abgeschlossen“?",
    ],
  "{percent}% of the rows ({n} rows) are marked deleted in “{column}” and will not be imported.":
    [
      "A sorok {percent}%-a ({n} sor) törlésre jelölt a(z) „{column}” oszlopban, nem kerül be.",
      "{percent}% af rækkerne ({n} rækker) er markeret som slettet i „{column}“ og importeres ikke.",
      "{percent}% der Zeilen ({n} Zeilen) sind in „{column}“ als gelöscht markiert und werden nicht importiert.",
    ],
  "Yes, leave these rows out.": [
    "Igen, ezek a sorok maradjanak ki.",
    "Ja, udelad disse rækker.",
    "Ja, diese Zeilen auslassen.",
  ],
  "{n} of {rows} rows were left out because they are marked deleted.": [
    "{rows} sorból {n} kimaradt, mert törlésre jelölt.",
    "{n} af {rows} rækker blev udeladt, fordi de er markeret som slettet.",
    "{n} von {rows} Zeilen wurden ausgelassen, weil sie als gelöscht markiert sind.",
  ],
  "Give the source a name of at most 60 characters.": [
    "Adjon a forrásnak legfeljebb 60 karakteres nevet.",
    "Giv kilden et navn på højst 60 tegn.",
    "Geben Sie der Quelle einen Namen mit höchstens 60 Zeichen.",
  ],
  "The AI Box refused the request, but the ViVeSecBox did not pass on the reason.": [
    "Az AI Box elutasította a kérést, de a ViVeSecBox nem adta át az okát.",
    "AI Boxen afviste anmodningen, men ViVeSecBoxen videregav ikke årsagen.",
    "Die AI Box hat die Anfrage abgelehnt, aber die ViVeSecBox hat den Grund nicht weitergegeben.",
  ],
  "The answer stopped on an internal error of the AI Box; the details are in its log.": [
    "A válasz az AI Box belső hibáján megállt; a részletek a naplójában vannak.",
    "Svaret stoppede på en intern fejl i AI Boxen; detaljerne står i dens log.",
    "Die Antwort ist an einem internen Fehler der AI Box abgebrochen; die Details stehen in ihrem Protokoll.",
  ],
  "The AI Box service did not answer; it may be restarting. Try again in a minute.": [
    "Az AI Box szolgáltatása nem válaszolt, lehet, hogy újraindul. Próbálja újra egy perc múlva.",
    "AI Box-tjenesten svarede ikke; den genstarter måske. Prøv igen om et minut.",
    "Der Dienst der AI Box hat nicht geantwortet; er startet vielleicht neu. Versuchen Sie es in einer Minute erneut.",
  ],
  "Linked to the person as": [
    "Kapcsolat a személlyel",
    "Knyttet til personen som",
    "Mit der Person verknüpft als",
  ],
  "Not linked to the person": [
    "Nincs a személyhez kötve",
    "Ikke knyttet til personen",
    "Nicht mit der Person verknüpft",
  ],
  "Relations in every row": [
    "Minden sorban szereplő kapcsolatok",
    "Relationer i hver række",
    "Beziehungen in jeder Zeile",
  ],
  "None. Dates and relation texts no relation reads stay in the record's text.": [
    "Nincs. Azok a dátumok és kapcsolatjelleg-szövegek, amelyeket egyik kapcsolat sem használ, a rekord szövegében maradnak.",
    "Ingen. Datoer og relationstekster, som ingen relation bruger, bliver i postens tekst.",
    "Keine. Daten und Beziehungstexte, die keine Beziehung verwendet, bleiben im Text des Datensatzes.",
  ],
  Relation: ["Kapcsolat", "Relation", "Beziehung"],
  "Add relation": ["Kapcsolat hozzáadása", "Tilføj relation", "Beziehung hinzufügen"],
  "Also put the free text into the search": [
    "A szabad szöveg a keresőbe is kerüljön be",
    "Læg også fritekst i søgningen",
    "Den Freitext auch in die Suche aufnehmen",
  ],
  "Save as a new source": ["Mentés új forrásként", "Gem som ny kilde", "Als neue Quelle speichern"],
  "The box checks the new profile version before saving it. Documents need not be processed again.":
    [
      "A box mentés előtt ellenőrzi az új profilverziót. A dokumentumokat nem kell újra feldolgozni.",
      "Boksen kontrollerer den nye profilversion, før den gemmes. Dokumenterne skal ikke behandles igen.",
      "Die Box prüft die neue Profilversion vor dem Speichern. Die Dokumente müssen nicht neu verarbeitet werden.",
    ],
  "Choose the file's column for at least one missing column.": [
    "Legalább egy hiányzó oszlophoz válassza ki a fájl oszlopát.",
    "Vælg filens kolonne for mindst én manglende kolonne.",
    "Wählen Sie für mindestens eine fehlende Spalte die Spalte der Datei.",
  ],
  "The column names were not saved.": [
    "Az oszlopnevek nem lettek mentve.",
    "Kolonnenavnene blev ikke gemt.",
    "Die Spaltennamen wurden nicht gespeichert.",
  ],
  "Match the columns of {source}": [
    "{source} oszlopainak összerendelése",
    "Tilknyt kolonnerne i {source}",
    "Spalten von {source} zuordnen",
  ],
  "Pick the file's column for each missing one. The box remembers the new name and matches it by itself from then on.":
    [
      "Minden hiányzó oszlophoz válassza ki a fájl megfelelő oszlopát. A box megjegyzi az új nevet, és ettől kezdve magától illeszti.",
      "Vælg filens kolonne for hver manglende. Boksen husker det nye navn og matcher det selv fremover.",
      "Wählen Sie für jede fehlende Spalte die Spalte der Datei. Die Box merkt sich den neuen Namen und ordnet ihn künftig selbst zu.",
    ],
  "Not in this file": ["Nincs ebben a fájlban", "Ikke i denne fil", "Nicht in dieser Datei"],
  "The import needs this column.": [
    "A betöltéshez szükséges ez az oszlop.",
    "Importen kræver denne kolonne.",
    "Der Import braucht diese Spalte.",
  ],
  "Save the column names": ["Oszlopnevek mentése", "Gem kolonnenavnene", "Spaltennamen speichern"],
  "Expected columns": ["Várt oszlopok", "Forventede kolonner", "Erwartete Spalten"],
  "Its free text also goes into the search.": [
    "A szabad szövege a keresőbe is bekerül.",
    "Den frie tekst kommer også med i søgningen.",
    "Der Freitext gelangt auch in die Suche.",
  ],
  "Target folder": ["Célmappa", "Målmappe", "Zielordner"],
  "The target folder was not found. Choose another folder.": [
    "A célmappa nem található. Válasszon másik mappát.",
    "Målmappen blev ikke fundet. Vælg en anden mappe.",
    "Der Zielordner wurde nicht gefunden. Wählen Sie einen anderen Ordner.",
  ],
  "You may not import into this folder. Choose another folder.": [
    "Ebbe a mappába nem tölthet be. Válasszon másik mappát.",
    "Du må ikke indlæse i denne mappe. Vælg en anden mappe.",
    "In diesen Ordner dürfen Sie nicht importieren. Wählen Sie einen anderen Ordner.",
  ],
  // Test 7, B4: a user in no group the record rules name.
  "You are in no group the protected records are shared with, so answers and searches leave them out. Ask an administrator to add you to a group.":
    [
      "Nem tagja egyetlen olyan csoportnak sem, amellyel a védett rekordok meg vannak osztva, ezért a válaszok és a keresések nem tartalmazzák őket. Kérje meg az adminisztrátort, hogy vegye fel egy csoportba.",
      "Du er ikke med i nogen gruppe, som de beskyttede poster deles med, så svar og søgninger udelader dem. Bed en administrator om at føje dig til en gruppe.",
      "Sie gehören keiner Gruppe an, für die die geschützten Datensätze freigegeben sind; Antworten und Suchen lassen sie daher aus. Bitten Sie einen Administrator, Sie einer Gruppe hinzuzufügen.",
    ],
  "No group": ["Nincs csoport", "Ingen gruppe", "Keine Gruppe"],
  "Without a group this user does not see the protected records of the relationship analysis: they are shared by group (domain profile).":
    [
      "Csoport nélkül ez a felhasználó nem látja a kapcsolatelemzés védett rekordjait: ezeket a szakterületi profil csoportonként osztja meg.",
      "Uden en gruppe ser denne bruger ikke relationsanalysens beskyttede poster: de deles pr. gruppe (domæneprofil).",
      "Ohne Gruppe sieht dieser Benutzer die geschützten Datensätze der Beziehungsanalyse nicht: Sie werden gruppenweise freigegeben (Fachprofil).",
    ],
  "This account also belongs to another app of this AI Box. Its name, groups, status, password and two-factor authentication can be changed only by an administrator of each of its apps.":
    [
      "Ez a fiók az AI Box egy másik alkalmazásához is tartozik. A nevét, csoportjait, állapotát, jelszavát és kétlépcsős azonosítását csak az az adminisztrátor módosíthatja, aki minden alkalmazásában adminisztrátor.",
      "Denne konto hører også til en anden app på denne AI Box. Dens navn, grupper, status, adgangskode og totrinsgodkendelse kan kun ændres af en administrator i alle dens apps.",
      "Dieses Konto gehört auch zu einer anderen App dieser AI Box. Name, Gruppen, Status, Passwort und Zwei-Faktor-Authentifizierung kann nur ein Administrator aller seiner Apps ändern.",
    ],
  "Apps where you are not an administrator: {apps}": [
    "Alkalmazások, ahol Ön nem adminisztrátor: {apps}",
    "Apps, hvor du ikke er administrator: {apps}",
    "Apps, in denen Sie kein Administrator sind: {apps}",
  ],
  "Whoever may see this folder sees its records too.": [
    "Aki ezt a mappát láthatja, a rekordjait is látja.",
    "Den, der må se denne mappe, ser også dens poster.",
    "Wer diesen Ordner sehen darf, sieht auch seine Datensätze.",
  ],
  "Export date": ["Az export dátuma", "Eksportdato", "Exportdatum"],
  "An older export never overwrites a newer one.": [
    "Régebbi export soha nem írja felül az újabbat.",
    "En ældre eksport overskriver aldrig en nyere.",
    "Ein älterer Export überschreibt nie einen neueren.",
  ],
  Mode: ["Mód", "Tilstand", "Modus"],
  "The file holds": ["A fájl tartalma", "Filen indeholder", "Die Datei enthält"],
  "Only the changes": ["Csak a változások", "Kun ændringerne", "Nur die Änderungen"],
  "New and changed records, and those marked deleted. Records the file does not list stay.": [
    "Az új és módosult rekordok, valamint a törlésre jelöltek. A fájlban nem szereplő rekordok megmaradnak.",
    "Nye og ændrede poster samt dem, der er markeret som slettet. Poster, som filen ikke indeholder, bliver.",
    "Neue und geänderte Datensätze sowie die als gelöscht markierten. Datensätze, die die Datei nicht enthält, bleiben.",
  ],
  "The whole register": ["A teljes nyilvántartás", "Hele registret", "Das gesamte Register"],
  "Every record of the source for this folder. Records the file no longer lists are removed.": [
    "A forrás összes rekordja ehhez a mappához. Ami már nincs a fájlban, törlődik.",
    "Alle kildens poster for denne mappe. Poster, som filen ikke længere indeholder, fjernes.",
    "Alle Datensätze der Quelle für diesen Ordner. Was die Datei nicht mehr enthält, wird entfernt.",
  ],
  "as in the profile": ["a profil szerint", "som i profilen", "wie im Profil"],
  Accepted: ["Elfogadott formátumok", "Accepterede formater", "Akzeptierte Formate"],
  "Export file": ["Exportfájl", "Eksportfil", "Exportdatei"],
  "Source and file": ["Forrás és fájl", "Kilde og fil", "Quelle und Datei"],
  "Where and when": ["Hová és mikor", "Hvor og hvornår", "Wohin und wann"],
  "Choose an export file": [
    "Exportfájl kiválasztása",
    "Vælg en eksportfil",
    "Exportdatei auswählen",
  ],
  "Choose another file": ["Másik fájl választása", "Vælg en anden fil", "Andere Datei wählen"],
  "At most 50 MB": ["legfeljebb 50 MB", "højst 50 MB", "höchstens 50 MB"],
  "Choose an export file first.": [
    "Először válasszon exportfájlt.",
    "Vælg først en eksportfil.",
    "Wählen Sie zuerst eine Exportdatei.",
  ],
  Import: ["Betöltés", "Importér", "Importieren"],
  "Importing…": ["Betöltés…", "Importerer…", "Wird importiert…"],
  "Importing part {n} of {total}…": [
    "Betöltés: {n}. rész / {total}…",
    "Importerer del {n} af {total}…",
    "Teil {n} von {total} wird importiert…",
  ],
  "Parts imported before the error stay imported.": [
    "A hiba előtt betöltött részek betöltve maradnak.",
    "Dele, der blev importeret før fejlen, forbliver importeret.",
    "Vor dem Fehler importierte Teile bleiben importiert.",
  ],
  "This file is too large to send as one whole register. Import it as “Only the changes”, or send a smaller export.":
    [
      "Ez a fájl túl nagy ahhoz, hogy egyben, teljes nyilvántartásként menjen át. Töltsd be „Csak a változások” módban, vagy küldj kisebb exportot.",
      "Denne fil er for stor til at blive sendt som ét samlet register. Importér den som “Kun ændringerne”, eller send et mindre udtræk.",
      "Diese Datei ist zu groß, um als ein ganzes Register gesendet zu werden. Importieren Sie sie als „Nur die Änderungen“ oder senden Sie einen kleineren Export.",
    ],
  "This file is large, so it is sent in parts and can only be imported as “Only the changes”. Records the file does not list stay.":
    [
      "Ez a fájl nagy, ezért részletekben megy át, és csak „Csak a változások” módban tölthető be. A fájlban nem szereplő rekordok megmaradnak.",
      "Denne fil er stor, så den sendes i dele og kan kun importeres som “Kun ændringerne”. Poster, som filen ikke indeholder, bliver bevaret.",
      "Diese Datei ist groß, daher wird sie in Teilen gesendet und kann nur als „Nur die Änderungen“ importiert werden. Datensätze, die die Datei nicht enthält, bleiben erhalten.",
    ],
  "Import anyway": ["Betöltés mégis", "Importér alligevel", "Trotzdem importieren"],
  "This full export would remove many records of this folder. Import it anyway only if that is right.":
    [
      "Ez a teljes export a mappa sok rekordját törölné. Csak akkor töltse be mégis, ha ez így helyes.",
      "Denne fulde eksport ville fjerne mange poster i mappen. Importér den kun alligevel, hvis det er korrekt.",
      "Dieser vollständige Export würde viele Datensätze dieses Ordners entfernen. Importieren Sie ihn nur dann trotzdem, wenn das richtig ist.",
    ],
  "Choose a source, a target folder and a file.": [
    "Válasszon forrást, célmappát és fájlt.",
    "Vælg en kilde, en målmappe og en fil.",
    "Wählen Sie eine Quelle, einen Zielordner und eine Datei.",
  ],
  "The file is larger than 50 MB.": [
    "A fájl nagyobb 50 MB-nál.",
    "Filen er større end 50 MB.",
    "Die Datei ist größer als 50 MB.",
  ],
  "The import failed.": [
    "A betöltés sikertelen.",
    "Importen mislykkedes.",
    "Der Import ist fehlgeschlagen.",
  ],
  Records: ["Rekordok", "Poster", "Datensätze"],
  Updated: ["Frissült", "Opdateret", "Aktualisiert"],
  Unchanged: ["Változatlan", "Uændret", "Unverändert"],
  Removed: ["Törölve", "Fjernet", "Entfernt"],
  "Older export, skipped": [
    "Régebbi export, kihagyva",
    "Ældre eksport, sprunget over",
    "Älterer Export, übersprungen",
  ],
  Problems: ["Hibák", "Problemer", "Probleme"],
  Row: ["Sor", "Række", "Zeile"],
  "Protected parts": ["Védett részek", "Beskyttede dele", "Geschützte Teile"],
  "New review pairs": ["Új review-párok", "Nye gennemgangspar", "Neue Prüfpaare"],
  "Repeated record ids": [
    "Ismétlődő rekordazonosítók",
    "Gentagne post-id'er",
    "Wiederholte Datensatz-IDs",
  ],
  "Records no one may see (unknown access code)": [
    "Senki által nem látható rekordok (ismeretlen hozzáférési kód)",
    "Poster, som ingen må se (ukendt adgangskode)",
    "Datensätze, die niemand sehen darf (unbekannter Zugriffscode)",
  ],
  "Missing columns": ["Hiányzó oszlopok", "Manglende kolonner", "Fehlende Spalten"],
  "Unknown codes": ["Ismeretlen kódok", "Ukendte koder", "Unbekannte Codes"],
  "Search copy": ["Kereső-másolat", "Søgekopi", "Suchkopie"],
  Waiting: ["Várakozik", "Venter", "Wartet"],
  "Updating…": ["Frissítés…", "Opdaterer…", "Wird aktualisiert…"],
  "Up to date": ["Naprakész", "Ajour", "Aktuell"],
  Written: ["Beírva", "Skrevet", "Geschrieben"],
  // ---- Concept 5.2: purpose-bound queries ----
  "Purpose of the queries": [
    "A lekérdezések célja",
    "Formålet med forespørgslerne",
    "Zweck der Abfragen",
  ],
  "Set the purpose": ["Cél megadása", "Angiv formålet", "Zweck angeben"],
  // Test 7, B5: the button says what the dialog asks for.
  "Set the case reference": ["Ügyszám megadása", "Angiv sagsnummeret", "Aktenzeichen angeben"],
  "Set the legal basis": ["Jogalap megadása", "Angiv retsgrundlaget", "Rechtsgrundlage angeben"],
  "Set the case reference and legal basis": [
    "Ügyszám és jogalap megadása",
    "Angiv sagsnummer og retsgrundlag",
    "Aktenzeichen und Rechtsgrundlage angeben",
  ],
  "Set the case reference or legal basis": [
    "Ügyszám vagy jogalap megadása",
    "Angiv sagsnummer eller retsgrundlag",
    "Aktenzeichen oder Rechtsgrundlage angeben",
  ],
  "Expected form: digits only, separated by {sep}, e.g. {example}": [
    "Elfogadott forma: csak számjegyek, „{sep}” jellel elválasztva, pl. {example}",
    "Forventet form: kun cifre, adskilt af {sep}, f.eks. {example}",
    "Erwartete Form: nur Ziffern, getrennt durch {sep}, z. B. {example}",
  ],
  "Expected form, e.g. {example}": [
    "Elfogadott forma, pl. {example}",
    "Forventet form, f.eks. {example}",
    "Erwartete Form, z. B. {example}",
  ],
  "Case reference": ["Ügyszám", "Sagsnummer", "Aktenzeichen"],
  "e.g.": ["pl.", "f.eks.", "z. B."],
  Example: ["Példa", "Eksempel", "Beispiel"],
  "Legal basis": ["Jogalap", "Retsgrundlag", "Rechtsgrundlage"],
  "Give the case reference or the legal basis before asking.": [
    "Kérdés előtt adja meg az ügyszámot vagy a jogalapot.",
    "Angiv sagsnummeret eller retsgrundlaget, før du spørger.",
    "Geben Sie vor der Frage das Aktenzeichen oder die Rechtsgrundlage an.",
  ],
  "Give the case reference or the legal basis of your queries. It is logged with every question.": [
    "Adja meg a lekérdezései ügyszámát vagy jogalapját. Minden kérdéssel együtt naplózzuk.",
    "Angiv sagsnummeret eller retsgrundlaget for dine forespørgsler. Det logges med hvert spørgsmål.",
    "Geben Sie das Aktenzeichen oder die Rechtsgrundlage Ihrer Abfragen an. Sie wird mit jeder Frage protokolliert.",
  ],
  "You may give the case reference or the legal basis of your queries. It is logged with every question.":
    [
      "Megadhatja a lekérdezései ügyszámát vagy jogalapját. Minden kérdéssel együtt naplózzuk.",
      "Du kan angive sagsnummeret eller retsgrundlaget for dine forespørgsler. Det logges med hvert spørgsmål.",
      "Sie können das Aktenzeichen oder die Rechtsgrundlage Ihrer Abfragen angeben. Sie wird mit jeder Frage protokolliert.",
    ],
  "The case reference does not have the expected form.": [
    "Az ügyszám formája nem megfelelő.",
    "Sagsnummeret har ikke den forventede form.",
    "Das Aktenzeichen hat nicht die erwartete Form.",
  ],
  "Give the case reference and the legal basis before asking.": [
    "Kérdés előtt adja meg az ügyszámot és a jogalapot.",
    "Angiv sagsnummeret og retsgrundlaget, før du spørger.",
    "Geben Sie vor der Frage das Aktenzeichen und die Rechtsgrundlage an.",
  ],
  "Give the case reference before asking.": [
    "Kérdés előtt adja meg az ügyszámot.",
    "Angiv sagsnummeret, før du spørger.",
    "Geben Sie vor der Frage das Aktenzeichen an.",
  ],
  "Give the legal basis before asking.": [
    "Kérdés előtt adja meg a jogalapot.",
    "Angiv retsgrundlaget, før du spørger.",
    "Geben Sie vor der Frage die Rechtsgrundlage an.",
  ],
  "Give the case reference and the legal basis of your queries. It is logged with every question.":
    [
      "Adja meg a lekérdezései ügyszámát és jogalapját. Minden kérdéssel együtt naplózzuk.",
      "Angiv sagsnummeret og retsgrundlaget for dine forespørgsler. Det logges med hvert spørgsmål.",
      "Geben Sie das Aktenzeichen und die Rechtsgrundlage Ihrer Abfragen an. Sie werden mit jeder Frage protokolliert.",
    ],
  "Give the case reference of your queries. It is logged with every question.": [
    "Adja meg a lekérdezései ügyszámát. Minden kérdéssel együtt naplózzuk.",
    "Angiv sagsnummeret for dine forespørgsler. Det logges med hvert spørgsmål.",
    "Geben Sie das Aktenzeichen Ihrer Abfragen an. Es wird mit jeder Frage protokolliert.",
  ],
  "Give the legal basis of your queries. It is logged with every question.": [
    "Adja meg a lekérdezései jogalapját. Minden kérdéssel együtt naplózzuk.",
    "Angiv retsgrundlaget for dine forespørgsler. Det logges med hvert spørgsmål.",
    "Geben Sie die Rechtsgrundlage Ihrer Abfragen an. Sie wird mit jeder Frage protokolliert.",
  ],
  "You may give the case reference of your queries. It is logged with every question.": [
    "Megadhatja a lekérdezései ügyszámát. Minden kérdéssel együtt naplózzuk.",
    "Du kan angive sagsnummeret for dine forespørgsler. Det logges med hvert spørgsmål.",
    "Sie können das Aktenzeichen Ihrer Abfragen angeben. Es wird mit jeder Frage protokolliert.",
  ],
  "You may give the legal basis of your queries. It is logged with every question.": [
    "Megadhatja a lekérdezései jogalapját. Minden kérdéssel együtt naplózzuk.",
    "Du kan angive retsgrundlaget for dine forespørgsler. Det logges med hvert spørgsmål.",
    "Sie können die Rechtsgrundlage Ihrer Abfragen angeben. Sie wird mit jeder Frage protokolliert.",
  ],
  "Give the case reference or the legal basis first (chat header).": [
    "Előbb adja meg az ügyszámot vagy a jogalapot (a beszélgetés fejlécében).",
    "Angiv først sagsnummeret eller retsgrundlaget (i samtalens overskrift).",
    "Geben Sie zuerst das Aktenzeichen oder die Rechtsgrundlage an (Kopfzeile des Chats).",
  ],
  // ---- Concept 5.3: the query log view (analyst: own, leader: everyone's) ----
  "Query log": ["Lekérdezési napló", "Forespørgselslog", "Abfrageprotokoll"],
  "Your own queries": ["Saját lekérdezések", "Dine egne forespørgsler", "Ihre eigenen Abfragen"],
  "Everyone's queries (leader)": [
    "Mindenki lekérdezései (vezető)",
    "Alles forespørgsler (leder)",
    "Abfragen aller Benutzer (Leitung)",
  ],
  From: ["Ettől", "Fra", "Von"],
  To: ["Eddig", "Til", "Bis"],
  Search: ["Keresés", "Søg", "Suchen"],
  "Retention (days)": ["Megőrzés (nap)", "Opbevaring (dage)", "Aufbewahrung (Tage)"],
  "No time limit": ["időkorlát nélkül", "ingen tidsgrænse", "ohne Zeitlimit"],
  "The query log could not be loaded.": [
    "A lekérdezési napló nem tölthető be.",
    "Forespørgselsloggen kunne ikke indlæses.",
    "Das Abfrageprotokoll konnte nicht geladen werden.",
  ],
  "The query log is off on this AI Box.": [
    "Ezen az AI Boxon a lekérdezési napló ki van kapcsolva.",
    "Forespørgselsloggen er slået fra på denne AI Box.",
    "Das Abfrageprotokoll ist auf dieser AI Box ausgeschaltet.",
  ],
  "No queries in this period.": [
    "Ebben az időszakban nincs lekérdezés.",
    "Ingen forespørgsler i denne periode.",
    "Keine Abfragen in diesem Zeitraum.",
  ],
  "Question text not kept (fingerprint only)": [
    "A kérdés szövege nincs megőrizve (csak ujjlenyomat)",
    "Spørgsmålets tekst gemmes ikke (kun fingeraftryk)",
    "Fragetext nicht gespeichert (nur Fingerabdruck)",
  ],
  "Protected query: only authorised members see its text and sources (fingerprint)": [
    "Védett lekérdezés: a szövegét és a forrásait csak a jogosult tagok látják (ujjlenyomat)",
    "Beskyttet forespørgsel: kun autoriserede medlemmer ser tekst og kilder (fingeraftryk)",
    "Geschützte Abfrage: Text und Quellen sehen nur berechtigte Mitglieder (Fingerabdruck)",
  ],
  "Documents outside your access": [
    "Az Ön számára nem látható dokumentumok",
    "Dokumenter uden for din adgang",
    "Dokumente außerhalb Ihres Zugriffs",
  ],
  "This day's log was altered: its hash chain is broken.": [
    "Ennek a napnak a naplóját módosították: a hash-lánca megszakadt.",
    "Denne dags log er ændret: dens hashkæde er brudt.",
    "Das Protokoll dieses Tages wurde verändert: seine Hash-Kette ist unterbrochen.",
  ],
  Question: ["Kérdés", "Spørgsmål", "Frage"],
  "Relationship query": ["Kapcsolati lekérdezés", "Relationsforespørgsel", "Beziehungsabfrage"],
  "Review list opened": [
    "Felülvizsgálati lista megnyitása",
    "Gennemgangsliste åbnet",
    "Prüfliste geöffnet",
  ],
  "Review decisions viewed": [
    "Felülvizsgálati döntések megtekintése",
    "Gennemgangsbeslutninger vist",
    "Prüfentscheidungen angesehen",
  ],
  "Spreadsheet export": ["Excel-export", "Regnearkseksport", "Tabellenexport"],
  "Dossier export": ["Dosszié-export", "Dossiereksport", "Dossierexport"],
  "Investigation diagram": ["Vizsgálati ábra", "Undersøgelsesdiagram", "Untersuchungsdiagramm"],
  "Person summaries": [
    "Személyenkénti összefoglaló",
    "Resuméer pr. person",
    "Zusammenfassungen je Person",
  ],
  "Query log view": ["Napló megtekintése", "Visning af loggen", "Protokollansicht"],
  "Read and analyse this whole document (may take minutes)": [
    "A teljes dokumentum elolvasása és elemzése (percekig tarthat)",
    "Læs og analysér hele dokumentet (kan tage minutter)",
    "Das ganze Dokument lesen und analysieren (kann Minuten dauern)",
  ],
  "Writing the answer…": ["A válasz megírása…", "Skriver svaret…", "Die Antwort wird geschrieben…"],
  "Data control & audit info": [
    "Adatkontroll & audit infó",
    "Datakontrol & auditinfo",
    "Datenkontrolle & Audit-Info",
  ],
  // ---- F6 project tracking (#tracking) ----
  "Project status": ["Projekt-állapot", "Projektstatus", "Projektstatus"],
  "Health, milestones and open tasks": [
    "Egészség, mérföldkövek és nyitott feladatok",
    "Sundhed, milepæle og åbne opgaver",
    "Status, Meilensteine und offene Aufgaben",
  ],
  Milestones: ["Mérföldkövek", "Milepæle", "Meilensteine"],
  "Milestone timeline with owners": [
    "Mérföldkő-idővonal felelősökkel",
    "Milepælstidslinje med ejere",
    "Meilenstein-Zeitplan mit Verantwortlichen",
  ],
  "Pending tasks": ["Függő feladatok", "Afventende opgaver", "Ausstehende Aufgaben"],
  "Open items grouped by owner": [
    "Nyitott tételek felelősönként",
    "Åbne punkter grupperet efter ejer",
    "Offene Punkte nach Verantwortlichen",
  ],
  Blockers: ["Blokkolók", "Blokeringer", "Blocker"],
  "Blocked items and escalations": [
    "Blokkolt tételek és eszkalációk",
    "Blokerede punkter og eskaleringer",
    "Blockierte Punkte und Eskalationen",
  ],
  "Project Status — Atlas Programme": [
    "Projekt-állapot — Atlas program",
    "Projektstatus — Atlas-programmet",
    "Projektstatus — Atlas-Programm",
  ],
  Health: ["Egészség", "Sundhed", "Status"],
  "Milestones done": ["Kész mérföldkövek", "Færdige milepæle", "Erledigte Meilensteine"],
  "Open tasks": ["Nyitott feladatok", "Åbne opgaver", "Offene Aufgaben"],
  Overdue: ["Késésben", "Forsinket", "Überfällig"],
  "Approve & Draft Email": [
    "Jóváhagyás és e-mail vázlat",
    "Godkend & udarbejd e-mail",
    "Genehmigen & E-Mail entwerfen",
  ],
  "Draft memo instead": [
    "Inkább feljegyzés vázlat",
    "Udarbejd notat i stedet",
    "Stattdessen Memo entwerfen",
  ],
  "Add section": ["Szakasz hozzáadása", "Tilføj sektion", "Abschnitt hinzufügen"],
  "Generate Slides": ["Diák generálása", "Generér slides", "Folien generieren"],
  "Generating slides…": ["Diák generálása…", "Genererer slides…", "Folien werden generiert…"],
  "Edit Content": ["Tartalom szerkesztése", "Rediger indhold", "Inhalt bearbeiten"],
  "Done editing": ["Szerkesztés kész", "Færdig med redigering", "Bearbeitung fertig"],
  "Export to ViVeSecBox": [
    "Exportálás a ViVeSecBox-ba",
    "Eksportér til ViVeSecBox",
    "Nach ViVeSecBox exportieren",
  ],
  "Re-export to ViVeSecBox": [
    "Újraexportálás a ViVeSecBox-ba",
    "Geneksportér til ViVeSecBox",
    "Erneut nach ViVeSecBox exportieren",
  ],
  Bullets: ["Felsorolás", "Punkter", "Aufzählung"],
  "Big Number": ["Nagy szám", "Stort tal", "Große Zahl"],
  "Two-Column": ["Két oszlop", "To kolonner", "Zweispaltig"],
  Source: ["Forrás", "Kilde", "Quelle"],
  "Extracted Obligations": [
    "Kinyert kötelezettségek",
    "Udtrukne forpligtelser",
    "Extrahierte Pflichten",
  ],
  "Optimization Matrix": ["Optimalizálási mátrix", "Optimeringsmatrix", "Optimierungsmatrix"],
  "Action Hub": ["Műveleti központ", "Handlingscenter", "Aktions-Hub"],
  "Fix Workflow": ["Munkafolyamat javítása", "Ret workflow", "Workflow korrigieren"],
  Priority: ["Prioritás", "Prioritet", "Priorität"],
  Owner: ["Felelős", "Ejer", "Verantwortlicher"],
  Sort: ["Rendezés", "Sortér", "Sortieren"],
  "Generate Milestone Alerts": [
    "Mérföldkő riasztások generálása",
    "Generér milepælsalarmer",
    "Meilenstein-Warnungen erstellen",
  ],
  "Alerts scheduled ✓": ["Riasztások ütemezve ✓", "Alarmer planlagt ✓", "Warnungen geplant ✓"],
  "Draft Escalation Template": [
    "Eszkalációs sablon vázlat",
    "Udarbejd eskaleringsskabelon",
    "Eskalationsvorlage entwerfen",
  ],
  "Export Flow to Drive": [
    "Folyamat exportálása a meghajtóra",
    "Eksportér flow til drev",
    "Flow auf Laufwerk exportieren",
  ],
  "Re-export Flow to Drive": [
    "Folyamat újraexportálása a meghajtóra",
    "Geneksportér flow til drev",
    "Flow erneut auf Laufwerk exportieren",
  ],
  "Analyze with AI": ["Elemzés AI-val", "Analysér med AI", "Mit KI analysieren"],
  "Insert into chat": ["Beszúrás a csevegésbe", "Indsæt i chat", "In Chat einfügen"],
  Files: ["Fájlok", "Filer", "Dateien"],
  "In-document matches": [
    "Dokumentumon belüli találatok",
    "Match i dokument",
    "Treffer im Dokument",
  ],
  "No files match your search.": [
    "Nincs a keresésnek megfelelő fájl.",
    "Ingen filer matcher din søgning.",
    "Keine Dateien entsprechen Ihrer Suche.",
  ],
  "100% Secure local processing on ViVeSecBox · No contractual data left your network.": [
    "100% biztonságos helyi feldolgozás a ViVeSecBox-on · Semmilyen szerződéses adat nem hagyta el a hálózatot.",
    "100% sikker lokal behandling på ViVeSecBox · Ingen kontraktdata forlod dit netværk.",
    "100% sichere lokale Verarbeitung auf ViVeSecBox · Keine Vertragsdaten verließen Ihr Netzwerk.",
  ],
  "🔴 Critical / High Risk": [
    "🔴 Kritikus / Magas kockázat",
    "🔴 Kritisk / Høj risiko",
    "🔴 Kritisch / Hohes Risiko",
  ],
  "🟡 Medium": ["🟡 Közepes", "🟡 Mellem", "🟡 Mittel"],
  "🔵 Routine": ["🔵 Rutin", "🔵 Rutine", "🔵 Routine"],
  "Wires email + Slack reminders for every Critical deadline.": [
    "E-mail + Slack emlékeztetőket állít be minden kritikus határidőhöz.",
    "Opsætter e-mail + Slack-påmindelser for hver kritisk deadline.",
    "Richtet E-Mail- + Slack-Erinnerungen für jede kritische Frist ein.",
  ],
  "Composes a re-negotiation email for the highest-risk clause.": [
    "Újratárgyalási e-mailt fogalmaz a legkockázatosabb záradékhoz.",
    "Skriver en genforhandlings-e-mail for klausulen med højest risiko.",
    "Verfasst eine Nachverhandlungs-E-Mail für die risikoreichste Klausel.",
  ],
  "Saves the playbook as a structured Markdown file in ViVeSecBox.": [
    "A forgatókönyvet strukturált Markdown fájlként menti a ViVeSecBox-ba.",
    "Gemmer drejebogen som en struktureret Markdown-fil i ViVeSecBox.",
    "Speichert das Playbook als strukturierte Markdown-Datei in ViVeSecBox.",
  ],

  // ---- Sub-action descriptions ----
  "Condense the latest transcript into a 5-bullet exec summary": [
    "A legutóbbi jegyzőkönyv tömörítése 5 pontos vezetői összefoglalóvá",
    "Komprimer det seneste referat til et 5-punkts ledelsesresumé",
    "Das neueste Protokoll zu einer 5-Punkte-Führungszusammenfassung verdichten",
  ],
  "Pull a clean owner-tagged task list": [
    "Tiszta, felelőssel jelölt feladatlista lekérése",
    "Hent en ren ejer-tagget opgaveliste",
    "Eine saubere, verantwortlich gekennzeichnete Aufgabenliste abrufen",
  ],
  "Draft a polished recap email to stakeholders": [
    "Csiszolt összefoglaló e-mail az érdekelteknek",
    "Udarbejd en poleret opsummerings-e-mail til interessenter",
    "Eine ausgefeilte Zusammenfassungs-E-Mail an Stakeholder entwerfen",
  ],
  "Surface risks, blockers and required escalations": [
    "Kockázatok, akadályok és szükséges eszkalációk feltárása",
    "Fremhæv risici, blokeringer og nødvendige eskaleringer",
    "Risiken, Blocker und nötige Eskalationen aufzeigen",
  ],
  "Cross-workstream weekly digest": [
    "Munkafolyamatokon átívelő heti összefoglaló",
    "Ugentligt sammendrag på tværs af arbejdsstrømme",
    "Wöchentliche Übersicht über alle Arbeitsbereiche",
  ],
  "KPI deltas vs. plan with commentary": [
    "KPI-eltérések a tervhez képest magyarázattal",
    "KPI-afvigelser vs. plan med kommentarer",
    "KPI-Abweichungen vs. Plan mit Kommentaren",
  ],
  "Post-incident review with root cause": [
    "Incidens utáni áttekintés gyökérokkal",
    "Gennemgang efter hændelse med årsagsanalyse",
    "Nachbetrachtung des Vorfalls mit Ursachenanalyse",
  ],
  "ISO / SOC2 control coverage snapshot": [
    "ISO / SOC2 kontroll-lefedettség pillanatkép",
    "ISO / SOC2 kontroldækning-øjebliksbillede",
    "ISO-/SOC2-Kontrollabdeckung-Momentaufnahme",
  ],
  "Recommendation, options, rationale": [
    "Javaslat, lehetőségek, indoklás",
    "Anbefaling, muligheder, begrundelse",
    "Empfehlung, Optionen, Begründung",
  ],
  "Internal policy change announcement": [
    "Belső szabályzatmódosítás bejelentése",
    "Meddelelse om intern politikændring",
    "Ankündigung interner Richtlinienänderung",
  ],
  "Capital allocation justification": [
    "Tőkeallokáció indoklása",
    "Begrundelse for kapitalallokering",
    "Begründung der Kapitalallokation",
  ],
  "One-page brief for the leadership team": [
    "Egyoldalas összefoglaló a vezetőségnek",
    "Et-sides oplæg til ledelsesteamet",
    "Einseitiges Briefing für das Führungsteam",
  ],
  "Full-corpus semantic lookup": [
    "Teljes korpuszra kiterjedő szemantikus keresés",
    "Semantisk opslag i hele korpus",
    "Semantische Suche im gesamten Korpus",
  ],
  "Restrict to vendor & SLA agreements": [
    "Korlátozás beszállítói és SLA megállapodásokra",
    "Begræns til leverandør- og SLA-aftaler",
    "Auf Lieferanten- und SLA-Verträge beschränken",
  ],
  "Find matching ISO control references": [
    "Megfelelő ISO kontroll-hivatkozások keresése",
    "Find matchende ISO-kontrolreferencer",
    "Passende ISO-Kontrollreferenzen finden",
  ],
  "Pull unresolved audit observations": [
    "Megoldatlan auditmegállapítások lekérése",
    "Hent uafklarede revisionsobservationer",
    "Offene Prüfungsfeststellungen abrufen",
  ],
  "Quarterly board-ready narrative": [
    "Negyedéves, igazgatóságra kész narratíva",
    "Kvartalsvis bestyrelsesklar fortælling",
    "Vierteljährliche vorstandsfertige Darstellung",
  ],
  "External-facing capability deck": [
    "Külső közönségnek szóló képesség-prezentáció",
    "Eksternt vendt kapacitetspræsentation",
    "Nach außen gerichtete Fähigkeiten-Präsentation",
  ],
  "QBR with KPIs, wins, risks": [
    "Negyedéves áttekintés KPI-okkal, eredményekkel, kockázatokkal",
    "QBR med KPI'er, gevinster, risici",
    "QBR mit KPIs, Erfolgen, Risiken",
  ],
  "Post-mortem narrative deck": [
    "Utólagos elemzés narratív prezentáció",
    "Post-mortem fortællingspræsentation",
    "Post-Mortem-Narrativ-Präsentation",
  ],
  "Use the most recent SLA in Drive": [
    "A meghajtó legújabb SLA-jának használata",
    "Brug den nyeste SLA i drevet",
    "Neuestes SLA im Laufwerk verwenden",
  ],
  "Surface notice-period & renewal tasks": [
    "Felmondási idő és megújítási feladatok feltárása",
    "Fremhæv opsigelsesvarsel- og fornyelsesopgaver",
    "Kündigungsfristen- und Verlängerungsaufgaben aufzeigen",
  ],
  "Filter to Critical priority tasks": [
    "Szűrés kritikus prioritású feladatokra",
    "Filtrer til kritiske prioritetsopgaver",
    "Auf Aufgaben mit kritischer Priorität filtern",
  ],
  "Draft an escalation matrix": [
    "Eszkalációs mátrix vázlata",
    "Udarbejd en eskaleringsmatrix",
    "Eine Eskalationsmatrix entwerfen",
  ],
  "Flag risky clauses in the latest vendor MSA": [
    "Kockázatos záradékok jelölése a legújabb beszállítói MSA-ban",
    "Markér risikable klausuler i den nyeste leverandør-MSA",
    "Riskante Klauseln im neuesten Lieferanten-MSA markieren",
  ],
  "Mutual NDA tailored to a new counterparty": [
    "Új partnerre szabott kölcsönös NDA",
    "Gensidig NDA tilpasset en ny modpart",
    "Gegenseitige NDA, zugeschnitten auf eine neue Gegenpartei",
  ],
  "Verify data-processing terms against GDPR": [
    "Adatkezelési feltételek ellenőrzése a GDPR alapján",
    "Verificer databehandlingsvilkår mod GDPR",
    "Datenverarbeitungsbedingungen anhand der DSGVO prüfen",
  ],
  "Summarise dispute exposure and options": [
    "Jogvita kitettségének és lehetőségeinek összegzése",
    "Opsummer tvist-eksponering og muligheder",
    "Streitrisiko und Optionen zusammenfassen",
  ],
  "13-week rolling cash forecast": [
    "13 hetes gördülő készpénz-előrejelzés",
    "13-ugers rullende likviditetsprognose",
    "13-Wochen-rollierende Cash-Prognose",
  ],
  "Actuals vs. plan with commentary": [
    "Tény a tervhez képest magyarázattal",
    "Faktiske tal vs. plan med kommentarer",
    "Ist vs. Plan mit Kommentaren",
  ],
  "Match invoices to metered usage": [
    "Számlák egyeztetése a mért felhasználással",
    "Match fakturaer til målt forbrug",
    "Rechnungen mit gemessenem Verbrauch abgleichen",
  ],
  "Business case for capital outlay": [
    "Üzleti indoklás a tőkekiadáshoz",
    "Business case for kapitaludgift",
    "Business Case für Kapitalausgabe",
  ],
  "Draft a senior IC role spec": [
    "Senior szakértői szerepkör leírásának vázlata",
    "Udarbejd en specifikation for en senior IC-rolle",
    "Spezifikation für eine Senior-IC-Rolle entwerfen",
  ],
  "Quarterly hiring plan by function": [
    "Negyedéves toborzási terv funkciónként",
    "Kvartalsvis ansættelsesplan pr. funktion",
    "Vierteljährlicher Einstellungsplan nach Funktion",
  ],
  "Remote-work policy refresh": [
    "Távmunka-szabályzat frissítése",
    "Opdatering af politik for fjernarbejde",
    "Aktualisierung der Homeoffice-Richtlinie",
  ],
  "Calibration brief for review cycle": [
    "Kalibrációs összefoglaló az értékelési ciklushoz",
    "Kalibreringsoplæg til evalueringscyklus",
    "Kalibrierungs-Briefing für den Bewertungszyklus",
  ],
  "Map relevant EU and national grants": [
    "Releváns EU-s és nemzeti pályázatok feltérképezése",
    "Kortlæg relevante EU- og nationale bevillinger",
    "Relevante EU- und nationale Förderungen abbilden",
  ],
  "Outline a competitive grant proposal": [
    "Versenyképes pályázati javaslat vázlata",
    "Skitsér et konkurrencedygtigt bevillingsforslag",
    "Einen wettbewerbsfähigen Förderantrag skizzieren",
  ],
  "Identify partners and roles": [
    "Partnerek és szerepek azonosítása",
    "Identificer partnere og roller",
    "Partner und Rollen identifizieren",
  ],
  "Frame impact metrics & KPIs": [
    "Hatásmutatók és KPI-ok keretezése",
    "Ramme effektmålinger & KPI'er",
    "Wirkungskennzahlen und KPIs rahmen",
  ],
  "Stage-by-stage pipeline health": [
    "Pipeline állapota szakaszonként",
    "Pipeline-sundhed trin for trin",
    "Pipeline-Gesundheit Phase für Phase",
  ],
  "Strategic plan for a key account": [
    "Stratégiai terv egy kulcsügyfélhez",
    "Strategisk plan for en nøglekunde",
    "Strategischer Plan für einen Schlüsselkunden",
  ],
  "Multi-touch outbound cadence": [
    "Több érintkezős kimenő ütemterv",
    "Multi-touch outbound-kadence",
    "Multi-Touch-Outbound-Kadenz",
  ],
  "Last quarter win-loss themes": [
    "Előző negyedév nyertes-vesztes témái",
    "Sidste kvartals win-loss-temaer",
    "Win-Loss-Themen des letzten Quartals",
  ],
  "ISO 27001 control coverage": [
    "ISO 27001 kontroll-lefedettség",
    "ISO 27001 kontroldækning",
    "ISO 27001-Kontrollabdeckung",
  ],
  "Pre-audit checklist & evidence map": [
    "Audit előtti ellenőrzőlista és bizonyítéktérkép",
    "Tjekliste før revision & bevismap",
    "Vor-Audit-Checkliste & Nachweiskarte",
  ],
  "Refresh top enterprise risks": [
    "A legfőbb vállalati kockázatok frissítése",
    "Opdater de største virksomhedsrisici",
    "Top-Unternehmensrisiken aktualisieren",
  ],
  "Data protection impact assessment": [
    "Adatvédelmi hatásvizsgálat",
    "Konsekvensanalyse vedrørende databeskyttelse",
    "Datenschutz-Folgenabschätzung",
  ],
  "One-page brief for the next board": [
    "Egyoldalas összefoglaló a következő igazgatósági ülésre",
    "Et-sides oplæg til næste bestyrelse",
    "Einseitiges Briefing für den nächsten Vorstand",
  ],
  "Structured options analysis": [
    "Strukturált lehetőségelemzés",
    "Struktureret analyse af muligheder",
    "Strukturierte Optionsanalyse",
  ],
  "Review of top 3 strategic bets": [
    "A 3 legfontosabb stratégiai fogadás áttekintése",
    "Gennemgang af top-3 strategiske væddemål",
    "Überprüfung der 3 wichtigsten strategischen Wetten",
  ],
  "Quarterly operating rhythm plan": [
    "Negyedéves működési ritmus terv",
    "Kvartalsvis driftsrytmeplan",
    "Vierteljährlicher Betriebsrhythmus-Plan",
  ],
  "Walk through every spotlighted feature step by step": [
    "Minden kiemelt funkció lépésről lépésre történő bemutatása",
    "Gennemgå hver fremhævet funktion trin for trin",
    "Jede hervorgehobene Funktion Schritt für Schritt durchgehen",
  ],
  "Composer + slash commands only": [
    "Csak a szerkesztő és a perjeles parancsok",
    "Kun komponist + skråstreg-kommandoer",
    "Nur Editor + Slash-Befehle",
  ],

  // ---- Card titles ----
  "Project Atlas — Steering Sync (12 Nov)": [
    "Atlas Projekt — Irányító egyeztetés (nov. 12.)",
    "Projekt Atlas — Styringsmøde (12. nov)",
    "Projekt Atlas — Steuerungs-Sync (12. Nov.)",
  ],
  "Weekly Status — Week 46": [
    "Heti állapot — 46. hét",
    "Ugentlig status — uge 46",
    "Wöchentlicher Status — Woche 46",
  ],
  "Decision Memo — Vendor Contract Renewal": [
    "Döntési feljegyzés — Beszállítói szerződés megújítása",
    "Beslutningsnotat — Fornyelse af leverandørkontrakt",
    "Entscheidungsmemo — Verlängerung des Lieferantenvertrags",
  ],
  "Legal Operations — Brief": [
    "Jogi műveletek — Összefoglaló",
    "Juridiske operationer — Oplæg",
    "Rechtsabteilung — Briefing",
  ],
  "Financial Desk — Snapshot": [
    "Pénzügyi részleg — Pillanatkép",
    "Finansafdeling — Øjebliksbillede",
    "Finanzabteilung — Momentaufnahme",
  ],
  "Talent & Workforce — Plan": [
    "Tehetség és munkaerő — Terv",
    "Talent & arbejdsstyrke — Plan",
    "Talent & Belegschaft — Plan",
  ],
  "Grant Strategist — Brief": [
    "Pályázati stratéga — Összefoglaló",
    "Bevillingsstrateg — Oplæg",
    "Förderstratege — Briefing",
  ],
  "Sales Operations — Pipeline Brief": [
    "Értékesítési műveletek — Pipeline összefoglaló",
    "Salgsoperationer — Pipeline-oplæg",
    "Vertriebsoperationen — Pipeline-Briefing",
  ],
  "Compliance Officer — Posture": [
    "Megfelelőségi tiszt — Helyzet",
    "Compliance-ansvarlig — Status",
    "Compliance-Beauftragter — Lage",
  ],
  "Chief of Staff — Executive Brief": [
    "Stábfőnök — Vezetői összefoglaló",
    "Stabschef — Ledelsesoplæg",
    "Stabschef — Executive-Briefing",
  ],
  "Morning Briefing — Wednesday": [
    "Reggeli tájékoztató — Szerda",
    "Morgenbriefing — Onsdag",
    "Morgen-Briefing — Mittwoch",
  ],
  "Draft Outline — Q2 Security Roadmap": [
    "Vázlat tervezet — Q2 Biztonsági Útiterv",
    "Udkast til disposition — Q2 Sikkerheds-roadmap",
    "Gliederungsentwurf — Q2 Sicherheits-Roadmap",
  ],
  "Q2 Security Roadmap — Draft Deck": [
    "Q2 Biztonsági Útiterv — Diabemutató tervezet",
    "Q2 Sikkerheds-roadmap — Udkast til præsentation",
    "Q2 Sicherheits-Roadmap — Entwurf des Foliensatzes",
  ],
  "Workflow Playbook — Cloud Infrastructure SLA 2026": [
    "Munkafolyamat forgatókönyv — Felhő-infrastruktúra SLA 2026",
    "Workflow-drejebog — Cloud-infrastruktur SLA 2026",
    "Workflow-Playbook — Cloud-Infrastruktur-SLA 2026",
  ],
  "Escalation Draft — Re-negotiation Request": [
    "Eszkalációs tervezet — Újratárgyalási kérelem",
    "Eskaleringsudkast — Anmodning om genforhandling",
    "Eskalationsentwurf — Nachverhandlungsanfrage",
  ],

  // ---- Report metrics / status / task titles ----
  Velocity: ["Sebesség", "Hastighed", "Geschwindigkeit"],
  "Open risks": ["Nyitott kockázatok", "Åbne risici", "Offene Risiken"],
  "Budget burn": ["Költségvetés-felhasználás", "Budgetforbrug", "Budgetverbrauch"],
  "Customer NPS": ["Ügyfél NPS", "Kunde-NPS", "Kunden-NPS"],
  "On Track": ["Ütemterv szerint", "På sporet", "Im Plan"],
  Delayed: ["Késik", "Forsinket", "Verzögert"],
  "At Risk": ["Veszélyben", "I risiko", "Gefährdet"],
  Done: ["Kész", "Færdig", "Erledigt"],
  "Atlas v2.1 rollout": ["Atlas v2.1 bevezetés", "Atlas v2.1-udrulning", "Atlas v2.1-Einführung"],
  "ViVeSec penetration test": [
    "ViVeSec behatolásteszt",
    "ViVeSec-penetrationstest",
    "ViVeSec-Penetrationstest",
  ],
  "Vendor contract renewal": [
    "Beszállítói szerződés megújítása",
    "Fornyelse af leverandørkontrakt",
    "Verlängerung des Lieferantenvertrags",
  ],
  "Compliance audit prep": [
    "Megfelelőségi audit előkészítése",
    "Forberedelse af compliance-revision",
    "Vorbereitung des Compliance-Audits",
  ],

  // ---- Summary bullets / actions / email ----
  "Q4 rollout shifted to 9 Dec to accommodate vendor security review.": [
    "A Q4 bevezetés december 9-re tolódott a beszállítói biztonsági felülvizsgálat miatt.",
    "Q4-udrulningen er flyttet til 9. dec for at give plads til leverandørens sikkerhedsgennemgang.",
    "Die Q4-Einführung wurde auf den 9. Dez. verschoben, um die Sicherheitsprüfung des Lieferanten zu berücksichtigen.",
  ],
  "Budget reallocation of €42K from training to compliance approved by CFO.": [
    "A pénzügyi igazgató jóváhagyta 42 ezer euró átcsoportosítását képzésről megfelelőségre.",
    "Budgetomfordeling på €42K fra uddannelse til compliance godkendt af CFO.",
    "Budgetumverteilung von 42 Tsd. € von Schulung zu Compliance vom CFO genehmigt.",
  ],
  "Three open risks logged; mitigation owners assigned.": [
    "Három nyitott kockázat rögzítve; a mérséklés felelősei kijelölve.",
    "Tre åbne risici registreret; ejere for afhjælpning udpeget.",
    "Drei offene Risiken erfasst; Verantwortliche für Minderung zugewiesen.",
  ],
  "Send updated Gantt to steering committee": [
    "Frissített Gantt-diagram küldése az irányítóbizottságnak",
    "Send opdateret Gantt til styregruppen",
    "Aktualisiertes Gantt an den Lenkungsausschuss senden",
  ],
  "Confirm penetration test window with ViVeSec": [
    "Behatolásteszt időablakának egyeztetése a ViVeSec-kel",
    "Bekræft penetrationstest-vindue med ViVeSec",
    "Penetrationstest-Fenster mit ViVeSec bestätigen",
  ],
  "Draft change-request memo for the board": [
    "Változtatási kérelem feljegyzés az igazgatóságnak",
    "Udarbejd ændringsanmodningsnotat til bestyrelsen",
    "Änderungsantrags-Memo für den Vorstand entwerfen",
  ],
  "Refresh vendor risk matrix v3.2": [
    "Beszállítói kockázati mátrix v3.2 frissítése",
    "Opdater leverandørrisikomatrix v3.2",
    "Lieferantenrisikomatrix v3.2 aktualisieren",
  ],

  // ---- Briefing items ----
  "Vendor contract renewal decision is due by Friday — recommend drafting the memo today.": [
    "A beszállítói szerződés megújításáról péntekig dönteni kell — javasoljuk a feljegyzés mai megírását.",
    "Beslutning om fornyelse af leverandørkontrakt skal træffes inden fredag — anbefaler at udarbejde notatet i dag.",
    "Die Entscheidung zur Verlängerung des Lieferantenvertrags steht bis Freitag an — wir empfehlen, das Memo heute zu entwerfen.",
  ],
  "Atlas v2.1 release blocker on penetration test — nudge ViVeSec for the updated window.": [
    "Az Atlas v2.1 kiadásának akadálya a behatolásteszt — sürgessük a ViVeSec-et a frissített időablakért.",
    "Atlas v2.1-udgivelsesblokering på penetrationstest — skub til ViVeSec for det opdaterede vindue.",
    "Atlas-v2.1-Release-Blocker beim Penetrationstest — ViVeSec wegen des aktualisierten Fensters anstoßen.",
  ],
  "Two new documents landed in the Drive overnight — Security_Audit_Report.pdf and Vendor_Risk_Matrix.md.":
    [
      "Két új dokumentum érkezett a meghajtóra éjszaka — Security_Audit_Report.pdf és Vendor_Risk_Matrix.md.",
      "To nye dokumenter landede i drevet i nat — Security_Audit_Report.pdf og Vendor_Risk_Matrix.md.",
      "Zwei neue Dokumente sind über Nacht im Laufwerk gelandet — Security_Audit_Report.pdf und Vendor_Risk_Matrix.md.",
    ],

  // ---- Outline bullets ----
  "Title — Q2 Security Roadmap (Board-level framing)": [
    "Cím — Q2 Biztonsági Útiterv (igazgatósági szintű keretezés)",
    "Titel — Q2 Sikkerheds-roadmap (bestyrelsesniveau-ramme)",
    "Titel — Q2 Sicherheits-Roadmap (Rahmung auf Vorstandsebene)",
  ],
  "Key challenges — 3 priority vulnerabilities in local infrastructure": [
    "Fő kihívások — 3 prioritású sebezhetőség a helyi infrastruktúrában",
    "Vigtigste udfordringer — 3 prioriterede sårbarheder i lokal infrastruktur",
    "Hauptherausforderungen — 3 priorisierte Schwachstellen in der lokalen Infrastruktur",
  ],
  "Metric highlight — 99.9% threat mitigation achieved YTD": [
    "Mutató kiemelés — 99,9% fenyegetés-mérséklés az év eddigi részében",
    "Målepunkt — 99,9% trusselsafbødning opnået år til dato",
    "Kennzahl-Highlight — 99,9 % Bedrohungsabwehr seit Jahresbeginn erreicht",
  ],
  "Implementation timeline — Phase 1 (May), Phase 2 (Jun), Phase 3 (Jul)": [
    "Megvalósítási ütemterv — 1. fázis (május), 2. fázis (június), 3. fázis (július)",
    "Implementeringstidslinje — Fase 1 (maj), Fase 2 (jun), Fase 3 (jul)",
    "Umsetzungszeitplan — Phase 1 (Mai), Phase 2 (Jun.), Phase 3 (Jul.)",
  ],
  "Call to action — endorsements & resource asks for the Board": [
    "Cselekvésre ösztönzés — jóváhagyások és erőforrásigények az igazgatóság felé",
    "Opfordring til handling — godkendelser & ressourceanmodninger til bestyrelsen",
    "Handlungsaufruf — Befürwortungen & Ressourcenanfragen für den Vorstand",
  ],

  // ---- Deck slide content ----
  "Confidential — ViVeSec Protected": [
    "Bizalmas — ViVeSec által védve",
    "Fortroligt — ViVeSec-beskyttet",
    "Vertraulich — ViVeSec-geschützt",
  ],
  "Key Challenges": ["Fő kihívások", "Vigtigste udfordringer", "Hauptherausforderungen"],
  "Unpatched edge appliances expose 14% of east-west traffic to lateral movement risk.": [
    "A javítatlan peremeszközök az kelet-nyugati forgalom 14%-át teszik ki oldalirányú mozgási kockázatnak.",
    "Upatchede edge-enheder udsætter 14% af øst-vest-trafikken for risiko for lateral bevægelse.",
    "Ungepatchte Edge-Geräte setzen 14 % des Ost-West-Verkehrs dem Risiko lateraler Bewegung aus.",
  ],
  "Privileged-access reviews are run quarterly; industry benchmark is continuous attestation.": [
    "A privilegizált hozzáférések felülvizsgálata negyedévente történik; az iparági referencia a folyamatos igazolás.",
    "Gennemgang af privilegeret adgang køres kvartalsvis; brancheniveauet er kontinuerlig attestering.",
    "Überprüfungen privilegierter Zugriffe erfolgen vierteljährlich; der Branchen-Benchmark ist kontinuierliche Attestierung.",
  ],
  "Third-party vendor surface grew 22% YoY without commensurate due-diligence cadence.": [
    "A harmadik feles beszállítói felület 22%-kal nőtt éves szinten, megfelelő átvilágítási ütem nélkül.",
    "Tredjeparts leverandøroverflade voksede 22% år-til-år uden tilsvarende due diligence-kadence.",
    "Die Drittanbieter-Angriffsfläche wuchs um 22 % im Jahresvergleich ohne entsprechende Due-Diligence-Kadenz.",
  ],
  "Threat Mitigation": ["Fenyegetés-mérséklés", "Trusselsafbødning", "Bedrohungsabwehr"],
  "of detected threats neutralised at the edge in Q1 — sustaining this requires Phase 2 investment.":
    [
      "az észlelt fenyegetések közül a peremnél semlegesítve a Q1-ben — ennek fenntartása 2. fázisú befektetést igényel.",
      "af registrerede trusler neutraliseret ved kanten i Q1 — at opretholde dette kræver Fase 2-investering.",
      "der erkannten Bedrohungen wurden im Q1 am Edge neutralisiert — die Aufrechterhaltung erfordert Phase-2-Investitionen.",
    ],
  "Implementation Timeline": [
    "Megvalósítási ütemterv",
    "Implementeringstidslinje",
    "Umsetzungszeitplan",
  ],
  "Phase 1": ["1. fázis", "Fase 1", "Phase 1"],
  "Phase 2": ["2. fázis", "Fase 2", "Phase 2"],
  "Phase 3": ["3. fázis", "Fase 3", "Phase 3"],
  "Stabilise (May)": ["Stabilizálás (május)", "Stabilisér (maj)", "Stabilisieren (Mai)"],
  "Patch critical edge fleet; lock down vendor SSO.": [
    "A kritikus peremeszközök javítása; a beszállítói SSO lezárása.",
    "Patch kritisk edge-flåde; lås leverandør-SSO.",
    "Kritische Edge-Flotte patchen; Lieferanten-SSO absichern.",
  ],
  "Modernise (Jun)": ["Modernizálás (június)", "Modernisér (jun)", "Modernisieren (Jun.)"],
  "Continuous privileged-access attestation rollout.": [
    "Folyamatos privilegizált hozzáférés-igazolás bevezetése.",
    "Udrulning af kontinuerlig attestering af privilegeret adgang.",
    "Einführung kontinuierlicher Attestierung privilegierter Zugriffe.",
  ],
  "Scale (Jul)": ["Skálázás (július)", "Skalér (jul)", "Skalieren (Jul.)"],
  "Zero-trust enforcement across all third-party surfaces.": [
    "Zero-trust kikényszerítése minden harmadik feles felületen.",
    "Zero-trust-håndhævelse på tværs af alle tredjepartsoverflader.",
    "Zero-Trust-Durchsetzung über alle Drittanbieter-Oberflächen.",
  ],
  "Next Steps for the Board": [
    "Következő lépések az igazgatóságnak",
    "Næste skridt for bestyrelsen",
    "Nächste Schritte für den Vorstand",
  ],
  "Endorse the three-phase roadmap and €1.8M reallocation envelope.": [
    "Hagyja jóvá a háromfázisú útitervet és az 1,8 millió eurós átcsoportosítási keretet.",
    "Godkend den trefasede roadmap og omfordelingsrammen på €1,8M.",
    "Die dreiphasige Roadmap und den Umverteilungsrahmen von 1,8 Mio. € befürworten.",
  ],
  "Approve continuous-attestation tooling as a Q2 priority investment.": [
    "Hagyja jóvá a folyamatos igazolási eszközöket Q2 prioritású befektetésként.",
    "Godkend værktøjer til kontinuerlig attestering som en Q2-prioriteret investering.",
    "Tools zur kontinuierlichen Attestierung als priorisierte Q2-Investition genehmigen.",
  ],
  "Sponsor quarterly vendor-risk reviews chaired by the Audit Committee.": [
    "Támogasson negyedéves beszállítói kockázati felülvizsgálatokat az Auditbizottság elnökletével.",
    "Sponsorér kvartalsvise leverandørrisikogennemgange ledet af revisionsudvalget.",
    "Vierteljährliche Lieferantenrisiko-Überprüfungen unter Vorsitz des Prüfungsausschusses fördern.",
  ],
  "Current state": ["Jelenlegi állapot", "Nuværende tilstand", "Aktueller Zustand"],
  "Target state": ["Célállapot", "Måltilstand", "Zielzustand"],
  "Where we are today.": ["Ahol ma tartunk.", "Hvor vi er i dag.", "Wo wir heute stehen."],
  "Where Q2 takes us.": ["Ahová a Q2 visz minket.", "Hvor Q2 fører os hen.", "Wohin uns Q2 führt."],

  // ---- Workflow content ----
  "Workflow Optimizer": [
    "Munkafolyamat-optimalizáló",
    "Workflow-optimering",
    "Workflow-Optimierer",
  ],
  "Parsing clauses…": [
    "Záradékok elemzése…",
    "Analyserer klausuler…",
    "Klauseln werden analysiert…",
  ],
  "Extracting tasks & deadlines…": [
    "Feladatok és határidők kinyerése…",
    "Udtrækker opgaver & deadlines…",
    "Aufgaben & Fristen werden extrahiert…",
  ],
  "Calculating operational risk…": [
    "Működési kockázat kiszámítása…",
    "Beregner operationel risiko…",
    "Operatives Risiko wird berechnet…",
  ],
  "Optimization Alert · Clause 4.2 mismatch": [
    "Optimalizálási riasztás · 4.2 záradék eltérés",
    "Optimeringsalarm · Klausul 4.2-uoverensstemmelse",
    "Optimierungswarnung · Klausel 4.2-Abweichung",
  ],
  "Clause 4.2 requires a 90-day termination notice. Your internal renewal workflow is configured for 60 days — surfacing this gap before the auto-renewal window closes prevents a forced extension.":
    [
      "A 4.2 záradék 90 napos felmondási időt ír elő. A belső megújítási munkafolyamat 60 napra van beállítva — ennek a hiánynak a feltárása az automatikus megújítási időablak bezárása előtt megakadályozza a kényszerű hosszabbítást.",
      "Klausul 4.2 kræver et 90-dages opsigelsesvarsel. Din interne fornyelsesworkflow er konfigureret til 60 dage — at fremhæve dette hul, før auto-fornyelsesvinduet lukker, forhindrer en tvungen forlængelse.",
      "Klausel 4.2 erfordert eine 90-tägige Kündigungsfrist. Ihr interner Verlängerungs-Workflow ist auf 60 Tage konfiguriert — diese Lücke vor Schließung des automatischen Verlängerungsfensters aufzuzeigen, verhindert eine erzwungene Verlängerung.",
    ],
  "Synchronised · 90-day notice": [
    "Szinkronizálva · 90 napos felmondás",
    "Synkroniseret · 90-dages varsel",
    "Synchronisiert · 90-Tage-Frist",
  ],
  "Internal renewal workflow extended to 90 days — aligned to Clause 4.2. Calendar holds and Procurement reminders rescheduled.":
    [
      "A belső megújítási munkafolyamat 90 napra bővítve — a 4.2 záradékhoz igazítva. A naptári foglalások és a beszerzési emlékeztetők újraütemezve.",
      "Intern fornyelsesworkflow forlænget til 90 dage — tilpasset Klausul 4.2. Kalenderreservationer og indkøbspåmindelser omplanlagt.",
      "Interner Verlängerungs-Workflow auf 90 Tage erweitert — an Klausel 4.2 angepasst. Kalenderblockierungen und Beschaffungserinnerungen neu geplant.",
    ],
  "Phase 1 · Intake & Setup": [
    "1. fázis · Felvétel és beállítás",
    "Fase 1 · Indtag & opsætning",
    "Phase 1 · Aufnahme & Einrichtung",
  ],
  "Wire ownership, calendars, and baseline monitoring.": [
    "Felelősök, naptárak és alap-monitorozás bekötése.",
    "Forbind ejerskab, kalendere og baseline-overvågning.",
    "Verantwortlichkeiten, Kalender und Basismonitoring verdrahten.",
  ],
  "Phase 2 · Implementation": [
    "2. fázis · Megvalósítás",
    "Fase 2 · Implementering",
    "Phase 2 · Umsetzung",
  ],
  "Operational rituals that keep obligations met.": [
    "Működési rituálék, amelyek biztosítják a kötelezettségek teljesítését.",
    "Operationelle ritualer, der holder forpligtelser opfyldt.",
    "Operative Rituale, die die Erfüllung der Pflichten sicherstellen.",
  ],
  "Phase 3 · Renewal & Review": [
    "3. fázis · Megújítás és felülvizsgálat",
    "Fase 3 · Fornyelse & gennemgang",
    "Phase 3 · Verlängerung & Überprüfung",
  ],
  "Continuous review and renegotiation guard-rails.": [
    "Folyamatos felülvizsgálat és újratárgyalási védőkorlátok.",
    "Kontinuerlig gennemgang og genforhandlings-værn.",
    "Kontinuierliche Überprüfung und Nachverhandlungs-Leitplanken.",
  ],
  "System Downtime Indemnification Claim": [
    "Rendszerleállási kártalanítási igény",
    "Krav om indemnitet ved systemnedetid",
    "Schadensersatzanspruch bei Systemausfall",
  ],
  "If service drops below 99.9%, manually submit the service credit claim within 7 business days of the incident, attaching telemetry from the SRE incident bridge.":
    [
      "Ha a szolgáltatás 99,9% alá esik, kézzel nyújtsa be a szolgáltatási jóváírási igényt az incidenstől számított 7 munkanapon belül, mellékelve az SRE incidens-hídról származó telemetriát.",
      "Hvis tjenesten falder under 99,9%, indsend manuelt servicekreditkravet inden for 7 arbejdsdage efter hændelsen, vedhæft telemetri fra SRE-hændelsesbroen.",
      "Fällt der Dienst unter 99,9 %, den Servicegutschriftsanspruch manuell innerhalb von 7 Werktagen nach dem Vorfall einreichen und Telemetrie von der SRE-Incident-Bridge anhängen.",
    ],
  "Within 7 business days of any sub-99.9% incident": [
    "Bármely 99,9% alatti incidenstől számított 7 munkanapon belül",
    "Inden for 7 arbejdsdage efter enhver sub-99,9%-hændelse",
    "Innerhalb von 7 Werktagen nach jedem Vorfall unter 99,9 %",
  ],
  "Termination Notice Window Sync": [
    "Felmondási időablak szinkronizálása",
    "Synkronisering af opsigelsesvarselvindue",
    "Synchronisierung des Kündigungsfristfensters",
  ],
  "Align internal renewal cadence with the 90-day contractual notice window mandated by Clause 4.2 to avoid silent auto-renewal.":
    [
      "Igazítsa a belső megújítási ütemet a 4.2 záradék által előírt 90 napos szerződéses felmondási időablakhoz a csendes automatikus megújítás elkerülése érdekében.",
      "Tilpas intern fornyelseskadence til det 90-dages kontraktlige varselvindue mandateret af Klausul 4.2 for at undgå stiltiende auto-fornyelse.",
      "Den internen Verlängerungsrhythmus an das von Klausel 4.2 vorgeschriebene 90-tägige vertragliche Kündigungsfenster anpassen, um eine stillschweigende automatische Verlängerung zu vermeiden.",
    ],
  "T-120 days before contract anniversary": [
    "T-120 nappal a szerződés évfordulója előtt",
    "T-120 dage før kontraktens årsdag",
    "T-120 Tage vor dem Vertragsjahrestag",
  ],
  "Bi-Annual Encryption Key Rotation": [
    "Féléves titkosítási kulcsrotáció",
    "Halvårlig rotation af krypteringsnøgler",
    "Halbjährliche Verschlüsselungsschlüsselrotation",
  ],
  "Coordinate the bi-annual key rotation window with Provider's Trust Operations; validate re-wrap of all stored objects before closing the ticket.":
    [
      "Egyeztesse a féléves kulcsrotációs időablakot a szolgáltató Trust Operations csapatával; ellenőrizze az összes tárolt objektum újracsomagolását a jegy lezárása előtt.",
      "Koordinér det halvårlige nøglerotationsvindue med udbyderens Trust Operations; validér genindpakning af alle lagrede objekter, før ticketten lukkes.",
      "Das halbjährliche Schlüsselrotationsfenster mit Trust Operations des Anbieters abstimmen; das erneute Verpacken aller gespeicherten Objekte vor dem Schließen des Tickets validieren.",
    ],
  "Every 1 April & 1 October": [
    "Minden április 1-jén és október 1-jén",
    "Hver 1. april & 1. oktober",
    "Jeweils am 1. April & 1. Oktober",
  ],
  "Submit Security Compliance Report": [
    "Biztonsági megfelelőségi jelentés benyújtása",
    "Indsend sikkerheds-compliancerapport",
    "Sicherheits-Compliance-Bericht einreichen",
  ],
  "Compile the quarterly security posture summary aligning with ISO 27001 Annex A controls and attach to the Provider trust portal.":
    [
      "Állítsa össze a negyedéves biztonsági helyzetösszefoglalót az ISO 27001 A melléklet kontrolljaihoz igazítva, és csatolja a szolgáltató trust portáljához.",
      "Sammensæt det kvartalsvise sikkerhedsstatus-resumé i overensstemmelse med ISO 27001 Bilag A-kontroller og vedhæft til udbyderens trust-portal.",
      "Die vierteljährliche Sicherheitslage-Zusammenfassung gemäß ISO 27001 Anhang A-Kontrollen erstellen und im Trust-Portal des Anbieters anhängen.",
    ],
  "End of every fiscal quarter": [
    "Minden pénzügyi negyedév végén",
    "Slutningen af hvert regnskabskvartal",
    "Ende jedes Geschäftsquartals",
  ],
  "Quarterly Invoicing Verification": [
    "Negyedéves számlázás-ellenőrzés",
    "Kvartalsvis faktureringsverifikation",
    "Vierteljährliche Rechnungsprüfung",
  ],
  "Reconcile metered consumption against the Provider invoice on net-45 terms; route exceptions to Procurement within the 15-day dispute window.":
    [
      "Egyeztesse a mért fogyasztást a szolgáltató számlájával nettó 45 napos feltételek mellett; a kivételeket a 15 napos vitatási időablakon belül továbbítsa a beszerzéshez.",
      "Afstem målt forbrug mod udbyderens faktura på net-45-vilkår; send undtagelser til indkøb inden for det 15-dages tvistvindue.",
      "Den gemessenen Verbrauch mit der Anbieterrechnung zu Netto-45-Bedingungen abgleichen; Ausnahmen innerhalb des 15-tägigen Einspruchsfensters an die Beschaffung weiterleiten.",
    ],
  "Net-45 from each quarterly invoice": [
    "Nettó 45 nap minden negyedéves számlától",
    "Net-45 fra hver kvartalsfaktura",
    "Netto-45 ab jeder Quartalsrechnung",
  ],
  "Process Q3 Software License Renewal": [
    "Q3 szoftverlicenc-megújítás feldolgozása",
    "Behandl Q3-softwarelicensfornyelse",
    "Q3-Softwarelizenzverlängerung bearbeiten",
  ],
  "Trigger procurement workflow to confirm seat counts, CPI uplift, and signed order form ahead of the renewal anchor.":
    [
      "Indítsa el a beszerzési munkafolyamatot a licencszámok, a CPI-emelés és az aláírt megrendelőlap megerősítéséhez a megújítási horgony előtt.",
      "Udløs indkøbsworkflow for at bekræfte sædeantal, CPI-stigning og underskrevet ordreformular forud for fornyelsesankeret.",
      "Den Beschaffungs-Workflow auslösen, um Lizenzanzahl, CPI-Erhöhung und unterzeichnetes Bestellformular vor dem Verlängerungsanker zu bestätigen.",
    ],
  "30 days prior to Q3 renewal anchor": [
    "30 nappal a Q3 megújítási horgony előtt",
    "30 dage før Q3-fornyelsesanker",
    "30 Tage vor dem Q3-Verlängerungsanker",
  ],

  // ---- Memo / agent output bodies ----
  [`Recommendation: Renew the ViVeSec MSA for a 24-month term with a 4% CPI cap.\n\nContext\nThe current MSA expires 14 Jan 2026. Pricing remains favourable versus market (benchmarked −9% against three comparable vendors). Data-residency clause (§9.1) is aligned with our offline-first posture.\n\nDecision required\nApprove renewal at €148K/yr with the negotiated 4% CPI cap, or trigger a 90-day notice and re-tender.\n\nRisks if delayed\nLoss of preferred pricing tier; re-tender adds ~14 weeks; operational continuity impact on Atlas rollout.`]:
    [
      `Javaslat: A ViVeSec MSA megújítása 24 hónapos időtartamra, 4%-os CPI-plafonnal.\n\nHáttér\nA jelenlegi MSA 2026. január 14-én jár le. Az árazás továbbra is kedvező a piachoz képest (három összehasonlítható beszállítóhoz mérten −9%). Az adattárolási záradék (§9.1) összhangban van offline-first megközelítésünkkel.\n\nSzükséges döntés\nA megújítás jóváhagyása évi 148 ezer euróért a megtárgyalt 4%-os CPI-plafonnal, vagy 90 napos felmondás és új pályáztatás indítása.\n\nKockázatok késedelem esetén\nA kedvezményes árszint elvesztése; az új pályáztatás ~14 hetet ad hozzá; működésfolytonossági hatás az Atlas bevezetésre.`,
      `Anbefaling: Forny ViVeSec MSA'en for en 24-måneders periode med et 4% CPI-loft.\n\nKontekst\nDen nuværende MSA udløber 14. jan 2026. Prissætningen er fortsat fordelagtig i forhold til markedet (benchmarket −9% mod tre sammenlignelige leverandører). Databopælsklausulen (§9.1) er tilpasset vores offline-first-tilgang.\n\nBeslutning påkrævet\nGodkend fornyelse til €148K/år med det forhandlede 4% CPI-loft, eller udløs et 90-dages varsel og genudbud.\n\nRisici ved forsinkelse\nTab af foretrukken prisniveau; genudbud tilføjer ~14 uger; påvirkning af driftskontinuitet på Atlas-udrulning.`,
      `Empfehlung: Verlängerung des ViVeSec-MSA für eine Laufzeit von 24 Monaten mit einer CPI-Obergrenze von 4 %.\n\nKontext\nDer aktuelle MSA läuft am 14. Jan. 2026 aus. Die Preisgestaltung bleibt im Vergleich zum Markt günstig (Benchmark −9 % gegenüber drei vergleichbaren Anbietern). Die Datenresidenz-Klausel (§9.1) entspricht unserer Offline-First-Haltung.\n\nErforderliche Entscheidung\nVerlängerung zu 148 Tsd. €/Jahr mit der verhandelten CPI-Obergrenze von 4 % genehmigen oder eine 90-Tage-Kündigung auslösen und neu ausschreiben.\n\nRisiken bei Verzögerung\nVerlust der bevorzugten Preisstufe; Neuausschreibung dauert ~14 Wochen länger; Auswirkungen auf die Betriebskontinuität der Atlas-Einführung.`,
    ],
  [`Drafted on your local infrastructure. Reviewed the latest vendor MSA and surrounding agreements.\n\nKey findings\n• Liability cap stays at 12 months of fees — below market median (24 months).\n• Indemnity is mutual but excludes IP infringement claims from open-source components.\n• Termination for convenience requires 90 days notice; auto-renewal clause is silent on price.\n\nRecommendation\nNegotiate a 24-month liability cap, broaden IP indemnity, and add a price-protection rider before the next renewal window.`]:
    [
      `A helyi infrastruktúrán készült. Áttekintettük a legújabb beszállítói MSA-t és a kapcsolódó megállapodásokat.\n\nFőbb megállapítások\n• A felelősségi plafon 12 havi díjnál marad — a piaci medián (24 hónap) alatt.\n• A kártalanítás kölcsönös, de kizárja a nyílt forráskódú komponensekből eredő IP-jogsértési igényeket.\n• A felmondás 90 napos felmondási időt igényel; az automatikus megújítási záradék nem rendelkezik az árról.\n\nJavaslat\nTárgyaljunk 24 hónapos felelősségi plafonról, bővítsük az IP-kártalanítást, és illesszünk be árvédelmi kiegészítést a következő megújítási időablak előtt.`,
      `Udarbejdet på din lokale infrastruktur. Gennemgik den nyeste leverandør-MSA og tilhørende aftaler.\n\nVigtige fund\n• Ansvarsloftet forbliver på 12 måneders gebyrer — under markedsmedianen (24 måneder).\n• Skadesløsholdelsen er gensidig, men udelukker IP-krænkelseskrav fra open source-komponenter.\n• Opsigelse for bekvemmelighed kræver 90 dages varsel; auto-fornyelsesklausulen er tavs om pris.\n\nAnbefaling\nForhandl et 24-måneders ansvarsloft, udvid IP-skadesløsholdelsen, og tilføj et prisbeskyttelsestillæg før næste fornyelsesvindue.`,
      `Auf Ihrer lokalen Infrastruktur erstellt. Den neuesten Lieferanten-MSA und die zugehörigen Verträge geprüft.\n\nWichtigste Erkenntnisse\n• Die Haftungsobergrenze bleibt bei 12 Monatsgebühren — unter dem Marktmedian (24 Monate).\n• Die Freistellung ist gegenseitig, schließt aber IP-Verletzungsansprüche aus Open-Source-Komponenten aus.\n• Die ordentliche Kündigung erfordert 90 Tage Frist; die automatische Verlängerungsklausel schweigt zum Preis.\n\nEmpfehlung\nEine 24-monatige Haftungsobergrenze verhandeln, die IP-Freistellung erweitern und vor dem nächsten Verlängerungsfenster einen Preisschutzzusatz hinzufügen.`,
    ],
  [`Pulled from local ledger extracts and metered usage logs.\n\nHighlights\n• Operating cash runway: 14.2 months at current burn (€612K/mo).\n• Q4 OpEx tracking 6% under plan, driven by deferred tooling spend.\n• Two invoices flagged for reconciliation against metered usage (variance > 4%).\n\nRecommendation\nRelease the deferred tooling tranche and open a 30-day review on the flagged invoices before settlement.`]:
    [
      `Helyi főkönyvi kivonatokból és mért felhasználási naplókból származik.\n\nKiemelések\n• Működési készpénz-tartalék: 14,2 hónap a jelenlegi felhasználás mellett (havi 612 ezer euró).\n• A Q4 működési költségek 6%-kal a terv alatt vannak az elhalasztott eszközköltések miatt.\n• Két számla egyeztetésre jelölve a mért felhasználással szemben (eltérés > 4%).\n\nJavaslat\nEngedélyezzük az elhalasztott eszköz-tranche-t, és indítsunk 30 napos felülvizsgálatot a megjelölt számlákra a kiegyenlítés előtt.`,
      `Hentet fra lokale hovedbogsuddrag og målte forbrugslogfiler.\n\nHøjdepunkter\n• Driftslikviditet: 14,2 måneder ved nuværende forbrug (€612K/md).\n• Q4 OpEx ligger 6% under plan, drevet af udskudt værktøjsforbrug.\n• To fakturaer markeret til afstemning mod målt forbrug (afvigelse > 4%).\n\nAnbefaling\nFrigiv den udskudte værktøjs-tranche og åbn en 30-dages gennemgang af de markerede fakturaer før betaling.`,
      `Aus lokalen Hauptbuchauszügen und gemessenen Nutzungsprotokollen entnommen.\n\nHighlights\n• Operative Liquiditätsreichweite: 14,2 Monate bei aktuellem Verbrauch (612 Tsd. €/Monat).\n• Q4-OpEx liegt 6 % unter Plan, bedingt durch aufgeschobene Tool-Ausgaben.\n• Zwei Rechnungen zur Abstimmung mit gemessenem Verbrauch markiert (Abweichung > 4 %).\n\nEmpfehlung\nDie aufgeschobene Tool-Tranche freigeben und vor der Begleichung eine 30-tägige Prüfung der markierten Rechnungen einleiten.`,
    ],
  [`Drafted from current org snapshot and hiring pipeline.\n\nHighlights\n• 4 open senior roles; 2 at final-round, 2 stalled at sourcing.\n• Attrition holding at 7.8% TTM — under industry benchmark.\n• Remote-work policy due for refresh ahead of new EU posted-workers rules.\n\nRecommendation\nUnblock sourcing on the two stalled roles with an external partner and ship the policy refresh within 30 days.`]:
    [
      `A jelenlegi szervezeti pillanatképből és toborzási pipeline-ból készült.\n\nKiemelések\n• 4 nyitott senior pozíció; 2 a végső körben, 2 elakadt a jelöltkeresésnél.\n• A fluktuáció 7,8%-on áll (12 havi gördülő) — az iparági referenciaérték alatt.\n• A távmunka-szabályzat frissítésre szorul az új EU-s kiküldött munkavállalói szabályok előtt.\n\nJavaslat\nOldjuk fel a két elakadt pozíció jelöltkeresését külső partnerrel, és 30 napon belül vezessük be a szabályzatfrissítést.`,
      `Udarbejdet ud fra nuværende organisationsøjebliksbillede og ansættelsespipeline.\n\nHøjdepunkter\n• 4 åbne seniorroller; 2 i sidste runde, 2 gået i stå ved sourcing.\n• Medarbejderafgang ligger på 7,8% TTM — under brancheniveau.\n• Politik for fjernarbejde skal opdateres forud for nye EU-regler om udstationerede arbejdstagere.\n\nAnbefaling\nFrigør sourcing på de to fastlåste roller med en ekstern partner og udsend politikopdateringen inden for 30 dage.`,
      `Aus aktueller Organisationsmomentaufnahme und Einstellungs-Pipeline erstellt.\n\nHighlights\n• 4 offene Senior-Rollen; 2 in der Endrunde, 2 beim Sourcing ins Stocken geraten.\n• Fluktuation bei 7,8 % (rollierend 12 Monate) — unter dem Branchen-Benchmark.\n• Homeoffice-Richtlinie muss vor den neuen EU-Entsenderegeln aktualisiert werden.\n\nEmpfehlung\nDas Sourcing der beiden blockierten Rollen mit einem externen Partner entsperren und die Richtlinienaktualisierung innerhalb von 30 Tagen ausliefern.`,
    ],
  [`Mapped against the live grant landscape and our delivery track record.\n\nTop opportunities\n• Horizon Europe — Cluster 3 (Civil Security): high fit, consortium needed.\n• National Digital Resilience Fund: medium fit, fast-track timeline.\n• EIC Accelerator: high impact, requires anchor LOI.\n\nRecommendation\nLead a Cluster 3 bid with two partners already identified; parallel-track the national programme as a fallback.`]:
    [
      `Az élő pályázati környezethez és a teljesítési múltunkhoz mérten feltérképezve.\n\nLegfőbb lehetőségek\n• Horizon Europe — 3. klaszter (Polgári biztonság): magas illeszkedés, konzorcium szükséges.\n• Nemzeti Digitális Reziliencia Alap: közepes illeszkedés, gyorsított ütemterv.\n• EIC Accelerator: nagy hatás, horgony LOI szükséges.\n\nJavaslat\nVezessünk egy 3. klaszteres pályázatot a már azonosított két partnerrel; párhuzamosan futtassuk a nemzeti programot tartalékként.`,
      `Kortlagt mod det aktuelle bevillingslandskab og vores leveringshistorik.\n\nTop-muligheder\n• Horizon Europe — Cluster 3 (Civil sikkerhed): høj pasform, konsortium nødvendigt.\n• National Digital Resilience Fund: middel pasform, fast-track tidslinje.\n• EIC Accelerator: høj effekt, kræver anker-LOI.\n\nAnbefaling\nLed et Cluster 3-bud med to allerede identificerede partnere; kør det nationale program parallelt som fallback.`,
      `Anhand der aktuellen Förderlandschaft und unserer Umsetzungsbilanz abgebildet.\n\nTop-Chancen\n• Horizon Europe — Cluster 3 (Zivile Sicherheit): hohe Eignung, Konsortium erforderlich.\n• Nationaler Fonds für digitale Resilienz: mittlere Eignung, beschleunigter Zeitplan.\n• EIC Accelerator: hohe Wirkung, erfordert Anker-LOI.\n\nEmpfehlung\nEin Cluster-3-Angebot mit zwei bereits identifizierten Partnern anführen; das nationale Programm parallel als Rückfalloption verfolgen.`,
    ],
  [`Generated from CRM extract and last 90 days of activity.\n\nPipeline health\n• Coverage 3.4x quota — healthy at the top, thin at the bottom of funnel.\n• 6 deals slipped one stage in the last two weeks; 3 share the same blocker (procurement).\n• Top-3 deals concentrated risk: 41% of forecast.\n\nRecommendation\nStand up a procurement-acceleration playbook and diversify forecast with two mid-market plays already qualified.`]:
    [
      `A CRM-kivonatból és az elmúlt 90 nap tevékenységéből generálva.\n\nPipeline állapota\n• Lefedettség a kvóta 3,4-szerese — a tölcsér tetején egészséges, az alján vékony.\n• 6 ügylet csúszott egy szakaszt az elmúlt két hétben; 3 ugyanazon akadállyal küzd (beszerzés).\n• A 3 legnagyobb ügylet koncentrált kockázata: az előrejelzés 41%-a.\n\nJavaslat\nÁllítsunk fel egy beszerzés-gyorsító forgatókönyvet, és diverzifikáljuk az előrejelzést két, már minősített közepes piaci ügylettel.`,
      `Genereret fra CRM-uddrag og de seneste 90 dages aktivitet.\n\nPipeline-sundhed\n• Dækning 3,4x kvote — sund i toppen, tynd i bunden af tragten.\n• 6 aftaler gled ét trin de seneste to uger; 3 deler samme blokering (indkøb).\n• Top-3-aftaler koncentreret risiko: 41% af prognosen.\n\nAnbefaling\nEtabler en indkøbs-accelerationsdrejebog og diversificer prognosen med to allerede kvalificerede mid-market-spil.`,
      `Aus CRM-Auszug und den letzten 90 Tagen Aktivität generiert.\n\nPipeline-Gesundheit\n• Abdeckung 3,4x Quote — oben gesund, unten im Funnel dünn.\n• 6 Deals sind in den letzten zwei Wochen eine Stufe abgerutscht; 3 teilen denselben Blocker (Beschaffung).\n• Konzentriertes Risiko der Top-3-Deals: 41 % der Prognose.\n\nEmpfehlung\nEin Playbook zur Beschaffungsbeschleunigung aufbauen und die Prognose mit zwei bereits qualifizierten Mid-Market-Deals diversifizieren.`,
    ],
  [`Assessed against ISO 27001:2022 control families and active regulatory commitments.\n\nPosture summary\n• 92% control coverage; 7 controls partially implemented, 2 missing evidence.\n• DPIA outstanding for one new processing activity.\n• Audit cycle starts in 6 weeks — evidence map 80% complete.\n\nRecommendation\nClose the 2 evidence gaps this sprint and ship the DPIA before the audit window opens.`]:
    [
      `Az ISO 27001:2022 kontrollcsaládokhoz és az aktív szabályozási kötelezettségekhez mérten értékelve.\n\nHelyzetösszefoglaló\n• 92%-os kontroll-lefedettség; 7 kontroll részben megvalósítva, 2-nél hiányzik a bizonyíték.\n• Egy új adatkezelési tevékenységhez függőben lévő DPIA.\n• Az auditciklus 6 hét múlva indul — a bizonyítéktérkép 80%-ban kész.\n\nJavaslat\nZárjuk le a 2 bizonyítékhiányt ebben a sprintben, és készítsük el a DPIA-t az auditidőablak megnyílása előtt.`,
      `Vurderet mod ISO 27001:2022-kontrolfamilier og aktive regulatoriske forpligtelser.\n\nStatusoversigt\n• 92% kontroldækning; 7 kontroller delvist implementeret, 2 mangler bevis.\n• DPIA udestår for én ny behandlingsaktivitet.\n• Revisionscyklus starter om 6 uger — bevismap 80% færdig.\n\nAnbefaling\nLuk de 2 beviskløfter i denne sprint og udsend DPIA'en, før revisionsvinduet åbner.`,
      `Anhand der ISO 27001:2022-Kontrollfamilien und aktiver regulatorischer Verpflichtungen bewertet.\n\nLagezusammenfassung\n• 92 % Kontrollabdeckung; 7 Kontrollen teilweise umgesetzt, 2 ohne Nachweis.\n• DSFA für eine neue Verarbeitungstätigkeit ausstehend.\n• Auditzyklus beginnt in 6 Wochen — Nachweiskarte zu 80 % fertig.\n\nEmpfehlung\nDie 2 Nachweislücken in diesem Sprint schließen und die DSFA vor Öffnung des Auditfensters ausliefern.`,
    ],
  [`Synthesised for the next leadership review.\n\nDecisions required\n• Approve the proposed reallocation of €120K from training into compliance tooling.\n• Confirm Atlas v2.1 GA window (15 Dec) given the open penetration-test slot.\n• Sign off the revised operating rhythm (weekly ops, bi-weekly strategy).\n\nRecommendation\nDecide all three this week to keep the quarterly plan unblocked; package as a single board pre-read.`]:
    [
      `A következő vezetői áttekintéshez összeállítva.\n\nSzükséges döntések\n• 120 ezer euró javasolt átcsoportosításának jóváhagyása képzésről megfelelőségi eszközökre.\n• Az Atlas v2.1 általános elérhetőség időablakának (december 15.) megerősítése a nyitott behatolásteszt-időpont miatt.\n• A módosított működési ritmus jóváhagyása (heti működés, kéthetente stratégia).\n\nJavaslat\nMindhárom döntés meghozatala ezen a héten, hogy a negyedéves terv ne akadjon el; egyetlen igazgatósági előolvasmányként csomagolva.`,
      `Sammenfattet til næste ledelsesgennemgang.\n\nBeslutninger påkrævet\n• Godkend den foreslåede omfordeling af €120K fra uddannelse til compliance-værktøjer.\n• Bekræft Atlas v2.1 GA-vindue (15. dec) givet det åbne penetrationstest-slot.\n• Godkend den reviderede driftsrytme (ugentlig drift, hver anden uge strategi).\n\nAnbefaling\nTræf alle tre beslutninger i denne uge for at holde kvartalsplanen ublokeret; saml det som én bestyrelses-forhåndslæsning.`,
      `Für die nächste Führungsüberprüfung zusammengefasst.\n\nErforderliche Entscheidungen\n• Die vorgeschlagene Umverteilung von 120 Tsd. € von Schulung zu Compliance-Tools genehmigen.\n• Das Atlas-v2.1-GA-Fenster (15. Dez.) angesichts des offenen Penetrationstest-Slots bestätigen.\n• Den überarbeiteten Betriebsrhythmus genehmigen (wöchentlicher Betrieb, zweiwöchentliche Strategie).\n\nEmpfehlung\nAlle drei Entscheidungen diese Woche treffen, um den Quartalsplan nicht zu blockieren; als eine einzige Vorstandsvorlage zusammenfassen.`,
    ],
  [`Subject: Project Atlas — Steering Sync Recap & Next Steps\n\nHi team,\n\nQuick recap of today's steering sync:\n• Q4 rollout moves to 9 Dec to accommodate the ViVeSec security review.\n• CFO approved a €42K reallocation from training into compliance tooling.\n• Three risks remain open; owners and mitigations are listed in the action items.\n\nAction items are assigned in the workspace — please confirm by Thursday EOD.\n\nBest,\nGabor`]:
    [
      `Tárgy: Atlas Projekt — Irányító egyeztetés összefoglaló és következő lépések\n\nSziasztok,\n\nA mai irányító egyeztetés rövid összefoglalója:\n• A Q4 bevezetés december 9-re tolódik a ViVeSec biztonsági felülvizsgálat miatt.\n• A pénzügyi igazgató jóváhagyott 42 ezer euró átcsoportosítását képzésről megfelelőségi eszközökre.\n• Három kockázat továbbra is nyitott; a felelősök és a mérséklések a teendők között szerepelnek.\n\nA teendők a munkaterületen ki vannak osztva — kérlek, csütörtök munkaidő végéig erősítsétek meg.\n\nÜdv,\nGabor`,
      `Emne: Projekt Atlas — Opsummering af styringsmøde & næste skridt\n\nHej team,\n\nKort opsummering af dagens styringsmøde:\n• Q4-udrulningen flyttes til 9. dec for at give plads til ViVeSec-sikkerhedsgennemgangen.\n• CFO godkendte en omfordeling på €42K fra uddannelse til compliance-værktøjer.\n• Tre risici er fortsat åbne; ejere og afhjælpninger er anført i handlingspunkterne.\n\nHandlingspunkter er tildelt i arbejdsområdet — bekræft venligst inden torsdag ved arbejdsdagens slutning.\n\nBedste hilsner,\nGabor`,
      `Betreff: Projekt Atlas — Zusammenfassung des Steuerungs-Syncs & nächste Schritte\n\nHallo Team,\n\nKurze Zusammenfassung des heutigen Steuerungs-Syncs:\n• Die Q4-Einführung verschiebt sich auf den 9. Dez., um die ViVeSec-Sicherheitsprüfung zu berücksichtigen.\n• Der CFO genehmigte eine Umverteilung von 42 Tsd. € von Schulung zu Compliance-Tools.\n• Drei Risiken bleiben offen; Verantwortliche und Minderungen sind in den Aufgaben aufgeführt.\n\nDie Aufgaben sind im Workspace zugewiesen — bitte bis Donnerstag Geschäftsschluss bestätigen.\n\nBeste Grüße,\nGabor`,
    ],
  // ---- Guided dialogs (spec F1/F3/F5 UX logic) ----
  "meeting summary": ["ülésösszefoglaló", "mødereferat", "Besprechungszusammenfassung"],
  presentation: ["prezentáció", "præsentation", "Präsentation"],
  "decision making memo": ["döntési memó", "beslutningsnotat", "Entscheidungsmemo"],
  "Who is the audience of the presentation?": [
    "Ki a prezentáció célközönsége?",
    "Hvem er præsentationens målgruppe?",
    "Wer ist das Publikum der Präsentation?",
  ],
  "Who is the audience of the decision making memo?": [
    "Ki a döntési memó címzettje?",
    "Hvem er beslutningsnotatets målgruppe?",
    "Wer ist der Adressat des Entscheidungsmemos?",
  ],
  "What is the purpose of the presentation?": [
    "Mi a prezentáció célja?",
    "Hvad er formålet med præsentationen?",
    "Was ist der Zweck der Präsentation?",
  ],
  "What is the purpose of the decision making memo?": [
    "Mi a döntési memó célja?",
    "Hvad er formålet med beslutningsnotatet?",
    "Was ist der Zweck des Entscheidungsmemos?",
  ],
  "Select the file(s) to be used as source for the meeting summary.": [
    "Válaszd ki az ülésösszefoglaló forrásául szolgáló fájlokat.",
    "Vælg de filer, der skal bruges som kilde til mødereferatet.",
    "Wählen Sie die Dateien als Quelle für die Besprechungszusammenfassung.",
  ],
  "Select the file(s) to be used as source for the presentation.": [
    "Válaszd ki a prezentáció forrásául szolgáló fájlokat.",
    "Vælg de filer, der skal bruges som kilde til præsentationen.",
    "Wählen Sie die Dateien als Quelle für die Präsentation.",
  ],
  "Select the file(s) to be used as source for the decision making memo.": [
    "Válaszd ki a döntési memó forrásául szolgáló fájlokat.",
    "Vælg de filer, der skal bruges som kilde til beslutningsnotatet.",
    "Wählen Sie die Dateien als Quelle für das Entscheidungsmemo.",
  ],
  "Is there any other relevant file or information that could be important for getting the best result with the meeting summary?":
    [
      "Van más releváns fájl vagy információ, ami fontos lehet a legjobb ülésösszefoglalóhoz?",
      "Er der andre relevante filer eller oplysninger, der kan være vigtige for det bedste mødereferat?",
      "Gibt es weitere relevante Dateien oder Informationen für ein optimales Ergebnis der Besprechungszusammenfassung?",
    ],
  "Is there any other relevant file or information that could be important for getting the best result with the presentation?":
    [
      "Van más releváns fájl vagy információ, ami fontos lehet a legjobb prezentációhoz?",
      "Er der andre relevante filer eller oplysninger, der kan være vigtige for den bedste præsentation?",
      "Gibt es weitere relevante Dateien oder Informationen für ein optimales Ergebnis der Präsentation?",
    ],
  "Is there any other relevant file or information that could be important for getting the best result with the decision making memo?":
    [
      "Van más releváns fájl vagy információ, ami fontos lehet a legjobb döntési memóhoz?",
      "Er der andre relevante filer eller oplysninger, der kan være vigtige for det bedste beslutningsnotat?",
      "Gibt es weitere relevante Dateien oder Informationen für ein optimales Ergebnis des Entscheidungsmemos?",
    ],
  "Please describe the decision making situation.": [
    "Kérlek, írd le a döntési helyzetet.",
    "Beskriv venligst beslutningssituationen.",
    "Bitte beschreiben Sie die Entscheidungssituation.",
  ],
  "Project summary & review (general)": [
    "Projektösszefoglaló és áttekintés (általános)",
    "Projektresumé & gennemgang (generel)",
    "Projektzusammenfassung & Überblick (allgemein)",
  ],
  "Project pitch": ["Projektbemutató", "Projektpitch", "Projekt-Pitch"],
  "Situation analysis with 3 suggested solution scenarios": [
    "Helyzetelemzés 3 javasolt megoldási forgatókönyvvel",
    "Situationsanalyse med 3 foreslåede løsningsscenarier",
    "Situationsanalyse mit 3 vorgeschlagenen Lösungsszenarien",
  ],
  "Decision making support backed up by data": [
    "Adatokkal alátámasztott döntéstámogatás",
    "Beslutningsstøtte underbygget af data",
    "Datengestützte Entscheidungsunterstützung",
  ],
  "Find new perspectives": [
    "Új nézőpontok keresése",
    "Find nye perspektiver",
    "Neue Perspektiven finden",
  ],
  "Else — describe it yourself": [
    "Egyéb — írd le magad",
    "Andet — beskriv det selv",
    "Sonstiges — selbst beschreiben",
  ],
  "Add the purpose to find the right context": [
    "Add meg a célt a megfelelő kontextushoz",
    "Tilføj formålet for at finde den rette kontekst",
    "Zweck angeben, um den richtigen Kontext zu finden",
  ],
  Step: ["Lépés", "Trin", "Schritt"],
  Continue: ["Tovább", "Fortsæt", "Weiter"],
  "e.g. the board of directors": ["pl. az igazgatóság", "f.eks. bestyrelsen", "z. B. der Vorstand"],
  "Describe the decision to be made": [
    "Írd le a meghozandó döntést",
    "Beskriv den beslutning, der skal træffes",
    "Beschreiben Sie die zu treffende Entscheidung",
  ],
  // ---- Document viewer (the real file, fetched from the ViVeSecBox) ----
  "Fetching the document from the ViVeSecBox…": [
    "Dokumentum lekérése a ViVeSecBoxról…",
    "Henter dokumentet fra ViVeSecBox…",
    "Dokument wird von der ViVeSecBox geholt…",
  ],
  "The ViVeSecBox did not hand over this document.": [
    "A ViVeSecBox nem adta át ezt a dokumentumot.",
    "ViVeSecBox udleverede ikke dette dokument.",
    "Die ViVeSecBox hat dieses Dokument nicht übergeben.",
  ],
  "Only the first part of this document is shown here.": [
    "Itt csak a dokumentum eleje látszik.",
    "Kun den første del af dokumentet vises her.",
    "Hier wird nur der erste Teil des Dokuments angezeigt.",
  ],
  "Simplified preview: the formatting of the original is not shown.": [
    "Egyszerűsített előnézet: az eredeti formázása nem látszik.",
    "Forenklet visning: originalens formatering vises ikke.",
    "Vereinfachte Vorschau: Die Formatierung des Originals wird nicht angezeigt.",
  ],
  "Download the original": ["Az eredeti letöltése", "Hent originalen", "Original herunterladen"],
  "Download failed": ["A letöltés nem sikerült", "Download mislykkedes", "Download fehlgeschlagen"],
  "The document has no text or tables to show.": [
    "A dokumentumban nincs megjeleníthető szöveg vagy táblázat.",
    "Dokumentet har ingen tekst eller tabeller at vise.",
    "Das Dokument enthält keinen Text und keine Tabellen zum Anzeigen.",
  ],
  "{shown} of {total} rows": [
    "{shown} / {total} sor",
    "{shown} af {total} rækker",
    "{shown} von {total} Zeilen",
  ],
  "Show more rows": ["Több sor", "Vis flere rækker", "Mehr Zeilen anzeigen"],
  Text: ["Szöveg", "Tekst", "Text"],
  "This format cannot be shown in the browser.": [
    "Ez a formátum nem jeleníthető meg a böngészőben.",
    "Dette format kan ikke vises i browseren.",
    "Dieses Format kann im Browser nicht angezeigt werden.",
  ],
  Download: ["Letöltés", "Download", "Herunterladen"],
  // ---- Quick-action narrowing questions ----
  report: ["riport", "rapport", "Bericht"],
  search: ["keresés", "søgning", "Suche"],
  "Who is the audience of the report?": [
    "Ki a riport célközönsége?",
    "Hvem er rapportens målgruppe?",
    "Wer ist die Zielgruppe des Berichts?",
  ],
  "What is the purpose of the meeting summary?": [
    "Mi az ülésösszefoglaló célja?",
    "Hvad er formålet med mødereferatet?",
    "Was ist der Zweck der Besprechungszusammenfassung?",
  ],
  "What should the meeting summary cover?": [
    "Mire terjedjen ki az ülésösszefoglaló?",
    "Hvad skal mødereferatet dække?",
    "Was soll die Besprechungszusammenfassung abdecken?",
  ],
  "What should the report cover?": [
    "Mire terjedjen ki a riport?",
    "Hvad skal rapporten dække?",
    "Was soll der Bericht abdecken?",
  ],
  "Select the file(s) to be used as source for the report.": [
    "Válaszd ki a riport forrásául szolgáló fájlokat.",
    "Vælg de filer, der skal bruges som kilde til rapporten.",
    "Wählen Sie die Dateien als Quelle für den Bericht.",
  ],
  "What are you searching for?": ["Mit keresel?", "Hvad søger du efter?", "Wonach suchen Sie?"],
  "What words or keywords should it focus on?": [
    "Mely szavakra vagy kulcsszavakra összpontosítson?",
    "Hvilke ord eller nøgleord skal den fokusere på?",
    "Auf welche Wörter oder Schlüsselwörter soll sie sich konzentrieren?",
  ],
  "What type of report do you want?": [
    "Milyen típusú riportot szeretnél?",
    "Hvilken type rapport ønsker du?",
    "Welche Art von Bericht möchten Sie?",
  ],
  "Select the aspect of the report.": [
    "Válaszd ki a riport szempontját.",
    "Vælg rapportens synsvinkel.",
    "Wählen Sie die Perspektive des Berichts.",
  ],
  "Quick report — short, summarized, bullet points": [
    "Gyors riport — rövid, összegző, felsoroláspontok",
    "Hurtig rapport — kort, opsummeret, punktform",
    "Kurzbericht — knapp, zusammengefasst, Stichpunkte",
  ],
  "General report — detailed and descriptive": [
    "Általános riport — részletes és leíró",
    "Generel rapport — detaljeret og beskrivende",
    "Allgemeiner Bericht — detailliert und beschreibend",
  ],
  "General (no specific aspect)": [
    "Általános (nincs külön szempont)",
    "Generel (ingen særlig synsvinkel)",
    "Allgemein (keine bestimmte Perspektive)",
  ],
  Marketing: ["Marketing", "Marketing", "Marketing"],
  Sales: ["Értékesítés", "Salg", "Vertrieb"],
  Financial: ["Pénzügyi", "Finansiel", "Finanzen"],
  IT: ["IT", "IT", "IT"],
  HR: ["HR", "HR", "HR"],
  "Business strategy": ["Üzleti stratégia", "Forretningsstrategi", "Geschäftsstrategie"],
  "Describe what you are looking for": [
    "Írd le, mit keresel",
    "Beskriv, hvad du leder efter",
    "Beschreiben Sie, wonach Sie suchen",
  ],
  "e.g. the Q2 results and the risks behind them": [
    "pl. a Q2 eredmények és a mögöttük álló kockázatok",
    "f.eks. Q2-resultaterne og risiciene bag dem",
    "z. B. die Q2-Ergebnisse und die dahinterliegenden Risiken",
  ],
  "e.g. budget, deadline, risk": [
    "pl. költségvetés, határidő, kockázat",
    "f.eks. budget, deadline, risiko",
    "z. B. Budget, Frist, Risiko",
  ],
  "Search the drive": ["Keresés a meghajtón", "Søg på drevet", "Im Laufwerk suchen"],
  "No files on this drive.": [
    "Nincs fájl ezen a meghajtón.",
    "Ingen filer på dette drev.",
    "Keine Dateien auf diesem Laufwerk.",
  ],
  "Use the whole drive": [
    "A teljes meghajtó használata",
    "Brug hele drevet",
    "Gesamtes Laufwerk verwenden",
  ],
  "Use selected": ["Kijelöltek használata", "Brug valgte", "Auswahl verwenden"],
  "Anything else the model should know (optional)": [
    "Bármi más, amit a modellnek tudnia kell (nem kötelező)",
    "Andet modellen bør vide (valgfrit)",
    "Sonstiges, das das Modell wissen sollte (optional)",
  ],
  "No, nothing else": ["Nem, semmi más", "Nej, intet andet", "Nein, sonst nichts"],
  "Answer the question above to continue.": [
    "Válaszolj a fenti kérdésre a folytatáshoz.",
    "Besvar spørgsmålet ovenfor for at fortsætte.",
    "Beantworten Sie die obige Frage, um fortzufahren.",
  ],
  "Cancelled.": ["Megszakítva.", "Annulleret.", "Abgebrochen."],
  Soon: ["Hamarosan", "Snart", "Bald"],
  Edit: ["Szerkesztés", "Rediger", "Bearbeiten"],
  "Edit this output before saving": [
    "Szerkeszd a kimenetet mentés előtt",
    "Rediger dette output før du gemmer",
    "Diese Ausgabe vor dem Speichern bearbeiten",
  ],
  "Matching file names": ["Egyező fájlnevek", "Matchende filnavne", "Passende Dateinamen"],
  // ---- Answer feedback (rating buttons on every live card) ----
  "Good answer": ["Jó válasz", "Godt svar", "Gute Antwort"],
  "Bad answer": ["Rossz válasz", "Dårligt svar", "Schlechte Antwort"],
  "What was wrong?": ["Mi volt a gond?", "Hvad var der galt?", "Was war das Problem?"],
  "Wrong source": ["Rossz forrás", "Forkert kilde", "Falsche Quelle"],
  "Made-up data": ["Kitalált adat", "Opdigtede data", "Erfundene Daten"],
  "Should have answered": [
    "Válaszolnia kellett volna",
    "Burde have svaret",
    "Hätte antworten sollen",
  ],
  Incomplete: ["Hiányos", "Ufuldstændig", "Unvollständig"],
  "Wrong format": ["Rossz formátum", "Forkert format", "Falsches Format"],
  "Add comment": ["Megjegyzés", "Tilføj kommentar", "Kommentar hinzufügen"],
  "Edit comment": ["Megjegyzés szerkesztése", "Redigér kommentar", "Kommentar bearbeiten"],
  "Comment on the answer": [
    "Megjegyzés a válaszhoz",
    "Kommentar til svaret",
    "Kommentar zur Antwort",
  ],
  "Your comment on this answer (optional)": [
    "Megjegyzése a válaszhoz (nem kötelező)",
    "Din kommentar til svaret (valgfrit)",
    "Ihr Kommentar zur Antwort (optional)",
  ],
  "Feedback saved on the AI Box.": [
    "Az értékelés mentve az AI Boxon.",
    "Feedback gemt på AI Boxen.",
    "Feedback auf der AI Box gespeichert.",
  ],
  "Could not save the feedback.": [
    "Nem sikerült menteni az értékelést.",
    "Feedback kunne ikke gemmes.",
    "Feedback konnte nicht gespeichert werden.",
  ],
  // ---- Background jobs (queued quick actions that survive a reload) ----
  "Background jobs": ["Háttérfeladatok", "Baggrundsopgaver", "Hintergrundaufgaben"],
  "Background task": ["Háttérfeladat", "Baggrundsopgave", "Hintergrundaufgabe"],
  "Background result": ["Háttéreredmény", "Baggrundsresultat", "Hintergrundergebnis"],
  "Cancel job": ["Feladat megszakítása", "Annullér opgave", "Aufgabe abbrechen"],
  Delete: ["Törlés", "Slet", "Löschen"],
  "Delete task": ["Feladat törlése", "Slet opgave", "Aufgabe löschen"],
  "The task could not be deleted.": [
    "A feladatot nem sikerült törölni.",
    "Opgaven kunne ikke slettes.",
    "Die Aufgabe konnte nicht gelöscht werden.",
  ],
  "Cancel requested": ["Megszakítás kérve", "Annullering anmodet", "Abbruch angefordert"],
  Queued: ["Sorban áll", "I kø", "In Warteschlange"],
  Running: ["Fut", "Kører", "Läuft"],
  Completed: ["Kész", "Fuldført", "Abgeschlossen"],
  Cancelled: ["Megszakítva", "Annulleret", "Abgebrochen"],
  Interrupted: ["Félbeszakadt", "Afbrudt", "Unterbrochen"],
  "Interrupted by a restart": [
    "Újraindítás miatt megszakítva",
    "Afbrudt af en genstart",
    "Wegen eines Neustarts unterbrochen",
  ],
  "Interrupted by a shutdown": [
    "Leállítás miatt megszakítva",
    "Afbrudt af en nedlukning",
    "Wegen eines Herunterfahrens unterbrochen",
  ],
  "the AI Box was shutting down": [
    "az AI Box éppen leállt",
    "AI Box'en var ved at lukke ned",
    "die AI Box wurde gerade heruntergefahren",
  ],
  Failed: ["Sikertelen", "Mislykkedes", "Fehlgeschlagen"],
  new: ["új", "nye", "neu"],
  active: ["aktív", "aktive", "aktiv"],
  All: ["Mind", "Alle", "Alle"],
  Active: ["Aktív", "Aktive", "Aktiv"],
  New: ["Új", "Nye", "Neu"],
  Open: ["Megnyitás", "Åbn", "Öffnen"],
  "In progress": ["Folyamatban", "I gang", "Läuft"],
  Today: ["Ma", "I dag", "Heute"],
  Earlier: ["Korábbi", "Tidligere", "Früher"],
  "Back to tasks": ["Vissza a feladatokhoz", "Tilbage til opgaver", "Zurück zu den Aufgaben"],
  "Filter tasks": ["Feladatok szűrése", "Filtrér opgaver", "Aufgaben filtern"],
  "No task matches the filter.": [
    "Nincs a szűrőnek megfelelő feladat.",
    "Ingen opgave matcher filteret.",
    "Keine Aufgabe entspricht dem Filter.",
  ],
  "Loading the result…": [
    "Az eredmény betöltése…",
    "Indlæser resultatet…",
    "Ergebnis wird geladen…",
  ],
  tokens: ["token", "tokens", "Tokens"],
  chars: ["karakter", "tegn", "Zeichen"],
  "The job could not be started.": [
    "A feladatot nem sikerült elindítani.",
    "Opgaven kunne ikke startes.",
    "Die Aufgabe konnte nicht gestartet werden.",
  ],
  "The job could not be cancelled.": [
    "A feladatot nem sikerült megszakítani.",
    "Opgaven kunne ikke annulleres.",
    "Die Aufgabe konnte nicht abgebrochen werden.",
  ],
  "The request continues in the background.": [
    "A kérés a háttérben folytatódik.",
    "Anmodningen fortsætter i baggrunden.",
    "Die Anfrage läuft im Hintergrund weiter.",
  ],
  "The question was stopped.": [
    "A kérdés leállítva.",
    "Spørgsmålet blev stoppet.",
    "Die Frage wurde angehalten.",
  ],
  "Stopping…": ["Leállítás folyamatban…", "Stopper…", "Wird angehalten…"],
  "Background recovery will be available after the AI Box adapter is updated.": [
    "A háttérfeladatok helyreállítása az AI Box adapter frissítése után lesz elérhető.",
    "Gendannelse af baggrundsopgaver bliver tilgængelig, når AI Box-adapteren er opdateret.",
    "Die Wiederherstellung von Hintergrundaufgaben ist nach dem Update des AI-Box-Adapters verfügbar.",
  ],
  // ---- Drive browsing and file search ----
  "Open File Explorer": ["Fájlkezelő megnyitása", "Åbn filstifinder", "Datei-Explorer öffnen"],
  "This folder is empty.": ["Ez a mappa üres.", "Denne mappe er tom.", "Dieser Ordner ist leer."],
  "Search in": ["Keresés itt", "Søg i", "Suchen in"],
  "All drives": ["Összes meghajtó", "Alle drev", "Alle Laufwerke"],
  // R-K5: the active drive the user picks when the ViVeSecBox named none.
  "Active drive": ["Aktív meghajtó", "Aktivt drev", "Aktives Laufwerk"],
  "Choose a drive": ["Válasszon meghajtót", "Vælg et drev", "Laufwerk wählen"],
  "Active drive: files are saved here and searched by default": [
    "Aktív meghajtó: ide mentünk, és alapból itt keresünk",
    "Aktivt drev: filer gemmes her, og der søges her som standard",
    "Aktives Laufwerk: Dateien werden hier gespeichert und standardmäßig hier gesucht",
  ],
  "The active drive could not be changed.": [
    "Az aktív meghajtót nem sikerült átváltani.",
    "Det aktive drev kunne ikke skiftes.",
    "Das aktive Laufwerk konnte nicht gewechselt werden.",
  ],
  "Only drives with at least one synced file are shown. A new or empty drive appears once a file on it has been synced.":
    [
      "Csak azok a meghajtók látszanak, amelyeken már van szinkronizált fájl. Egy új vagy üres meghajtó akkor jelenik meg, amint lesz rajta szinkronizált fájl.",
      "Kun drev med mindst én synkroniseret fil vises. Et nyt eller tomt drev vises, så snart en fil på det er synkroniseret.",
      "Es werden nur Laufwerke mit mindestens einer synchronisierten Datei angezeigt. Ein neues oder leeres Laufwerk erscheint, sobald eine Datei darauf synchronisiert wurde.",
    ],
  "1 matching file in this drive": [
    "1 egyező fájl ezen a meghajtón",
    "1 matchende fil i dette drev",
    "1 passende Datei in diesem Laufwerk",
  ],
  "matching files in this drive": [
    "egyező fájl ezen a meghajtón",
    "matchende filer i dette drev",
    "passende Dateien in diesem Laufwerk",
  ],
  // R-K5 3/3: the file panel browses and searches the drives under "Search in".
  "Selected drives": ["Kiválasztott meghajtók", "Valgte drev", "Ausgewählte Laufwerke"],
  "Search the selected drives": [
    "Keresés a kiválasztott meghajtókon",
    "Søg i de valgte drev",
    "In den ausgewählten Laufwerken suchen",
  ],
  "1 matching file in the selected drives": [
    "1 egyező fájl a kiválasztott meghajtókon",
    "1 matchende fil i de valgte drev",
    "1 passende Datei in den ausgewählten Laufwerken",
  ],
  "matching files in the selected drives": [
    "egyező fájl a kiválasztott meghajtókon",
    "matchende filer i de valgte drev",
    "passende Dateien in den ausgewählten Laufwerken",
  ],
  "first results only": [
    "csak az első találatok",
    "kun de første resultater",
    "nur die ersten Ergebnisse",
  ],
  // ---- Confidence badge ----
  Confidence: ["Megbízhatóság", "Sikkerhed", "Konfidenz"],
  "Confidence score (retrieval + generation)": [
    "Megbízhatósági pontszám (visszakeresés + generálás)",
    "Sikkerhedsscore (søgning + generering)",
    "Konfidenzwert (Retrieval + Generierung)",
  ],
  // ---- Voice mode ----
  "Ask by voice": ["Kérdezés hanggal", "Spørg med stemmen", "Per Sprache fragen"],
  "Stop recording and send": [
    "Felvétel leállítása és küldés",
    "Stop optagelsen og send",
    "Aufnahme beenden und senden",
  ],
  "Listening… press the square to send.": [
    "Hallgatom… nyomd meg a négyzetet a küldéshez.",
    "Lytter… tryk på firkanten for at sende.",
    "Ich höre zu… zum Senden das Quadrat drücken.",
  ],
  "Transcribing on the AI Box…": [
    "Átírás az AI Boxon…",
    "Transskriberer på AI Boxen…",
    "Transkription auf der AI Box…",
  ],
  "Read the last answer": [
    "Utolsó válasz felolvasása",
    "Læs det seneste svar op",
    "Letzte Antwort vorlesen",
  ],
  "Stop reading": ["Felolvasás leállítása", "Stop oplæsningen", "Vorlesen stoppen"],
  Send: ["Küldés", "Send", "Senden"],
  // ---- Relationship analysis (E26) ----
  // E33: the relationship view's name unless the domain profile names it.
  Connections: ["Összefüggések", "Sammenhænge", "Zusammenhänge"],
  Explore: ["Felderítés", "Udforsk", "Erkunden"],
  Review: ["Felülvizsgálat", "Gennemgang", "Prüfung"],
  Processing: ["Feldolgozás", "Behandling", "Verarbeitung"],
  "Domain profile": ["Szakterületi profil", "Domæneprofil", "Fachprofil"],
  "Search people, organisations, places, numbers…": [
    "Személyek, szervezetek, helyek, számok keresése…",
    "Søg efter personer, organisationer, steder, numre…",
    "Personen, Organisationen, Orte, Nummern suchen…",
  ],
  "No match in the documents you may see.": [
    "Nincs találat az Ön számára látható dokumentumokban.",
    "Intet match i de dokumenter, du har adgang til.",
    "Kein Treffer in den Dokumenten, die Sie sehen dürfen.",
  ],
  "Search for a name to start.": [
    "A kezdéshez keressen egy névre.",
    "Søg efter et navn for at begynde.",
    "Suchen Sie nach einem Namen, um zu beginnen.",
  ],
  "Relationship analysis is not enabled on this AI Box.": [
    "A kapcsolatelemzés nincs bekapcsolva ezen az AI Boxon.",
    "Relationsanalyse er ikke aktiveret på denne AI Box.",
    "Die Beziehungsanalyse ist auf dieser AI Box nicht aktiviert.",
  ],
  "Access rules are being synchronised — try again shortly.": [
    "A hozzáférési szabályok szinkronizálása folyamatban — próbálja újra hamarosan.",
    "Adgangsreglerne synkroniseres — prøv igen om lidt.",
    "Die Zugriffsregeln werden synchronisiert — bitte gleich erneut versuchen.",
  ],
  "The relationship service did not answer.": [
    "A kapcsolatelemző szolgáltatás nem válaszolt.",
    "Relationstjenesten svarede ikke.",
    "Der Beziehungsdienst hat nicht geantwortet.",
  ],
  "No room is assigned to you on this AI Box. Ask the administrator to give you one.": [
    "Ezen az AI Boxon nincs szoba hozzád rendelve. Kérj egyet az adminisztrátortól.",
    "Der er ikke tildelt dig et rum på denne AI Box. Bed administratoren om et.",
    "Ihnen ist auf dieser AI Box kein Raum zugewiesen. Bitten Sie den Administrator um einen.",
  ],
  "The relationship service did not answer in time. It may still be working — try again shortly.": [
    "A kapcsolatelemző szolgáltatás nem válaszolt időben. Lehet, hogy még dolgozik — próbáld újra kicsit később.",
    "Relationstjenesten svarede ikke i tide. Den arbejder måske stadig — prøv igen om lidt.",
    "Der Beziehungsdienst hat nicht rechtzeitig geantwortet. Er arbeitet vielleicht noch — bitte gleich erneut versuchen.",
  ],
  "The relationship service did not find what was asked for.": [
    "A kapcsolatelemző szolgáltatás nem találta a kért elemet.",
    "Relationstjenesten fandt ikke det, der blev spurgt om.",
    "Der Beziehungsdienst hat das Angefragte nicht gefunden.",
  ],
  "The relationship service refused the request.": [
    "A kapcsolatelemző szolgáltatás elutasította a kérést.",
    "Relationstjenesten afviste anmodningen.",
    "Der Beziehungsdienst hat die Anfrage abgelehnt.",
  ],
  "Only graph administrators may do this.": [
    "Ezt csak gráf-adminisztrátor teheti meg.",
    "Kun grafadministratorer må gøre dette.",
    "Nur Graph-Administratoren dürfen dies tun.",
  ],
  "Only graph administrators can change the profile.": [
    "A profilt csak gráf-adminisztrátor módosíthatja.",
    "Kun grafadministratorer kan ændre profilen.",
    "Nur Graph-Administratoren können das Profil ändern.",
  ],
  "Direct relations": ["Közvetlen kapcsolatok", "Direkte relationer", "Direkte Beziehungen"],
  // ---- Proactive chat ----
  Watch: ["Figyelés", "Overvåg", "Beobachten"],
  Watching: ["Figyelve", "Overvåges", "Beobachtet"],
  "Stop watching": ["Figyelés vége", "Stop overvågning", "Nicht mehr beobachten"],
  "Watch: an empty chat tells what is new about it": [
    "Figyelés: egy új beszélgetés elején jelzi, mi változott vele kapcsolatban",
    "Overvåg: en tom samtale fortæller, hvad der er nyt om det",
    "Beobachten: ein leerer Chat zeigt, was es dazu Neues gibt",
  ],
  "The watchlist is full: stop watching something first.": [
    "A figyelőlista megtelt: előbb fejezd be valaminek a figyelését.",
    "Overvågningslisten er fuld: stop først med at overvåge noget.",
    "Die Beobachtungsliste ist voll: beenden Sie zuerst eine Beobachtung.",
  ],
  Watched: ["Figyelt", "Overvåget", "Beobachtet"],
  "With news": ["Változott", "Med nyt", "Mit Neuem"],
  "Nothing new": ["Nincs újdonság", "Intet nyt", "Nichts Neues"],
  "Ask about it": ["Kérdezz rá", "Spørg om det", "Danach fragen"],
  "Mark as seen": ["Láttam", "Markér som set", "Als gesehen markieren"],
  "Not visible in this scope now.": [
    "Ebben a hatókörben most nem látható.",
    "Ikke synlig i dette omfang nu.",
    "In diesem Bereich derzeit nicht sichtbar.",
  ],
  "Nothing new since you last saw it.": [
    "Nincs újdonság, amióta utoljára láttad.",
    "Intet nyt, siden du sidst så det.",
    "Nichts Neues, seit Sie es zuletzt gesehen haben.",
  ],
  "Earlier relations not visible now": [
    "Most nem látható korábbi kapcsolatok",
    "Tidligere relationer, der ikke er synlige nu",
    "Frühere, derzeit nicht sichtbare Beziehungen",
  ],
  "The watchlist could not be changed.": [
    "A figyelőlistát nem sikerült módosítani.",
    "Overvågningslisten kunne ikke ændres.",
    "Die Beobachtungsliste konnte nicht geändert werden.",
  ],
  "The watched entities could not be checked.": [
    "A figyelt elemeket nem sikerült ellenőrizni.",
    "De overvågede elementer kunne ikke kontrolleres.",
    "Die beobachteten Einträge konnten nicht geprüft werden.",
  ],
  Noticed: ["Észrevételek", "Bemærkninger", "Hinweise"],
  "Suggested next questions": [
    "Javasolt következő kérdések",
    "Foreslåede næste spørgsmål",
    "Vorgeschlagene nächste Fragen",
  ],
  Resume: ["Folytatás", "Genoptag", "Fortsetzen"],
  "Start with a typical question": [
    "Kezdj egy tipikus kérdéssel",
    "Start med et typisk spørgsmål",
    "Beginnen Sie mit einer typischen Frage",
  ],
  "Who is directly related to: ": [
    "Kikkel áll közvetlen kapcsolatban: ",
    "Hvem har direkte relation til: ",
    "Wer steht in direkter Beziehung zu: ",
  ],
  // E33: the general document questions, when the box cannot name its own.
  "Summarise a document": [
    "Dokumentum összefoglalása",
    "Opsummer et dokument",
    "Dokument zusammenfassen",
  ],
  "Summarise the main points of: ": [
    "Foglald össze a fő pontjait: ",
    "Opsummer hovedpunkterne i: ",
    "Was sind die wichtigsten Punkte von: ",
  ],
  "Deadlines and dates": ["Határidők és dátumok", "Frister og datoer", "Fristen und Termine"],
  "Which deadlines and dates appear in: ": [
    "Milyen határidők és dátumok szerepelnek ebben: ",
    "Hvilke frister og datoer står der i: ",
    "Welche Fristen und Termine stehen in: ",
  ],
  "Compare two documents": [
    "Két dokumentum összehasonlítása",
    "Sammenlign to dokumenter",
    "Zwei Dokumente vergleichen",
  ],
  "What are the differences between: ": [
    "Miben különböznek egymástól: ",
    "Hvad er forskellene mellem: ",
    "Was sind die Unterschiede zwischen: ",
  ],
  "Where a topic is covered": [
    "Hol esik szó egy témáról",
    "Hvor et emne omtales",
    "Wo ein Thema behandelt wird",
  ],
  "Which documents deal with: ": [
    "Mely dokumentumok foglalkoznak ezzel: ",
    "Hvilke dokumenter handler om: ",
    "Welche Dokumente behandeln: ",
  ],
  "Two steps": ["Két lépés", "To trin", "Zwei Schritte"],
  "Zoom in": ["Nagyítás", "Zoom ind", "Vergrößern"],
  "Zoom out": ["Kicsinyítés", "Zoom ud", "Verkleinern"],
  "Fit to view": ["Igazítás a nézethez", "Tilpas til visningen", "An Ansicht anpassen"],
  "Full screen": ["Teljes képernyő", "Fuld skærm", "Vollbild"],
  "Exit full screen": ["Kilépés a teljes képernyőből", "Afslut fuld skærm", "Vollbild beenden"],
  "3D view": ["3D nézet", "3D-visning", "3D-Ansicht"],
  "2D view": ["2D nézet", "2D-visning", "2D-Ansicht"],
  Rotate: ["Forgatás", "Rotér", "Drehen"],
  "Stop rotating": ["Forgatás leállítása", "Stop rotationen", "Drehung anhalten"],
  "Drag to rotate, scroll to zoom": [
    "Húzással forgatás, görgővel nagyítás",
    "Træk for at rotere, rul for at zoome",
    "Ziehen zum Drehen, Scrollen zum Zoomen",
  ],
  Legend: ["Jelmagyarázat", "Signaturforklaring", "Legende"],
  "Time filter": ["Időszűrő", "Tidsfilter", "Zeitfilter"],
  "Period start": ["Időszak kezdete", "Periodens start", "Beginn des Zeitraums"],
  "Period end": ["Időszak vége", "Periodens slutning", "Ende des Zeitraums"],
  "Include undated relations": [
    "Dátum nélküli kapcsolatok is",
    "Medtag relationer uden dato",
    "Undatierte Beziehungen einbeziehen",
  ],
  "Relations shown": ["Látható kapcsolatok", "Viste relationer", "Angezeigte Beziehungen"],
  "Directed relation": ["Irányított kapcsolat", "Rettet relation", "Gerichtete Beziehung"],
  "Mutual relation": ["Kölcsönös kapcsolat", "Gensidig relation", "Gegenseitige Beziehung"],
  "Mentioned together only": ["Csak együtt említve", "Kun nævnt sammen", "Nur gemeinsam erwähnt"],
  "Thicker line: several relations": [
    "Vastagabb vonal: több kapcsolat",
    "Tykkere linje: flere relationer",
    "Dickere Linie: mehrere Beziehungen",
  ],
  "Larger circle: mentioned more often": [
    "Nagyobb kör: gyakrabban említve",
    "Større cirkel: nævnt oftere",
    "Größerer Kreis: häufiger erwähnt",
  ],
  "Exported by": ["Exportálta", "Eksporteret af", "Exportiert von"],
  "ViVeSec AI Box relationship view. The export is in the query log.": [
    "ViVeSec AI Box kapcsolati nézet. Az export szerepel a lekérdezésnaplóban.",
    "ViVeSec AI Box relationsvisning. Eksporten står i forespørgselsloggen.",
    "ViVeSec AI Box Beziehungsansicht. Der Export steht im Abfrageprotokoll.",
  ],
  "Find in the picture": ["Keresés az ábrán", "Find i billedet", "Im Bild suchen"],
  "Release pinned nodes": [
    "Rögzítések feloldása",
    "Frigør fastgjorte knuder",
    "Fixierte Knoten lösen",
  ],
  "Save the picture": ["Ábra mentése", "Gem billedet", "Bild speichern"],
  "The picture carries your name and the case reference, and the export is logged.": [
    "Az ábrán szerepel a neved és az ügyszám, az exportot a rendszer naplózza.",
    "Billedet bærer dit navn og sagsnummeret, og eksporten logges.",
    "Das Bild trägt Ihren Namen und das Aktenzeichen, und der Export wird protokolliert.",
  ],
  "Click a row to hide or show it.": [
    "Egy sorra kattintva elrejtheted vagy megjelenítheted.",
    "Klik på en række for at skjule eller vise den.",
    "Klicken Sie auf eine Zeile, um sie aus- oder einzublenden.",
  ],
  "From a register (structured data)": [
    "Nyilvántartásból (strukturált adat)",
    "Fra et register (strukturerede data)",
    "Aus einem Register (strukturierte Daten)",
  ],
  "From the text of a document": [
    "Dokumentum szövegéből",
    "Fra teksten i et dokument",
    "Aus dem Text eines Dokuments",
  ],
  "Informant data (protected)": [
    "Informátoradat (védett)",
    "Informantdata (beskyttet)",
    "Informantendaten (geschützt)",
  ],
  "Group: click to show them one by one": [
    "Csoport: kattintásra egyenként megjelennek",
    "Gruppe: klik for at vise dem enkeltvis",
    "Gruppe: Klicken, um sie einzeln anzuzeigen",
  ],
  "Click to show them one by one": [
    "Kattints, hogy egyenként megjelenjenek",
    "Klik for at vise dem enkeltvis",
    "Klicken, um sie einzeln anzuzeigen",
  ],
  "Double-click adds a node's relations; Shift+click picks two nodes; drag pins a node.": [
    "Dupla kattintás: a csomópont kapcsolatai hozzáadódnak; Shift+kattintás: két csomópont kijelölése; húzás: rögzítés.",
    "Dobbeltklik tilføjer en knudes relationer; Shift+klik vælger to knuder; træk fastgør en knude.",
    "Doppelklick fügt die Beziehungen eines Knotens hinzu; Umschalt+Klick wählt zwei Knoten; Ziehen fixiert einen Knoten.",
  ],
  Pause: ["Szünet", "Pause", "Pause"],
  "Play the period": ["Az időszak lejátszása", "Afspil perioden", "Zeitraum abspielen"],
  "Back to the previous picture": [
    "Vissza az előző ábrához",
    "Tilbage til det forrige billede",
    "Zurück zum vorherigen Bild",
  ],
  Picked: ["Kijelölve", "Valgt", "Ausgewählt"],
  "Shortest path": ["Legrövidebb út", "Korteste vej", "Kürzester Weg"],
  "Common relations": ["Közös kapcsolatok", "Fælles relationer", "Gemeinsame Beziehungen"],
  "Clear the selection": ["Kijelölés törlése", "Ryd markeringen", "Auswahl aufheben"],
  "No common relations in the picture.": [
    "Az ábrán nincs közös kapcsolatuk.",
    "Ingen fælles relationer i billedet.",
    "Keine gemeinsamen Beziehungen im Bild.",
  ],
  "The picture would be too large: it now shows only this neighbourhood.": [
    "Az ábra túl nagy lenne: most csak ennek a csomópontnak a környezete látszik.",
    "Billedet ville blive for stort: det viser nu kun dette nabolag.",
    "Das Bild würde zu groß: Es zeigt jetzt nur diese Umgebung.",
  ],
  "Add its relations to the picture": [
    "Kapcsolatai hozzáadása az ábrához",
    "Tilføj dens relationer til billedet",
    "Ihre Beziehungen zum Bild hinzufügen",
  ],
  "Click a node to focus it, double-click to add its relations, a line to see its evidence.": [
    "Kattints egy csomópontra a kiválasztáshoz, duplán a kapcsolatai hozzáadásához, egy vonalra a bizonyítékokhoz.",
    "Klik på en knude for at fokusere, dobbeltklik for at tilføje dens relationer, klik på en linje for at se beviserne.",
    "Klicken Sie auf einen Knoten, um ihn auszuwählen, doppelt, um seine Beziehungen hinzuzufügen, auf eine Linie für die Belege.",
  ],
  "Connection to…": ["Kapcsolat ehhez…", "Forbindelse til…", "Verbindung zu…"],
  "Find the shortest chain of relations to another entity": [
    "A legrövidebb kapcsolati lánc keresése egy másik entitáshoz",
    "Find den korteste kæde af relationer til en anden enhed",
    "Kürzeste Beziehungskette zu einer anderen Entität finden",
  ],
  "No connection found within 6 steps.": [
    "6 lépésen belül nincs kapcsolat.",
    "Ingen forbindelse inden for 6 trin.",
    "Keine Verbindung innerhalb von 6 Schritten.",
  ],
  "Showing the first 2000 entities.": [
    "Az első 2000 entitás látható.",
    "Viser de første 2000 enheder.",
    "Die ersten 2000 Entitäten werden angezeigt.",
  ],
  // ---- E26f: WebGL relationship picture ----
  "Loading the picture…": ["A kép betöltése…", "Indlæser billedet…", "Bild wird geladen…"],
  "Loading the evidence…": [
    "A bizonyítékok betöltése…",
    "Indlæser beviserne…",
    "Belege werden geladen…",
  ],
  "Drag to move, scroll to zoom": [
    "Húzással mozgatás, görgővel nagyítás",
    "Træk for at flytte, rul for at zoome",
    "Ziehen zum Verschieben, Scrollen zum Zoomen",
  ],
  "Graphics acceleration (WebGL) is not available here: the simplified view is shown.": [
    "A grafikus gyorsítás (WebGL) itt nem érhető el, ezért az egyszerűsített nézet látható.",
    "Grafikacceleration (WebGL) er ikke tilgængelig her: den forenklede visning vises.",
    "Grafikbeschleunigung (WebGL) ist hier nicht verfügbar: Die vereinfachte Ansicht wird angezeigt.",
  ],
  Dossier: ["Dosszié", "Dossier", "Dossier"],
  // ---- E26b: investigation table export (BV 1.5 / 2.5) ----
  "Export to Excel": ["Exportálás Excelbe", "Eksportér til Excel", "Nach Excel exportieren"],
  "Save table to drive": [
    "Tábla mentése a meghajtóra",
    "Gem tabellen på drevet",
    "Tabelle auf Laufwerk speichern",
  ],
  "Saves the investigation table as an XLSX file on the drive": [
    "A vizsgálati táblát XLSX-fájlként menti a meghajtóra",
    "Gemmer undersøgelsestabellen som XLSX-fil på drevet",
    "Speichert die Untersuchungstabelle als XLSX-Datei auf dem Laufwerk",
  ],
  "Downloaded {name}.": ["Letöltve: {name}.", "Downloadet: {name}.", "Heruntergeladen: {name}."],
  "The investigation table as a spreadsheet, rebuilt from the documents you may see now": [
    "A vizsgálati tábla táblázatként, az Ön számára most látható dokumentumokból újra összeállítva",
    "Undersøgelsestabellen som regneark, genopbygget ud fra de dokumenter, du har adgang til nu",
    "Die Untersuchungstabelle als Tabellenblatt, neu erstellt aus den Dokumenten, die Sie jetzt sehen dürfen",
  ],
  "The table was rebuilt from the documents you may see now, so it differs from the answer.": [
    "A tábla az Ön számára most látható dokumentumokból készült újra, ezért eltér a választól.",
    "Tabellen er genopbygget ud fra de dokumenter, du har adgang til nu, og afviger derfor fra svaret.",
    "Die Tabelle wurde aus den Dokumenten neu erstellt, die Sie jetzt sehen dürfen, und weicht daher von der Antwort ab.",
  ],
  Rows: ["Sorok", "Rækker", "Zeilen"],
  "The drives of this answer are no longer available to you.": [
    "A válasz meghajtói már nem érhetők el az Ön számára.",
    "Drevene i dette svar er ikke længere tilgængelige for dig.",
    "Die Laufwerke dieser Antwort stehen Ihnen nicht mehr zur Verfügung.",
  ],
  "Nothing of this investigation is visible to you now.": [
    "Ebből a vizsgálatból most semmi sem látható az Ön számára.",
    "Intet af denne undersøgelse er synligt for dig nu.",
    "Von dieser Untersuchung ist für Sie jetzt nichts sichtbar.",
  ],
  "The starting point fits several entries; ask again with a more exact name.": [
    "A kiindulópont több szereplőre is illik; kérdezzen újra pontosabb névvel.",
    "Udgangspunktet passer på flere poster; spørg igen med et mere præcist navn.",
    "Der Ausgangspunkt passt auf mehrere Einträge; fragen Sie erneut mit einem genaueren Namen.",
  ],
  "The spreadsheet could not be made.": [
    "A táblázat nem készült el.",
    "Regnearket kunne ikke laves.",
    "Die Tabelle konnte nicht erstellt werden.",
  ],
  // ---- E26b: investigation subgraph (BV 1.3 / 2.3) ----
  "Open as graph": ["Megnyitás ábrán", "Åbn som graf", "Als Grafik öffnen"],
  "The people of the investigation and their links as a graph, rebuilt from the documents you may see now":
    [
      "A vizsgálat személyei és kapcsolataik ábrán, az Ön számára most látható dokumentumokból újra összeállítva",
      "Undersøgelsens personer og deres forbindelser som graf, genopbygget ud fra de dokumenter, du har adgang til nu",
      "Die Personen der Untersuchung und ihre Verbindungen als Grafik, neu erstellt aus den Dokumenten, die Sie jetzt sehen dürfen",
    ],
  "The graph could not be opened.": [
    "Az ábra nem nyitható meg.",
    "Grafen kunne ikke åbnes.",
    "Die Grafik konnte nicht geöffnet werden.",
  ],
  "Summary per person": [
    "Összefoglaló személyenként",
    "Opsummering pr. person",
    "Zusammenfassung je Person",
  ],
  "A short, cited summary of what the documents say about each person, made in the background from the documents you may see":
    [
      "Rövid, hivatkozott összefoglaló arról, amit az iratok az egyes személyekről tartalmaznak; háttérfeladatként, az Ön számára látható dokumentumokból",
      "En kort opsummering med kildehenvisninger af, hvad dokumenterne siger om hver person, lavet i baggrunden ud fra de dokumenter, du har adgang til",
      "Eine kurze Zusammenfassung mit Quellenangaben dazu, was die Dokumente über jede Person enthalten, im Hintergrund aus den Dokumenten erstellt, die Sie sehen dürfen",
    ],
  "Summaries started as a background task.": [
    "Az összefoglaló háttérfeladatként elindult.",
    "Opsummeringerne er startet som baggrundsopgave.",
    "Die Zusammenfassungen wurden als Hintergrundaufgabe gestartet.",
  ],
  "Show the task list": ["A feladatlista megnyitása", "Vis opgavelisten", "Aufgabenliste anzeigen"],
  "Summaries are made for the first people of the table only.": [
    "Összefoglaló csak a táblázat első személyeiről készül.",
    "Der laves kun opsummeringer for tabellens første personer.",
    "Zusammenfassungen werden nur für die ersten Personen der Tabelle erstellt.",
  ],
  "Too many background tasks are waiting; try again later.": [
    "Túl sok háttérfeladat várakozik; próbálja újra később.",
    "For mange baggrundsopgaver venter; prøv igen senere.",
    "Zu viele Hintergrundaufgaben warten; versuchen Sie es später erneut.",
  ],
  "The summaries could not be started.": [
    "Az összefoglaló nem indítható el.",
    "Opsummeringerne kunne ikke startes.",
    "Die Zusammenfassungen konnten nicht gestartet werden.",
  ],
  "Rebuilding the investigation…": [
    "A vizsgálat újraépítése…",
    "Genopbygger undersøgelsen…",
    "Die Untersuchung wird neu erstellt…",
  ],
  "Reading about person": ["Személy olvasása", "Læser om person", "Lese zu Person"],
  Investigation: ["Vizsgálat", "Undersøgelse", "Untersuchung"],
  "Starting point": ["Kiindulópont", "Udgangspunkt", "Ausgangspunkt"],
  "Level 1": ["1. szint", "Niveau 1", "Ebene 1"],
  "Level 2": ["2. szint", "Niveau 2", "Ebene 2"],
  "Level 3": ["3. szint", "Niveau 3", "Ebene 3"],
  "Level 4": ["4. szint", "Niveau 4", "Ebene 4"],
  "Path of the link": ["Kapcsolódás útja", "Forbindelsesvej", "Verbindungsweg"],
  "Also through": ["További szál", "Også gennem", "Auch über"],
  "Back to the investigation": [
    "Vissza a vizsgálathoz",
    "Tilbage til undersøgelsen",
    "Zurück zur Untersuchung",
  ],
  "The investigation was cut; more people may exist.": [
    "A vizsgálat csonkolva van; további személyek is lehetnek.",
    "Undersøgelsen er afkortet; der kan være flere personer.",
    "Die Untersuchung wurde gekürzt; es kann weitere Personen geben.",
  ],
  "The drive is not writable from here — use the download instead.": [
    "Innen nem írható a meghajtó — használja a letöltést.",
    "Drevet kan ikke skrives herfra — brug download i stedet.",
    "Das Laufwerk ist von hier nicht beschreibbar — bitte stattdessen herunterladen.",
  ],
  Back: ["Vissza", "Tilbage", "Zurück"],
  Evidence: ["Bizonyíték", "Dokumentation", "Belege"],
  page: ["oldal", "side", "Seite"],
  results: ["találat", "resultater", "Treffer"],
  documents: ["dokumentum", "dokumenter", "Dokumente"],
  mentions: ["említés", "omtaler", "Erwähnungen"],
  "Also known as": ["Más néven", "Også kendt som", "Auch bekannt als"],
  Attributes: ["Tulajdonságok", "Egenskaber", "Merkmale"],
  Relations: ["Kapcsolatok", "Relationer", "Beziehungen"],
  Timeline: ["Idővonal", "Tidslinje", "Zeitleiste"],
  "No dated relations.": [
    "Nincs dátummal ellátott kapcsolat.",
    "Ingen daterede relationer.",
    "Keine datierten Beziehungen.",
  ],
  Person: ["Személy", "Person", "Person"],
  Organisation: ["Szervezet", "Organisation", "Organisation"],
  Place: ["Hely", "Sted", "Ort"],
  Identifier: ["Azonosító", "Identifikator", "Kennung"],
  Event: ["Esemény", "Begivenhed", "Ereignis"],
  Object: ["Tárgy", "Genstand", "Objekt"],
  birth_date: ["Születési dátum", "Fødselsdato", "Geburtsdatum"],
  birth_place: ["Születési hely", "Fødested", "Geburtsort"],
  mother_name: ["Anyja neve", "Moders navn", "Name der Mutter"],
  id_number: ["Azonosító szám", "ID-nummer", "Ausweisnummer"],
  registry_number: ["Nyilvántartási szám", "Registreringsnummer", "Registernummer"],
  "Also pairs of different roles": [
    "Eltérő szerepű párok is",
    "Også par med forskellige roller",
    "Auch Paare mit unterschiedlichen Rollen",
  ],
  "Two people of the same name in different roles are taken as two people unless more than the name links them.":
    [
      "Két azonos nevű, de eltérő szerepű személy két külön személynek számít, hacsak a néven kívül más is össze nem köti őket.",
      "To personer med samme navn i forskellige roller regnes som to personer, medmindre mere end navnet forbinder dem.",
      "Zwei Personen gleichen Namens in unterschiedlichen Rollen gelten als zwei Personen, sofern sie nicht mehr als der Name verbindet.",
    ],
  "Record 1": ["1. rekord", "Post 1", "Datensatz 1"],
  "Record 2": ["2. rekord", "Post 2", "Datensatz 2"],
  Matches: ["Egyezik", "Stemmer overens", "Stimmt überein"],
  Conflicts: ["Ütközik", "Er i modstrid", "Widerspricht sich"],
  Differs: ["Eltér", "Afviger", "Weicht ab"],
  "Only in record 1": ["Csak az 1. rekordban", "Kun i post 1", "Nur in Datensatz 1"],
  "Only in record 2": ["Csak a 2. rekordban", "Kun i post 2", "Nur in Datensatz 2"],
  "Phones, documents, addresses": [
    "Telefonok, okmányok, címek",
    "Telefoner, dokumenter, adresser",
    "Telefone, Ausweise, Anschriften",
  ],
  "Neither record states a birth date, a mother's name or an identifier.": [
    "Egyik rekord sem tartalmaz születési dátumot, anyja nevét vagy azonosítót.",
    "Ingen af posterne angiver fødselsdato, moders navn eller en identifikator.",
    "Keiner der Datensätze nennt ein Geburtsdatum, den Namen der Mutter oder eine Kennung.",
  ],
  "No role given": ["Szerep nincs megadva", "Ingen rolle angivet", "Keine Rolle angegeben"],
  relations: ["kapcsolat", "relationer", "Beziehungen"],
  "Open both in the graph": [
    "Mindkettő megnyitása a gráfban",
    "Åbn begge i grafen",
    "Beide im Graphen öffnen",
  ],
  "Possible same person": [
    "Lehetséges azonos személy",
    "Muligvis samme person",
    "Möglicherweise dieselbe Person",
  ],
  Merge: ["Összevonás", "Flet", "Zusammenführen"],
  "Keep apart": ["Külön tartás", "Hold adskilt", "Getrennt halten"],
  "Merged.": ["Összevonva.", "Flettet.", "Zusammengeführt."],
  "Kept apart.": ["Külön tartva.", "Holdt adskilt.", "Getrennt gehalten."],
  "Nothing to review in your scope.": [
    "Az Ön hatókörében nincs felülvizsgálandó pár.",
    "Der er intet at gennemgå i dit område.",
    "In Ihrem Bereich gibt es nichts zu prüfen.",
  ],
  "Open pairs": ["Nyitott párok", "Åbne par", "Offene Paare"],
  Decisions: ["Döntések", "Beslutninger", "Entscheidungen"],
  "Filter by name…": ["Szűrés névre…", "Filtrér efter navn…", "Nach Namen filtern…"],
  "All reasons": ["Minden ok", "Alle årsager", "Alle Gründe"],
  "Select all shown": [
    "A látható mind kijelölése",
    "Vælg alle viste",
    "Alle angezeigten auswählen",
  ],
  Selected: ["Kijelölve", "Valgt", "Ausgewählt"],
  Select: ["Kijelölés", "Vælg", "Auswählen"],
  "Merge the selected pairs?": [
    "Összevonja a kijelölt párokat?",
    "Flet de valgte par?",
    "Die ausgewählten Paare zusammenführen?",
  ],
  "Keep the selected pairs apart?": [
    "Külön tartja a kijelölt párokat?",
    "Holde de valgte par adskilt?",
    "Die ausgewählten Paare getrennt halten?",
  ],
  Confirm: ["Megerősítés", "Bekræft", "Bestätigen"],
  Decided: ["Eldöntve", "Besluttet", "Entschieden"],
  Skipped: ["Kihagyva", "Sprunget over", "Übersprungen"],
  "No pair matches the filter.": [
    "Egy pár sem felel meg a szűrésnek.",
    "Ingen par matcher filteret.",
    "Kein Paar entspricht dem Filter.",
  ],
  "Load more": ["Továbbiak betöltése", "Indlæs flere", "Mehr laden"],
  Undo: ["Visszavonás", "Fortryd", "Rückgängig"],
  "Undone — the pair is open for review again.": [
    "Visszavonva — a pár újra felülvizsgálatra vár.",
    "Fortrudt — parret afventer gennemgang igen.",
    "Rückgängig gemacht — das Paar wartet wieder auf Prüfung.",
  ],
  "Cannot be undone": ["Nem vonható vissza", "Kan ikke fortrydes", "Nicht rückgängig zu machen"],
  "No decisions in your scope yet.": [
    "Az Ön hatókörében még nincs döntés.",
    "Der er endnu ingen beslutninger i dit område.",
    "In Ihrem Bereich gibt es noch keine Entscheidungen.",
  ],
  "same name": ["azonos név", "samme navn", "gleicher Name"],
  "near-identical name": ["majdnem azonos név", "næsten identisk navn", "fast identischer Name"],
  "same family name and initial": [
    "azonos vezetéknév és kezdőbetű",
    "samme efternavn og forbogstav",
    "gleicher Nachname und Initiale",
  ],
  "birth date": ["születési dátum", "fødselsdato", "Geburtsdatum"],
  "mother's name": ["anyja neve", "moders navn", "Name der Mutter"],
  "same id_card": ["azonos személyi igazolvány", "samme ID-kort", "gleicher Ausweis"],
  "different name": ["eltérő név", "andet navn", "anderer Name"],
  Refresh: ["Frissítés", "Opdater", "Aktualisieren"],
  "Processing now": ["Feldolgozás alatt", "Behandles nu", "Wird verarbeitet"],
  "Recently processed": ["Nemrég feldolgozva", "Senest behandlet", "Zuletzt verarbeitet"],
  "Waiting to be handed over": ["Átadásra vár", "Venter på overdragelse", "Wartet auf Übergabe"],
  "The AI Box is answering a question; extraction waits.": [
    "Az AI Box éppen kérdésre válaszol; a kinyerés addig vár.",
    "AI Boxen besvarer et spørgsmål; udtrækningen venter.",
    "Die AI Box beantwortet gerade eine Frage; die Extraktion wartet.",
  ],
  Partial: ["Részleges", "Delvis", "Teilweise"],
  "Scanned, no OCR": ["Szkennelt, OCR nélkül", "Scannet, uden OCR", "Gescannt, ohne OCR"],
  Unsupported: ["Nem támogatott", "Ikke understøttet", "Nicht unterstützt"],
  Empty: ["Üres", "Tom", "Leer"],
  Version: ["Verzió", "Version", "Version"],
  "Entity kinds": ["Entitásfajták", "Enhedstyper", "Entitätsarten"],
  "Relation types": ["Kapcsolattípusok", "Relationstyper", "Beziehungstypen"],
  "Save as new version": [
    "Mentés új verzióként",
    "Gem som ny version",
    "Als neue Version speichern",
  ],
  "Invalid JSON.": ["Érvénytelen JSON.", "Ugyldig JSON.", "Ungültiges JSON."],
  "Document processing for relationships is not enabled on this AI Box.": [
    "A kapcsolatelemzéshez szükséges dokumentumfeldolgozás nincs bekapcsolva ezen az AI Boxon.",
    "Dokumentbehandling til relationsanalyse er ikke aktiveret på denne AI Box.",
    "Die Dokumentverarbeitung für die Beziehungsanalyse ist auf dieser AI Box nicht aktiviert.",
  ],
  // ---- Standalone login gate (E27 S4) ----
  "Sign in to the AI Box": [
    "Bejelentkezés az AI Boxba",
    "Log ind på AI Boxen",
    "Bei der AI Box anmelden",
  ],
  "Sign in": ["Bejelentkezés", "Log ind", "Anmelden"],
  "Signing in…": ["Bejelentkezés…", "Logger ind…", "Anmeldung läuft…"],
  Username: ["Felhasználónév", "Brugernavn", "Benutzername"],
  Password: ["Jelszó", "Adgangskode", "Passwort"],
  Language: ["Nyelv", "Sprog", "Sprache"],
  Settings: ["Beállítások", "Indstillinger", "Einstellungen"],
  Theme: ["Téma", "Tema", "Farbschema"],
  Dark: ["Sötét", "Mørk", "Dunkel"],
  Light: ["Világos", "Lys", "Hell"],
  System: ["Rendszer", "System", "System"],
  "Two-step verification": [
    "Kétlépcsős azonosítás",
    "Totrinsbekræftelse",
    "Zwei-Schritt-Verifizierung",
  ],
  "Enter the 6-digit code from your authenticator app.": [
    "Írja be a hitelesítő alkalmazás 6 számjegyű kódját.",
    "Indtast den 6-cifrede kode fra din godkendelsesapp.",
    "Geben Sie den 6-stelligen Code aus Ihrer Authentifizierungs-App ein.",
  ],
  "Verification code": ["Ellenőrző kód", "Bekræftelseskode", "Bestätigungscode"],
  Verify: ["Ellenőrzés", "Bekræft", "Bestätigen"],
  "Checking…": ["Ellenőrzés…", "Kontrollerer…", "Wird geprüft…"],
  "Start over": ["Újrakezdés", "Start forfra", "Neu beginnen"],
  "Set up two-step verification": [
    "Kétlépcsős azonosítás beállítása",
    "Opsæt totrinsbekræftelse",
    "Zwei-Schritt-Verifizierung einrichten",
  ],
  "1. Install an authenticator app on your phone (for example Microsoft Authenticator, Google Authenticator or FreeOTP).":
    [
      "1. Telepítsen egy hitelesítő alkalmazást a telefonjára (például Microsoft Authenticator, Google Authenticator vagy FreeOTP).",
      "1. Installer en godkendelsesapp på din telefon (for eksempel Microsoft Authenticator, Google Authenticator eller FreeOTP).",
      "1. Installieren Sie eine Authentifizierungs-App auf Ihrem Telefon (zum Beispiel Microsoft Authenticator, Google Authenticator oder FreeOTP).",
    ],
  "2. Scan this QR code with the app.": [
    "2. Olvassa be ezt a QR-kódot az alkalmazással.",
    "2. Scan denne QR-kode med appen.",
    "2. Scannen Sie diesen QR-Code mit der App.",
  ],
  "Can't scan? Enter this key in the app:": [
    "Nem tudja beolvasni? Adja meg ezt a kulcsot az alkalmazásban:",
    "Kan du ikke scanne? Indtast denne nøgle i appen:",
    "Scannen nicht möglich? Geben Sie diesen Schlüssel in der App ein:",
  ],
  "3. Enter the 6-digit code the app shows.": [
    "3. Írja be az alkalmazás által mutatott 6 számjegyű kódot.",
    "3. Indtast den 6-cifrede kode, som appen viser.",
    "3. Geben Sie den 6-stelligen Code ein, den die App anzeigt.",
  ],
  Account: ["Fiók", "Konto", "Konto"],
  Issuer: ["Kiállító", "Udsteder", "Aussteller"],
  "Finish setup": ["Beállítás befejezése", "Afslut opsætning", "Einrichtung abschließen"],
  "QR code for the authenticator app": [
    "QR-kód a hitelesítő alkalmazáshoz",
    "QR-kode til godkendelsesappen",
    "QR-Code für die Authentifizierungs-App",
  ],
  "Change password": ["Jelszócsere", "Skift adgangskode", "Passwort ändern"],
  "Current password": ["Jelenlegi jelszó", "Nuværende adgangskode", "Aktuelles Passwort"],
  "New password": ["Új jelszó", "Ny adgangskode", "Neues Passwort"],
  "Repeat the new password": [
    "Új jelszó még egyszer",
    "Gentag den nye adgangskode",
    "Neues Passwort wiederholen",
  ],
  "Your password is temporary. Choose a new one to continue.": [
    "Az Ön jelszava ideiglenes. A folytatáshoz válasszon újat.",
    "Din adgangskode er midlertidig. Vælg en ny for at fortsætte.",
    "Ihr Passwort ist vorläufig. Wählen Sie ein neues, um fortzufahren.",
  ],
  "At least {n} characters, and not your username.": [
    "Legalább {n} karakter, és nem lehet azonos a felhasználónévvel.",
    "Mindst {n} tegn, og ikke dit brugernavn.",
    "Mindestens {n} Zeichen und nicht Ihr Benutzername.",
  ],
  "Save new password": ["Új jelszó mentése", "Gem ny adgangskode", "Neues Passwort speichern"],
  "Password changed. Your other sessions were signed out.": [
    "A jelszó megváltozott. A többi munkamenetét kijelentkeztettük.",
    "Adgangskoden er ændret. Dine andre sessioner er logget ud.",
    "Passwort geändert. Ihre anderen Sitzungen wurden abgemeldet.",
  ],
  "Back to the workspace": [
    "Vissza a munkaterületre",
    "Tilbage til arbejdsområdet",
    "Zurück zum Arbeitsbereich",
  ],
  "Sign out": ["Kijelentkezés", "Log ud", "Abmelden"],
  "Switch app": ["Alkalmazás váltása", "Skift app", "App wechseln"],
  "Opening {app}…": ["{app} megnyitása…", "Åbner {app}…", "{app} wird geöffnet…"],
  "The two new passwords do not match.": [
    "A két új jelszó nem egyezik.",
    "De to nye adgangskoder er ikke ens.",
    "Die beiden neuen Passwörter stimmen nicht überein.",
  ],
  "Wrong username or password.": [
    "Hibás felhasználónév vagy jelszó.",
    "Forkert brugernavn eller adgangskode.",
    "Falscher Benutzername oder falsches Passwort.",
  ],
  "The code is not correct. Check the time on your phone and try the next code.": [
    "A kód nem megfelelő. Ellenőrizze a telefon óráját, és próbálja a következő kódot.",
    "Koden er ikke korrekt. Kontrollér tiden på din telefon, og prøv den næste kode.",
    "Der Code ist nicht korrekt. Prüfen Sie die Uhrzeit Ihres Telefons und versuchen Sie den nächsten Code.",
  ],
  "The sign-in took too long. Please start again.": [
    "A bejelentkezés túl sokáig tartott. Kezdje újra.",
    "Login tog for lang tid. Start venligst forfra.",
    "Die Anmeldung hat zu lange gedauert. Bitte beginnen Sie erneut.",
  ],
  "Too many failed attempts: the account is locked for a while. Contact the administrator if this persists.":
    [
      "Túl sok sikertelen próbálkozás: a fiók egy ideig zárolva van. Ha ez nem múlik el, forduljon a rendszergazdához.",
      "For mange mislykkede forsøg: kontoen er låst i et stykke tid. Kontakt administratoren, hvis det fortsætter.",
      "Zu viele Fehlversuche: Das Konto ist vorübergehend gesperrt. Wenden Sie sich an den Administrator, wenn das anhält.",
    ],
  "Too many failed attempts from this computer. Wait a few minutes and try again.": [
    "Túl sok sikertelen próbálkozás erről a gépről. Várjon néhány percet, és próbálja újra.",
    "For mange mislykkede forsøg fra denne computer. Vent et par minutter, og prøv igen.",
    "Zu viele Fehlversuche von diesem Computer. Warten Sie einige Minuten und versuchen Sie es erneut.",
  ],
  "The sign-in service is not available. Try again in a minute.": [
    "A bejelentkezési szolgáltatás nem érhető el. Próbálja újra egy perc múlva.",
    "Login-tjenesten er ikke tilgængelig. Prøv igen om et minut.",
    "Der Anmeldedienst ist nicht verfügbar. Versuchen Sie es in einer Minute erneut.",
  ],
  "The company directory (Active Directory) cannot be reached. Try again later or contact the administrator.":
    [
      "A vállalati címtár (Active Directory) nem érhető el. Próbálja újra később, vagy forduljon a rendszergazdához.",
      "Virksomhedens katalog (Active Directory) kan ikke nås. Prøv igen senere, eller kontakt administratoren.",
      "Das Unternehmensverzeichnis (Active Directory) ist nicht erreichbar. Versuchen Sie es später erneut oder wenden Sie sich an den Administrator.",
    ],
  "Your password is managed in the company directory (Active Directory). Change it on your Windows computer.":
    [
      "A jelszavát a vállalati címtár (Active Directory) kezeli. A Windows-os számítógépén módosíthatja.",
      "Din adgangskode administreres i virksomhedens katalog (Active Directory). Skift den på din Windows-computer.",
      "Ihr Passwort wird im Unternehmensverzeichnis (Active Directory) verwaltet. Ändern Sie es an Ihrem Windows-Computer.",
    ],
  "The page has expired. Reload it and try again.": [
    "Az oldal elavult. Töltse be újra, és próbálja ismét.",
    "Siden er udløbet. Genindlæs den, og prøv igen.",
    "Die Seite ist abgelaufen. Laden Sie sie neu und versuchen Sie es erneut.",
  ],
  "The current password is not correct.": [
    "A jelenlegi jelszó nem megfelelő.",
    "Den nuværende adgangskode er ikke korrekt.",
    "Das aktuelle Passwort ist nicht korrekt.",
  ],
  "The new password is too short.": [
    "Az új jelszó túl rövid.",
    "Den nye adgangskode er for kort.",
    "Das neue Passwort ist zu kurz.",
  ],
  "The new password is too long.": [
    "Az új jelszó túl hosszú.",
    "Den nye adgangskode er for lang.",
    "Das neue Passwort ist zu lang.",
  ],
  "The new password contains characters that are not allowed.": [
    "Az új jelszó nem engedélyezett karaktert tartalmaz.",
    "Den nye adgangskode indeholder tegn, der ikke er tilladt.",
    "Das neue Passwort enthält nicht zulässige Zeichen.",
  ],
  "The new password must differ from the username.": [
    "Az új jelszó nem egyezhet a felhasználónévvel.",
    "Den nye adgangskode skal være forskellig fra brugernavnet.",
    "Das neue Passwort muss sich vom Benutzernamen unterscheiden.",
  ],
  "The new password is too simple: use more different characters.": [
    "Az új jelszó túl egyszerű: használjon több különböző karaktert.",
    "Den nye adgangskode er for enkel: brug flere forskellige tegn.",
    "Das neue Passwort ist zu einfach: Verwenden Sie mehr unterschiedliche Zeichen.",
  ],
  "The new password must differ from the current one.": [
    "Az új jelszó nem egyezhet a jelenlegivel.",
    "Den nye adgangskode skal være forskellig fra den nuværende.",
    "Das neue Passwort muss sich vom aktuellen unterscheiden.",
  ],
  "Sign-in failed. Please try again.": [
    "A bejelentkezés nem sikerült. Próbálja újra.",
    "Login mislykkedes. Prøv igen.",
    "Die Anmeldung ist fehlgeschlagen. Bitte versuchen Sie es erneut.",
  ],
  "No rooms are assigned to you yet. Ask the administrator for access.": [
    "Még nincs Önhöz rendelt szoba. Kérjen hozzáférést a rendszergazdától.",
    "Der er endnu ikke tildelt dig nogen rum. Bed administratoren om adgang.",
    "Ihnen sind noch keine Räume zugewiesen. Bitten Sie den Administrator um Zugriff.",
  ],
  // ---- Standalone file store (E27 S5) ----
  Documents: ["Dokumentumok", "Dokumenter", "Dokumente"],
  Room: ["Szoba", "Rum", "Raum"],
  Name: ["Név", "Navn", "Name"],
  Size: ["Méret", "Størrelse", "Größe"],
  "Date modified": ["Módosítva", "Ændret", "Geändert am"],
  State: ["Állapot", "Status", "Status"],
  "New folder": ["Új mappa", "Ny mappe", "Neuer Ordner"],
  "Folder name": ["Mappa neve", "Mappenavn", "Ordnername"],
  Create: ["Létrehozás", "Opret", "Erstellen"],
  "Upload files": ["Fájlok feltöltése", "Upload filer", "Dateien hochladen"],
  "Upload folder": ["Mappa feltöltése", "Upload mappe", "Ordner hochladen"],
  Uploads: ["Feltöltések", "Uploads", "Uploads"],
  Replace: ["Csere", "Erstat", "Ersetzen"],
  "Skip them": ["Kihagyás", "Spring dem over", "Überspringen"],
  "Remove from the list": ["Eltávolítás a listáról", "Fjern fra listen", "Aus der Liste entfernen"],
  Searchable: ["Kereshető", "Søgbar", "Durchsuchbar"],
  "Not searchable yet": ["Még nem kereshető", "Endnu ikke søgbar", "Noch nicht durchsuchbar"],
  "Saved by the box, not a source": [
    "A doboz mentése, nem forrás",
    "Gemt af boksen, ikke en kilde",
    "Von der Box gespeichert, keine Quelle",
  ],
  "Indexed only, original not on the box": [
    "Csak indexelve, az eredeti nincs a boxon",
    "Kun indekseret, originalen er ikke på boksen",
    "Nur indexiert, das Original ist nicht auf der Box",
  ],
  "Virus-scanned uploads": [
    "Vírusellenőrzött feltöltés",
    "Virusscannede uploads",
    "Virengeprüfte Uploads",
  ],
  "Drop files to upload them here": [
    "Ide húzva a fájlok feltöltődnek",
    "Slip filer her for at uploade dem",
    "Dateien hier ablegen, um sie hochzuladen",
  ],
  "Folders cannot be dropped here; use Upload folder.": [
    "Mappát nem lehet ide húzni; használja a Mappa feltöltése gombot.",
    "Mapper kan ikke slippes her; brug Upload mappe.",
    "Ordner können hier nicht abgelegt werden; verwenden Sie Ordner hochladen.",
  ],
  "This folder is empty. Upload files or drop them here.": [
    "Ez a mappa üres. Töltsön fel fájlokat, vagy húzza ide őket.",
    "Denne mappe er tom. Upload filer, eller slip dem her.",
    "Dieser Ordner ist leer. Laden Sie Dateien hoch oder legen Sie sie hier ab.",
  ],
  "Sending {n}%": ["Küldés: {n}%", "Sender {n}%", "Wird gesendet: {n}%"],
  "Waiting for the virus scan": [
    "Vírusellenőrzésre vár",
    "Venter på virusscanning",
    "Wartet auf die Virenprüfung",
  ],
  "Virus scanner unavailable, kept in quarantine": [
    "A víruskereső nem érhető el, karanténban marad",
    "Virusscanneren er ikke tilgængelig, holdes i karantæne",
    "Virenscanner nicht verfügbar, bleibt in Quarantäne",
  ],
  "Indexing…": ["Indexelés…", "Indekserer…", "Wird indexiert…"],
  "Stored; indexing will be retried": [
    "Eltárolva; az indexelést később újrapróbálja",
    "Gemt; indeksering forsøges igen",
    "Gespeichert; die Indexierung wird erneut versucht",
  ],
  "Indexed, searchable": ["Indexelve, kereshető", "Indekseret, søgbar", "Indexiert, durchsuchbar"],
  "Stored, but too large to index": [
    "Eltárolva, de túl nagy az indexeléshez",
    "Gemt, men for stor til at blive indekseret",
    "Gespeichert, aber zu groß für die Indexierung",
  ],
  "Stored, but not searchable": [
    "Eltárolva, de nem kereshető",
    "Gemt, men ikke søgbar",
    "Gespeichert, aber nicht durchsuchbar",
  ],
  "Virus found, the file was deleted": [
    "Vírust talált, a fájl törölve",
    "Virus fundet, filen blev slettet",
    "Virus gefunden, die Datei wurde gelöscht",
  ],
  "Could not be scanned, the file was rejected": [
    "Nem sikerült ellenőrizni, a fájl elutasítva",
    "Kunne ikke scannes, filen blev afvist",
    "Konnte nicht geprüft werden, die Datei wurde abgelehnt",
  ],
  "The virus scanner is not available: uploads wait in quarantine until it is.": [
    "A víruskereső nem érhető el: a feltöltések addig karanténban várnak.",
    "Virusscanneren er ikke tilgængelig: uploads venter i karantæne, indtil den er.",
    "Der Virenscanner ist nicht verfügbar: Uploads warten bis dahin in Quarantäne.",
  ],
  "The file store is not available on this AI Box.": [
    "Ezen az AI Boxon nincs elérhető fájltár.",
    "Fillageret er ikke tilgængeligt på denne AI Box.",
    "Der Dateispeicher ist auf dieser AI Box nicht verfügbar.",
  ],
  "Delete the file “{name}”?": [
    "Törli a(z) „{name}” fájlt?",
    "Slet filen “{name}”?",
    "Die Datei „{name}“ löschen?",
  ],
  "Delete the folder “{name}” and everything in it?": [
    "Törli a(z) „{name}” mappát a teljes tartalmával?",
    "Slet mappen “{name}” og alt i den?",
    "Den Ordner „{name}“ mit seinem gesamten Inhalt löschen?",
  ],
  "It is removed from the AI Box and from the search index. This cannot be undone.": [
    "Az AI Boxról és a keresési indexből is törlődik. Ez nem vonható vissza.",
    "Den fjernes fra AI Box og fra søgeindekset. Det kan ikke fortrydes.",
    "Es wird von der AI Box und aus dem Suchindex entfernt. Dies kann nicht rückgängig gemacht werden.",
  ],
  "{n} file(s) already exist in this folder. Replace them?": [
    "{n} fájl már létezik ebben a mappában. Lecseréli őket?",
    "{n} fil(er) findes allerede i denne mappe. Vil du erstatte dem?",
    "{n} Datei(en) sind in diesem Ordner bereits vorhanden. Ersetzen?",
  ],
  "{n} file(s) skipped: type not allowed or larger than the limit.": [
    "{n} fájl kimaradt: nem engedélyezett típus vagy a korlátnál nagyobb.",
    "{n} fil(er) sprunget over: typen er ikke tilladt, eller filen er større end grænsen.",
    "{n} Datei(en) übersprungen: Typ nicht erlaubt oder größer als das Limit.",
  ],
  "You are not allowed to change files here.": [
    "Itt nincs jogosultsága fájlokat módosítani.",
    "Du har ikke tilladelse til at ændre filer her.",
    "Sie dürfen hier keine Dateien ändern.",
  ],
  "This name is not allowed (no leading dot, no control characters).": [
    "Ez a név nem engedélyezett (nem kezdődhet ponttal, nem tartalmazhat vezérlőkaraktert).",
    "Dette navn er ikke tilladt (intet punktum først, ingen kontroltegn).",
    "Dieser Name ist nicht erlaubt (kein Punkt am Anfang, keine Steuerzeichen).",
  ],
  "This file type cannot be uploaded.": [
    "Ez a fájltípus nem tölthető fel.",
    "Denne filtype kan ikke uploades.",
    "Dieser Dateityp kann nicht hochgeladen werden.",
  ],
  "The file is larger than the upload limit.": [
    "A fájl nagyobb a feltöltési korlátnál.",
    "Filen er større end uploadgrænsen.",
    "Die Datei ist größer als das Upload-Limit.",
  ],
  "A file with this name already exists.": [
    "Ilyen nevű fájl már létezik.",
    "Der findes allerede en fil med dette navn.",
    "Eine Datei mit diesem Namen existiert bereits.",
  ],
  "This file is already being uploaded.": [
    "Ez a fájl már feltöltés alatt van.",
    "Denne fil er allerede ved at blive uploadet.",
    "Diese Datei wird bereits hochgeladen.",
  ],
  "A file with the name of the folder is in the way.": [
    "A mappa nevével egyező fájl van útban.",
    "En fil med mappens navn er i vejen.",
    "Eine Datei mit dem Namen des Ordners ist im Weg.",
  ],
  "A folder with this name already exists.": [
    "Ilyen nevű mappa már létezik.",
    "Der findes allerede en mappe med dette navn.",
    "Ein Ordner mit diesem Namen existiert bereits.",
  ],
  "A room cannot be deleted here.": [
    "Szobát itt nem lehet törölni.",
    "Et rum kan ikke slettes her.",
    "Ein Raum kann hier nicht gelöscht werden.",
  ],
  "Not found. It may have been deleted meanwhile.": [
    "Nem található. Lehet, hogy közben törölték.",
    "Ikke fundet. Den kan være slettet i mellemtiden.",
    "Nicht gefunden. Es wurde möglicherweise inzwischen gelöscht.",
  ],
  "The file is being indexed; try again in a moment.": [
    "A fájl indexelése folyamatban; próbálja újra kicsit később.",
    "Filen er ved at blive indekseret; prøv igen om lidt.",
    "Die Datei wird gerade indexiert; versuchen Sie es gleich noch einmal.",
  ],
  "The AI Box could not be reached.": [
    "Az AI Box nem érhető el.",
    "AI Box kunne ikke nås.",
    "Die AI Box ist nicht erreichbar.",
  ],
  "The upload was cancelled.": [
    "A feltöltés megszakadt.",
    "Uploaden blev annulleret.",
    "Der Upload wurde abgebrochen.",
  ],
  "Deleted before it was indexed.": [
    "Az indexelés előtt törölték.",
    "Slettet, før den blev indekseret.",
    "Gelöscht, bevor es indexiert wurde.",
  ],
  "The upload was lost; upload it again.": [
    "A feltöltés elveszett; töltse fel újra.",
    "Uploaden gik tabt; upload den igen.",
    "Der Upload ging verloren; laden Sie ihn erneut hoch.",
  ],
  "The operation failed.": [
    "A művelet nem sikerült.",
    "Handlingen mislykkedes.",
    "Der Vorgang ist fehlgeschlagen.",
  ],
  // ---- Standalone administration page (E27 S7) ----
  Overview: ["Áttekintés", "Oversigt", "Übersicht"],
  Users: ["Felhasználók", "Brugere", "Benutzer"],
  "Rooms and permissions": [
    "Szobák és jogosultságok",
    "Rum og rettigheder",
    "Räume und Berechtigungen",
  ],
  "AD groups": ["AD-csoportok", "AD-grupper", "AD-Gruppen"],
  "Event log": ["Eseménynapló", "Hændelseslog", "Ereignisprotokoll"],
  Administration: ["Adminisztráció", "Administration", "Verwaltung"],
  "Back to the AI Box": ["Vissza az AI Boxhoz", "Tilbage til AI Box", "Zurück zur AI Box"],
  "This AI Box is administered by the ViVeSecBox; the administration page is only used in standalone mode.":
    [
      "Ezt az AI Boxot a ViVeSecBox kezeli; az adminisztrációs oldal csak önálló üzemben használatos.",
      "Denne AI Box administreres af ViVeSecBox; administrationssiden bruges kun i selvstændig tilstand.",
      "Diese AI Box wird von der ViVeSecBox verwaltet; die Verwaltungsseite wird nur im eigenständigen Betrieb verwendet.",
    ],
  "Needs attention": ["Figyelmet igényel", "Kræver opmærksomhed", "Erfordert Aufmerksamkeit"],
  "The group mapping was saved. Signed-in directory users get the new roles and rooms within a few minutes.":
    [
      "A csoportleképezés mentve. A bejelentkezett címtár-felhasználók néhány percen belül megkapják az új szerepköröket és szobákat.",
      "Gruppetilknytningen er gemt. Indloggede katalogbrugere får de nye roller og rum inden for få minutter.",
      "Die Gruppenzuordnung wurde gespeichert. Angemeldete Verzeichnisbenutzer erhalten die neuen Rollen und Räume innerhalb weniger Minuten.",
    ],
  "not configured: local users only": [
    "nincs beállítva: csak helyi felhasználók",
    "ikke konfigureret: kun lokale brugere",
    "nicht eingerichtet: nur lokale Benutzer",
  ],
  configured: ["beállítva", "konfigureret", "eingerichtet"],
  "settings not usable: directory users cannot sign in": [
    "a beállítások nem használhatók: címtár-felhasználó nem tud belépni",
    "indstillingerne kan ikke bruges: katalogbrugere kan ikke logge ind",
    "Einstellungen nicht verwendbar: Verzeichnisbenutzer können sich nicht anmelden",
  ],
  Problem: ["Hiba", "Problem", "Problem"],
  "Domain controllers": ["Tartományvezérlők", "Domænecontrollere", "Domänencontroller"],
  "Search base": ["Keresési alap", "Søgebase", "Suchbasis"],
  "Service account (read only)": [
    "Szolgáltatásfiók (csak olvasás)",
    "Tjenestekonto (kun læsning)",
    "Dienstkonto (nur lesend)",
  ],
  "Sign-in name": ["Bejelentkezési név", "Login-navn", "Anmeldename"],
  "Certificate check": ["Tanúsítvány-ellenőrzés", "Certifikatkontrol", "Zertifikatsprüfung"],
  "{n} pinned certificate(s)": [
    "{n} rögzített tanúsítvány",
    "{n} fastlåst(e) certifikat(er)",
    "{n} festgelegte(s) Zertifikat(e)",
  ],
  "CA file": ["CA-fájl", "CA-fil", "CA-Datei"],
  "Re-check of signed-in users": [
    "Bejelentkezett felhasználók újraellenőrzése",
    "Genkontrol af indloggede brugere",
    "Erneute Prüfung angemeldeter Benutzer",
  ],
  "every {n} minutes": ["{n} percenként", "hvert {n}. minut", "alle {n} Minuten"],
  "Directory users on the box": [
    "Címtár-felhasználók a boxon",
    "Katalogbrugere på boksen",
    "Verzeichnisbenutzer auf der Box",
  ],
  "The connection settings and the service account password are set on the box when the AI Box is installed (auth_service README).":
    [
      "A kapcsolódási beállításokat és a szolgáltatásfiók jelszavát az AI Box telepítésekor a boxon kell megadni (auth_service README).",
      "Forbindelsesindstillingerne og tjenestekontoens adgangskode angives på boksen, når AI Box installeres (auth_service README).",
      "Die Verbindungseinstellungen und das Passwort des Dienstkontos werden bei der Installation der AI Box auf der Box gesetzt (auth_service README).",
    ],
  "Test a user (optional)": [
    "Felhasználó tesztelése (nem kötelező)",
    "Test en bruger (valgfrit)",
    "Benutzer testen (optional)",
  ],
  "Test the connection": ["Kapcsolat tesztelése", "Test forbindelsen", "Verbindung testen"],
  "The directory cannot be reached.": [
    "A címtár nem érhető el.",
    "Kataloget kan ikke nås.",
    "Das Verzeichnis ist nicht erreichbar.",
  ],
  "The service account signed in.": [
    "A szolgáltatásfiók bejelentkezett.",
    "Tjenestekontoen loggede ind.",
    "Das Dienstkonto hat sich angemeldet.",
  ],
  found: ["megvan", "fundet", "gefunden"],
  "not found": ["nem található", "ikke fundet", "nicht gefunden"],
  "cannot sign in": ["nem tud belépni", "kan ikke logge ind", "kann sich nicht anmelden"],
  "may sign in; roles: {roles}; rooms: {rooms}": [
    "beléphet; szerepkörök: {roles}; szobák: {rooms}",
    "kan logge ind; roller: {roles}; rum: {rooms}",
    "darf sich anmelden; Rollen: {roles}; Räume: {rooms}",
  ],
  "is in none of the mapped groups and cannot sign in": [
    "egyik leképezett csoportnak sem tagja, ezért nem tud belépni",
    "er ikke medlem af nogen tilknyttet gruppe og kan ikke logge ind",
    "ist in keiner der zugeordneten Gruppen und kann sich nicht anmelden",
  ],
  "Group mapping": ["Csoportleképezés", "Gruppetilknytning", "Gruppenzuordnung"],
  "An AD group gives roles; a role gives rooms. Nested groups count. A user in none of these groups cannot sign in. The group name is what the permission rules use as group:<name>.":
    [
      "Az AD-csoport szerepköröket ad, a szerepkör szobákat. A beágyazott csoportok is számítanak. Aki egyik csoportnak sem tagja, nem tud belépni. A csoportnév az, amit a jogosultsági szabályok group:<név> formában használnak.",
      "En AD-gruppe giver roller; en rolle giver rum. Indlejrede grupper tæller med. En bruger, der ikke er i nogen af grupperne, kan ikke logge ind. Gruppenavnet er det, som rettighedsreglerne bruger som group:<navn>.",
      "Eine AD-Gruppe vergibt Rollen, eine Rolle vergibt Räume. Verschachtelte Gruppen zählen mit. Wer in keiner dieser Gruppen ist, kann sich nicht anmelden. Der Gruppenname ist das, was die Berechtigungsregeln als group:<Name> verwenden.",
    ],
  "The saved group mapping is not valid; directory users cannot sign in.": [
    "A mentett csoportleképezés érvénytelen; címtár-felhasználó nem tud belépni.",
    "Den gemte gruppetilknytning er ugyldig; katalogbrugere kan ikke logge ind.",
    "Die gespeicherte Gruppenzuordnung ist ungültig; Verzeichnisbenutzer können sich nicht anmelden.",
  ],
  "There are unsaved changes.": [
    "Vannak mentetlen változások.",
    "Der er ikke-gemte ændringer.",
    "Es gibt ungespeicherte Änderungen.",
  ],
  "Group (distinguished name)": [
    "Csoport (megkülönböztető név, DN)",
    "Gruppe (distinguished name)",
    "Gruppe (Distinguished Name)",
  ],
  "Name in the rules": ["Név a szabályokban", "Navn i reglerne", "Name in den Regeln"],
  "the CN": ["a CN", "CN'et", "der CN"],
  Roles: ["Szerepkörök", "Roller", "Rollen"],
  Remove: ["Eltávolítás", "Fjern", "Entfernen"],
  "Add group": ["Csoport hozzáadása", "Tilføj gruppe", "Gruppe hinzufügen"],
  "Rooms of the roles": ["A szerepkörök szobái", "Rollernes rum", "Räume der Rollen"],
  "(administrators of the AI Box)": [
    "(az AI Box rendszergazdái)",
    "(AI Box-administratorer)",
    "(Administratoren der AI Box)",
  ],
  missing: ["hiányzik", "mangler", "fehlt"],
  "Add a group and its roles first.": [
    "Előbb adjon meg egy csoportot és a szerepköreit.",
    "Tilføj først en gruppe og dens roller.",
    "Fügen Sie zuerst eine Gruppe und ihre Rollen hinzu.",
  ],
  "Sign-in and administration": [
    "Belépés és adminisztráció",
    "Login og administration",
    "Anmeldung und Verwaltung",
  ],
  "Files and permissions": [
    "Fájlok és jogosultságok",
    "Filer og rettigheder",
    "Dateien und Berechtigungen",
  ],
  Time: ["Idő", "Tid", "Zeit"],
  User: ["Felhasználó", "Bruger", "Benutzer"],
  By: ["Végrehajtó", "Udført af", "Durch"],
  Computer: ["Számítógép", "Computer", "Computer"],
  Details: ["Részletek", "Detaljer", "Details"],
  Path: ["Útvonal", "Sti", "Pfad"],
  "No events.": ["Nincs esemény.", "Ingen hændelser.", "Keine Ereignisse."],
  "Signed in": ["Bejelentkezett", "Logget ind", "Angemeldet"],
  "Sign-in failed": ["Sikertelen belépés", "Login mislykkedes", "Anmeldung fehlgeschlagen"],
  "Password accepted, code requested": [
    "Jelszó elfogadva, kód kérve",
    "Adgangskode accepteret, kode anmodet",
    "Passwort akzeptiert, Code angefordert",
  ],
  "Signed out": ["Kijelentkezett", "Logget ud", "Abgemeldet"],
  "Account locked": ["Fiók zárolva", "Konto låst", "Konto gesperrt"],
  "Account unlocked": ["Fiók feloldva", "Konto låst op", "Konto entsperrt"],
  "Too many attempts from this computer": [
    "Túl sok próbálkozás erről a gépről",
    "For mange forsøg fra denne computer",
    "Zu viele Versuche von diesem Computer",
  ],
  "Authenticator app registered": [
    "Hitelesítő alkalmazás regisztrálva",
    "Godkendelsesapp registreret",
    "Authenticator-App registriert",
  ],
  "Two-factor authentication reset": [
    "Kétfaktoros hitelesítés visszaállítva",
    "Totrinsgodkendelse nulstillet",
    "Zwei-Faktor-Authentifizierung zurückgesetzt",
  ],
  "Password changed": ["Jelszó módosítva", "Adgangskode ændret", "Passwort geändert"],
  "Password reset": ["Jelszó visszaállítva", "Adgangskode nulstillet", "Passwort zurückgesetzt"],
  "User created": ["Felhasználó létrehozva", "Bruger oprettet", "Benutzer angelegt"],
  "User changed": ["Felhasználó módosítva", "Bruger ændret", "Benutzer geändert"],
  "User deleted": ["Felhasználó törölve", "Bruger slettet", "Benutzer gelöscht"],
  "Directory user first signed in": [
    "Címtár-felhasználó első belépése",
    "Katalogbruger loggede ind første gang",
    "Erste Anmeldung eines Verzeichnisbenutzers",
  ],
  "ViVeSecBox user first signed in": [
    "ViVeSecBox-felhasználó első belépése",
    "ViVeSecBox-bruger loggede ind første gang",
    "Erste Anmeldung eines ViVeSecBox-Benutzers",
  ],
  "ViVeSecBox user refused": [
    "ViVeSecBox-felhasználó elutasítva",
    "ViVeSecBox-bruger afvist",
    "ViVeSecBox-Benutzer abgewiesen",
  ],
  "ViVeSecBox owner made administrator": [
    "A ViVeSecBox tulajdonosa adminisztrátor lett",
    "ViVeSecBox-ejeren blev gjort til administrator",
    "Der ViVeSecBox-Eigentümer wurde Administrator",
  ],
  "Directory roles changed": [
    "Címtárbeli szerepkörök módosultak",
    "Katalogroller ændret",
    "Verzeichnisrollen geändert",
  ],
  "Directory access ended": [
    "Címtáras hozzáférés megszűnt",
    "Katalogadgang ophørt",
    "Verzeichniszugang beendet",
  ],
  "Directory unreachable": [
    "A címtár nem érhető el",
    "Kataloget kan ikke nås",
    "Verzeichnis nicht erreichbar",
  ],
  "Directory connection tested": [
    "Címtárkapcsolat tesztelve",
    "Katalogforbindelse testet",
    "Verzeichnisverbindung getestet",
  ],
  "Group mapping saved": [
    "Csoportleképezés mentve",
    "Gruppetilknytning gemt",
    "Gruppenzuordnung gespeichert",
  ],
  "Upload received": ["Feltöltés beérkezett", "Upload modtaget", "Upload empfangen"],
  "Virus scan": ["Vírusellenőrzés", "Virusscanning", "Virenprüfung"],
  Stored: ["Eltárolva", "Gemt", "Gespeichert"],
  Indexed: ["Indexelve", "Indekseret", "Indexiert"],
  "Folder created": ["Mappa létrehozva", "Mappe oprettet", "Ordner angelegt"],
  Deleted: ["Törölve", "Slettet", "Gelöscht"],
  "Upload cancelled": ["Feltöltés megszakítva", "Upload annulleret", "Upload abgebrochen"],
  "Room created": ["Szoba létrehozva", "Rum oprettet", "Raum angelegt"],
  "Room deleted": ["Szoba törölve", "Rum slettet", "Raum gelöscht"],
  "Permission rules saved": [
    "Jogosultsági szabályok mentve",
    "Rettighedsregler gemt",
    "Berechtigungsregeln gespeichert",
  ],
  OK: ["Rendben", "OK", "OK"],
  Check: ["Ellenőrizendő", "Kontrollér", "Prüfen"],
  Unknown: ["Ismeretlen", "Ukendt", "Unbekannt"],
  "synchronised with the time server": [
    "szinkronban az időszerverrel",
    "synkroniseret med tidsserveren",
    "mit dem Zeitserver synchronisiert",
  ],
  "not synchronised with any time server": [
    "egyik időszerverrel sincs szinkronban",
    "ikke synkroniseret med nogen tidsserver",
    "mit keinem Zeitserver synchronisiert",
  ],
  "cannot be read": ["nem olvasható", "kan ikke læses", "nicht lesbar"],
  "required: files wait in quarantine until scanned": [
    "kötelező: a fájlok az ellenőrzésig karanténban várnak",
    "påkrævet: filer venter i karantæne, indtil de er scannet",
    "erforderlich: Dateien warten bis zur Prüfung in Quarantäne",
  ],
  "on: files are released unscanned when the scanner is down": [
    "bekapcsolva: ha a víruskereső nem működik, a fájlok ellenőrzés nélkül kerülnek be",
    "til: filer frigives uscannet, når scanneren er nede",
    "an: Dateien werden ungeprüft freigegeben, wenn der Scanner ausfällt",
  ],
  "off: uploads are not scanned": [
    "kikapcsolva: a feltöltések nincsenek ellenőrizve",
    "fra: uploads scannes ikke",
    "aus: Uploads werden nicht geprüft",
  ],
  "Time on the AI Box": ["Idő az AI Boxon", "Tid på AI Box", "Uhrzeit auf der AI Box"],
  "Difference to this computer": [
    "Eltérés ettől a géptől",
    "Forskel til denne computer",
    "Abweichung zu diesem Computer",
  ],
  "{s} s": ["{s} mp", "{s} s", "{s} s"],
  "Clock of the AI Box": ["Az AI Box órája", "AI Box' ur", "Uhr der AI Box"],
  "The two-factor codes are accepted up to {n} seconds off. Beyond {m} seconds sign-in starts to fail: check the time server of the AI Box (chrony) and the clock of the phones.":
    [
      "A kétfaktoros kódokat legfeljebb {n} másodperc eltérésig fogadja el a rendszer. {m} másodperc felett a belépés elkezd meghiúsulni: ellenőrizze az AI Box időszerverét (chrony) és a telefonok óráját.",
      "Totrinskoderne accepteres op til {n} sekunders afvigelse. Over {m} sekunder begynder login at mislykkes: kontrollér AI Box' tidsserver (chrony) og telefonernes ur.",
      "Die Zwei-Faktor-Codes werden bis zu {n} Sekunden Abweichung akzeptiert. Ab {m} Sekunden schlagen Anmeldungen fehl: Prüfen Sie den Zeitserver der AI Box (chrony) und die Uhr der Telefone.",
    ],
  "Virus scanning": ["Vírusellenőrzés", "Virusscanning", "Virenprüfung"],
  "Scanning of uploads": ["Feltöltések ellenőrzése", "Scanning af uploads", "Prüfung der Uploads"],
  "Virus scanner": ["Víruskereső", "Virusscanner", "Virenscanner"],
  "not reachable": ["nem érhető el", "kan ikke nås", "nicht erreichbar"],
  "Virus definitions": ["Vírusdefiníciók", "Virusdefinitioner", "Virendefinitionen"],
  "Age of the definitions": [
    "A definíciók kora",
    "Definitionernes alder",
    "Alter der Definitionen",
  ],
  "{n} days (warning above {m})": [
    "{n} nap (figyelmeztetés {m} felett)",
    "{n} dage (advarsel over {m})",
    "{n} Tage (Warnung ab {m})",
  ],
  "The virus definitions are old. Install the latest definitions with the update package (USB).": [
    "A vírusdefiníciók elavultak. Telepítse a legfrissebbeket a frissítőcsomaggal (USB).",
    "Virusdefinitionerne er gamle. Installer de nyeste definitioner med opdateringspakken (USB).",
    "Die Virendefinitionen sind veraltet. Installieren Sie die neuesten Definitionen mit dem Update-Paket (USB).",
  ],
  "Active Directory": ["Active Directory", "Active Directory", "Active Directory"],
  "Permission rules": ["Jogosultsági szabályok", "Rettighedsregler", "Berechtigungsregeln"],
  "Rules file": ["Szabályfájl", "Regelfil", "Regeldatei"],
  // ---- Administration: client certificate and handover sheet ----
  "Certificate for the client devices": [
    "Tanúsítvány a kliensgépekhez",
    "Certifikat til klientenhederne",
    "Zertifikat für die Client-Geräte",
  ],
  "Print handover sheet": [
    "Átadás-átvételi lap nyomtatása",
    "Udskriv overdragelsesark",
    "Übergabeprotokoll drucken",
  ],
  "Installation page": ["Telepítő oldal", "Installationsside", "Installationsseite"],
  "CA certificate": ["CA-tanúsítvány", "CA-certifikat", "CA-Zertifikat"],
  "Valid until": ["Érvényes eddig", "Gyldigt til", "Gültig bis"],
  "SHA-256 fingerprint (Windows form)": [
    "SHA-256 ujjlenyomat (Windows-alak)",
    "SHA-256-fingeraftryk (Windows-form)",
    "SHA-256-Fingerabdruck (Windows-Form)",
  ],
  "SHA-256 fingerprint (Firefox form)": [
    "SHA-256 ujjlenyomat (Firefox-alak)",
    "SHA-256-fingeraftryk (Firefox-form)",
    "SHA-256-Fingerabdruck (Firefox-Form)",
  ],
  "QR code of the installation page": [
    "A telepítő oldal QR-kódja",
    "QR-kode til installationssiden",
    "QR-Code der Installationsseite",
  ],
  "The certificate cannot be read here: the page is not open through the HTTPS front of the AI Box.":
    [
      "A tanúsítvány itt nem olvasható: az oldal nem az AI Box HTTPS-előtétjén keresztül van megnyitva.",
      "Certifikatet kan ikke læses her: siden er ikke åbnet gennem AI Boxens HTTPS-front.",
      "Das Zertifikat ist hier nicht lesbar: Die Seite ist nicht über das HTTPS-Frontend der AI Box geöffnet.",
    ],
  "The fingerprint is computed in this browser from the certificate received over the encrypted connection. For the very first sheet, compare it with the output of tls-pki.sh show on the AI Box.":
    [
      "Az ujjlenyomatot ez a böngésző számolja a titkosított kapcsolaton kapott tanúsítványból. A legelső lapnál vesse össze az AI Boxon futtatott tls-pki.sh show kimenetével.",
      "Fingeraftrykket beregnes i denne browser ud fra det certifikat, der modtages over den krypterede forbindelse. Sammenlign det allerførste ark med outputtet af tls-pki.sh show på AI Boxen.",
      "Der Fingerabdruck wird in diesem Browser aus dem über die verschlüsselte Verbindung empfangenen Zertifikat berechnet. Vergleichen Sie das allererste Protokoll mit der Ausgabe von tls-pki.sh show auf der AI Box.",
    ],
  "Handover sheet: AI Box certificate for the client devices": [
    "Átadás-átvételi lap: az AI Box tanúsítványa a kliensgépekhez",
    "Overdragelsesark: AI Boxens certifikat til klientenhederne",
    "Übergabeprotokoll: Zertifikat der AI Box für die Client-Geräte",
  ],
  "AI Box names": ["Az AI Box nevei", "AI Boxens navne", "Namen der AI Box"],
  "AI Box addresses": ["Az AI Box címei", "AI Boxens adresser", "Adressen der AI Box"],
  "Scan with a phone on the AI Box network": [
    "Olvassa be telefonnal az AI Box hálózatán",
    "Scan med en telefon på AI Boxens netværk",
    "Mit einem Telefon im Netz der AI Box scannen",
  ],
  "Open the installation page with http:// (not https://), on the device to be set up.": [
    "A beállítandó eszközön nyissa meg a telepítő oldalt http:// előtaggal (nem https://).",
    "Åbn installationssiden med http:// (ikke https://) på den enhed, der skal sættes op.",
    "Öffnen Sie die Installationsseite auf dem einzurichtenden Gerät mit http:// (nicht https://).",
  ],
  "Download the certificate and compare its SHA-256 fingerprint with this sheet character by character. Install it only if they match.":
    [
      "Töltse le a tanúsítványt, és vesse össze az SHA-256 ujjlenyomatát karakterre pontosan ezzel a lappal. Csak egyezés esetén telepítse.",
      "Hent certifikatet, og sammenlign dets SHA-256-fingeraftryk tegn for tegn med dette ark. Installer det kun, hvis de stemmer overens.",
      "Laden Sie das Zertifikat herunter und vergleichen Sie seinen SHA-256-Fingerabdruck Zeichen für Zeichen mit diesem Protokoll. Installieren Sie es nur bei Übereinstimmung.",
    ],
  "Follow the steps shown for the device. In a Windows domain the administrator can deploy the certificate with Group Policy instead.":
    [
      "Kövesse az eszközhöz megjelenő lépéseket. Windows-tartományban a rendszergazda csoportházirenddel is kioszthatja a tanúsítványt.",
      "Følg de trin, der vises for enheden. I et Windows-domæne kan administratoren i stedet fordele certifikatet med gruppepolitik.",
      "Folgen Sie den für das Gerät angezeigten Schritten. In einer Windows-Domäne kann der Administrator das Zertifikat stattdessen per Gruppenrichtlinie verteilen.",
    ],
  "Keep this sheet: every device checks the downloaded certificate against it.": [
    "Őrizze meg ezt a lapot: minden eszköz ehhez veti össze a letöltött tanúsítványt.",
    "Gem dette ark: hver enhed kontrollerer det hentede certifikat op imod det.",
    "Bewahren Sie dieses Protokoll auf: Jedes Gerät prüft das heruntergeladene Zertifikat daran.",
  ],
  Printed: ["Nyomtatva", "Udskrevet", "Gedruckt"],
  "unusable: every document is hidden": [
    "használhatatlan: minden dokumentum rejtett",
    "ubrugelig: alle dokumenter er skjult",
    "unbrauchbar: alle Dokumente sind verborgen",
  ],
  "{n} rule(s)": ["{n} szabály", "{n} regel/regler", "{n} Regel(n)"],
  "not configured": ["nincs beállítva", "ikke konfigureret", "nicht eingerichtet"],
  "Default classification": [
    "Alapértelmezett minősítés",
    "Standardklassifikation",
    "Standardeinstufung",
  ],
  "The whole room": ["A teljes szoba", "Hele rummet", "Der ganze Raum"],
  "Remove the rule": ["Szabály eltávolítása", "Fjern reglen", "Regel entfernen"],
  "Only these may see it (allow list)": [
    "Csak ezek láthatják (engedélyezési lista)",
    "Kun disse må se det (tilladelsesliste)",
    "Nur diese dürfen es sehen (Zulassungsliste)",
  ],
  Allowed: ["Engedélyezett", "Tilladt", "Zugelassen"],
  "For example role:analyst, group:Nyomozok, user:anna. Empty: nobody.": [
    "Például role:analyst, group:Nyomozok, user:anna. Üresen: senki.",
    "For eksempel role:analyst, group:Nyomozok, user:anna. Tom: ingen.",
    "Zum Beispiel role:analyst, group:Nyomozok, user:anna. Leer: niemand.",
  ],
  "Denied (always wins)": [
    "Tiltott (mindig erősebb)",
    "Nægtet (vinder altid)",
    "Verweigert (hat immer Vorrang)",
  ],
  Classification: ["Minősítés", "Klassifikation", "Einstufung"],
  "Not set (inherited)": [
    "Nincs megadva (öröklött)",
    "Ikke angivet (nedarvet)",
    "Nicht gesetzt (geerbt)",
  ],
  "Inherit the allow list of the parent": [
    "A szülő engedélyezési listájának öröklése",
    "Arv forælderens tilladelsesliste",
    "Zulassungsliste des übergeordneten Ordners erben",
  ],
  "The permission rules were saved. They apply at once.": [
    "A jogosultsági szabályok mentve, azonnal érvényesek.",
    "Rettighedsreglerne er gemt. De gælder med det samme.",
    "Die Berechtigungsregeln wurden gespeichert. Sie gelten sofort.",
  ],
  "The room {name} was created. Give users access to it under Users or AD groups.": [
    "A(z) {name} szoba létrejött. Hozzáférést a Felhasználók vagy az AD-csoportok fülön adhat.",
    "Rummet {name} er oprettet. Giv brugere adgang under Brugere eller AD-grupper.",
    "Der Raum {name} wurde angelegt. Vergeben Sie den Zugriff unter Benutzer oder AD-Gruppen.",
  ],
  "The room {name} was deleted.": [
    "A(z) {name} szoba törölve.",
    "Rummet {name} er slettet.",
    "Der Raum {name} wurde gelöscht.",
  ],
  Rooms: ["Szobák", "Rum", "Räume"],
  "New room": ["Új szoba", "Nyt rum", "Neuer Raum"],
  "Room name": ["A szoba neve", "Rummets navn", "Name des Raums"],
  "There are no rooms yet.": [
    "Még nincs szoba.",
    "Der er endnu ingen rum.",
    "Es gibt noch keine Räume.",
  ],
  "{n} file(s)": ["{n} fájl", "{n} fil(er)", "{n} Datei(en)"],
  "index only": ["csak indexben", "kun i indekset", "nur im Index"],
  "Access to {name}": ["Hozzáférés: {name}", "Adgang til {name}", "Zugriff auf {name}"],
  "Only an empty room can be deleted.": [
    "Csak üres szoba törölhető.",
    "Kun et tomt rum kan slettes.",
    "Nur ein leerer Raum kann gelöscht werden.",
  ],
  "Delete room": ["Szoba törlése", "Slet rum", "Raum löschen"],
  "Save rules": ["Szabályok mentése", "Gem regler", "Regeln speichern"],
  "Users with this room": [
    "Felhasználók, akiknél ez a szoba megvan",
    "Brugere med dette rum",
    "Benutzer mit diesem Raum",
  ],
  "AD roles with this room": [
    "AD-szerepkörök ezzel a szobával",
    "AD-roller med dette rum",
    "AD-Rollen mit diesem Raum",
  ],
  "A user sees a room only if it is assigned to them (Users, or an AD role). Inside the room the rules below narrow it further: a deny always wins, an allow list limits the room or folder to the listed users, groups and roles, and the classification must not exceed the user's clearance.":
    [
      "Egy felhasználó csak akkor látja a szobát, ha hozzá van rendelve (Felhasználók fül vagy AD-szerepkör). A szobán belül az alábbi szabályok tovább szűkítenek: a tiltás mindig erősebb, az engedélyezési lista a szobát vagy mappát a felsorolt felhasználókra, csoportokra és szerepkörökre korlátozza, a minősítés pedig nem lehet magasabb a felhasználó jogosultsági szintjénél.",
      "En bruger ser kun et rum, hvis det er tildelt vedkommende (Brugere eller en AD-rolle). Inde i rummet indsnævrer reglerne nedenfor yderligere: et afslag vinder altid, en tilladelsesliste begrænser rummet eller mappen til de angivne brugere, grupper og roller, og klassifikationen må ikke overstige brugerens sikkerhedsniveau.",
      "Ein Benutzer sieht einen Raum nur, wenn er ihm zugewiesen ist (Benutzer oder eine AD-Rolle). Innerhalb des Raums schränken die Regeln unten weiter ein: eine Verweigerung hat immer Vorrang, eine Zulassungsliste beschränkt den Raum oder Ordner auf die genannten Benutzer, Gruppen und Rollen, und die Einstufung darf die Freigabestufe des Benutzers nicht überschreiten.",
    ],
  "No permission rules file is configured on this AI Box (ADAPTER_ACL_RULES).": [
    "Ezen az AI Boxon nincs beállítva jogosultsági szabályfájl (ADAPTER_ACL_RULES).",
    "Der er ikke konfigureret en regelfil for rettigheder på denne AI Box (ADAPTER_ACL_RULES).",
    "Auf dieser AI Box ist keine Berechtigungsregeldatei eingerichtet (ADAPTER_ACL_RULES).",
  ],
  "The permission rules file is not valid; every document is hidden until it is fixed.": [
    "A jogosultsági szabályfájl érvénytelen; a javításig minden dokumentum rejtett.",
    "Regelfilen for rettigheder er ugyldig; alle dokumenter er skjult, indtil den er rettet.",
    "Die Berechtigungsregeldatei ist ungültig; bis zur Korrektur sind alle Dokumente verborgen.",
  ],
  "No rules: everyone who has the room sees every document in it.": [
    "Nincs szabály: a szobához hozzáférő mindenki minden dokumentumot lát benne.",
    "Ingen regler: alle, der har rummet, ser alle dokumenter i det.",
    "Keine Regeln: Jeder mit diesem Raum sieht alle Dokumente darin.",
  ],
  "Rule for the whole room": [
    "Szabály a teljes szobára",
    "Regel for hele rummet",
    "Regel für den ganzen Raum",
  ],
  "Folder in the room": ["Mappa a szobában", "Mappe i rummet", "Ordner im Raum"],
  "Rule for a folder": ["Szabály egy mappára", "Regel for en mappe", "Regel für einen Ordner"],
  "Clearance and default classification": [
    "Jogosultsági szint és alapértelmezett minősítés",
    "Sikkerhedsniveau og standardklassifikation",
    "Freigabestufe und Standardeinstufung",
  ],
  "A document without a classification counts as the default level. A user sees documents up to their clearance: the highest level that matches them below, else “default” (the box setting is {level}).":
    [
      "A minősítés nélküli dokumentum az alapértelmezett szintű. A felhasználó a jogosultsági szintjéig lát dokumentumot: ez az alábbiak közül rá illeszkedő legmagasabb szint, különben a „default” (a box beállítása: {level}).",
      "Et dokument uden klassifikation tæller som standardniveauet. En bruger ser dokumenter op til sit sikkerhedsniveau: det højeste niveau nedenfor, der passer på brugeren, ellers “default” (boksens indstilling er {level}).",
      "Ein Dokument ohne Einstufung gilt als Standardstufe. Ein Benutzer sieht Dokumente bis zu seiner Freigabestufe: die höchste passende Stufe unten, sonst „default“ (die Einstellung der Box ist {level}).",
    ],
  "Box setting ({level})": [
    "A box beállítása ({level})",
    "Boksens indstilling ({level})",
    "Einstellung der Box ({level})",
  ],
  Who: ["Kire", "Hvem", "Wer"],
  Clearance: ["Jogosultsági szint", "Sikkerhedsniveau", "Freigabestufe"],
  "Add clearance": [
    "Jogosultsági szint hozzáadása",
    "Tilføj sikkerhedsniveau",
    "Freigabestufe hinzufügen",
  ],
  "Delete the room {name}?": [
    "Törli a(z) {name} szobát?",
    "Slet rummet {name}?",
    "Den Raum {name} löschen?",
  ],
  "Only an empty room can be deleted. Its permission rules are removed too. Users and AD roles keep the room in their list until you remove it there.":
    [
      "Csak üres szoba törölhető. A jogosultsági szabályai is törlődnek. A felhasználóknál és az AD-szerepköröknél a szoba addig a listában marad, amíg ott el nem távolítja.",
      "Kun et tomt rum kan slettes. Dets rettighedsregler fjernes også. Brugere og AD-roller beholder rummet på deres liste, indtil du fjerner det der.",
      "Nur ein leerer Raum kann gelöscht werden. Seine Berechtigungsregeln werden ebenfalls entfernt. Benutzer und AD-Rollen behalten den Raum in ihrer Liste, bis Sie ihn dort entfernen.",
    ],
  "Still assigned to: {list}": [
    "Még hozzárendelve: {list}",
    "Stadig tildelt: {list}",
    "Noch zugewiesen: {list}",
  ],
  "The request failed.": [
    "A kérés nem sikerült.",
    "Anmodningen mislykkedes.",
    "Die Anfrage ist fehlgeschlagen.",
  ],
  Public: ["Nyilvános", "Offentlig", "Öffentlich"],
  Internal: ["Belső", "Intern", "Intern"],
  Confidential: ["Bizalmas", "Fortrolig", "Vertraulich"],
  "Strictly confidential": ["Szigorúan bizalmas", "Strengt fortrolig", "Streng vertraulich"],
  "Personal data": ["Személyes adat", "Personoplysninger", "Personenbezogene Daten"],
  "This needs the administrator role.": [
    "Ehhez rendszergazdai szerepkör kell.",
    "Dette kræver administratorrollen.",
    "Dafür ist die Administratorrolle nötig.",
  ],
  "Your session has ended. Sign in again.": [
    "A munkamenete lejárt. Jelentkezzen be újra.",
    "Din session er udløbet. Log ind igen.",
    "Ihre Sitzung ist abgelaufen. Melden Sie sich erneut an.",
  ],
  "A user with this name already exists.": [
    "Ilyen nevű felhasználó már létezik.",
    "Der findes allerede en bruger med dette navn.",
    "Ein Benutzer mit diesem Namen existiert bereits.",
  ],
  "The user no longer exists. Reload the list.": [
    "A felhasználó már nem létezik. Töltse újra a listát.",
    "Brugeren findes ikke længere. Genindlæs listen.",
    "Der Benutzer existiert nicht mehr. Laden Sie die Liste neu.",
  ],
  "The username may contain lower-case letters, digits and . _ @ - (at most 64 characters).": [
    "A felhasználónév kisbetűket, számjegyeket és . _ @ - karaktereket tartalmazhat (legfeljebb 64 karakter).",
    "Brugernavnet må indeholde små bogstaver, cifre og . _ @ - (højst 64 tegn).",
    "Der Benutzername darf Kleinbuchstaben, Ziffern und . _ @ - enthalten (höchstens 64 Zeichen).",
  ],
  "A role may contain lower-case letters, digits and _ . - only.": [
    "A szerepkör csak kisbetűket, számjegyeket és _ . - karaktereket tartalmazhat.",
    "En rolle må kun indeholde små bogstaver, cifre og _ . -.",
    "Eine Rolle darf nur Kleinbuchstaben, Ziffern und _ . - enthalten.",
  ],
  "A group name may contain letters, digits, space and _ . @ - only.": [
    "A csoportnév csak betűket, számjegyeket, szóközt és _ . @ - karaktereket tartalmazhat.",
    "Et gruppenavn må kun indeholde bogstaver, cifre, mellemrum og _ . @ -.",
    "Ein Gruppenname darf nur Buchstaben, Ziffern, Leerzeichen und _ . @ - enthalten.",
  ],
  "A room path is not valid.": [
    "Egy szoba útvonala érvénytelen.",
    "En rumsti er ugyldig.",
    "Ein Raumpfad ist ungültig.",
  ],
  "The display name is too long or contains control characters.": [
    "A megjelenített név túl hosszú, vagy vezérlőkaraktert tartalmaz.",
    "Visningsnavnet er for langt eller indeholder kontroltegn.",
    "Der Anzeigename ist zu lang oder enthält Steuerzeichen.",
  ],
  "The last active administrator cannot be removed, suspended or demoted.": [
    "Az utolsó aktív rendszergazda nem törölhető, nem függeszthető fel, és a szerepköre nem vehető el.",
    "Den sidste aktive administrator kan ikke fjernes, suspenderes eller degraderes.",
    "Der letzte aktive Administrator kann nicht entfernt, gesperrt oder herabgestuft werden.",
  ],
  "This is managed in Active Directory and cannot be changed here.": [
    "Ezt az Active Directory kezeli, itt nem módosítható.",
    "Dette administreres i Active Directory og kan ikke ændres her.",
    "Dies wird im Active Directory verwaltet und kann hier nicht geändert werden.",
  ],
  "The group mapping is not valid.": [
    "A csoportleképezés érvénytelen.",
    "Gruppetilknytningen er ugyldig.",
    "Die Gruppenzuordnung ist ungültig.",
  ],
  "Someone else changed the group mapping meanwhile. Reload it and try again.": [
    "Időközben valaki más módosította a csoportleképezést. Töltse újra, és próbálja meg ismét.",
    "En anden har ændret gruppetilknytningen i mellemtiden. Genindlæs den, og prøv igen.",
    "Jemand anderes hat die Gruppenzuordnung inzwischen geändert. Laden Sie sie neu und versuchen Sie es erneut.",
  ],
  "Active Directory is not configured on this AI Box.": [
    "Ezen az AI Boxon nincs beállítva Active Directory.",
    "Active Directory er ikke konfigureret på denne AI Box.",
    "Auf dieser AI Box ist kein Active Directory eingerichtet.",
  ],
  "The Active Directory settings are not usable.": [
    "Az Active Directory beállításai nem használhatók.",
    "Active Directory-indstillingerne kan ikke bruges.",
    "Die Active-Directory-Einstellungen sind nicht verwendbar.",
  ],
  "The permission rules are not valid.": [
    "A jogosultsági szabályok érvénytelenek.",
    "Rettighedsreglerne er ugyldige.",
    "Die Berechtigungsregeln sind ungültig.",
  ],
  "Someone else changed the permission rules meanwhile. Reload them and try again.": [
    "Időközben valaki más módosította a jogosultsági szabályokat. Töltse újra őket, és próbálja meg ismét.",
    "En anden har ændret rettighedsreglerne i mellemtiden. Genindlæs dem, og prøv igen.",
    "Jemand anderes hat die Berechtigungsregeln inzwischen geändert. Laden Sie sie neu und versuchen Sie es erneut.",
  ],
  "The permission rules file cannot be read.": [
    "A jogosultsági szabályfájl nem olvasható.",
    "Regelfilen for rettigheder kan ikke læses.",
    "Die Berechtigungsregeldatei kann nicht gelesen werden.",
  ],
  "The permission rules file cannot be written.": [
    "A jogosultsági szabályfájl nem írható.",
    "Regelfilen for rettigheder kan ikke skrives.",
    "Die Berechtigungsregeldatei kann nicht geschrieben werden.",
  ],
  "A room with this name already exists.": [
    "Ilyen nevű szoba már létezik.",
    "Der findes allerede et rum med dette navn.",
    "Ein Raum mit diesem Namen existiert bereits.",
  ],
  "This is not a room.": ["Ez nem szoba.", "Dette er ikke et rum.", "Dies ist kein Raum."],
  "The room still holds files. Delete them in Documents first.": [
    "A szobában még vannak fájlok. Előbb törölje őket a Dokumentumok ablakban.",
    "Rummet indeholder stadig filer. Slet dem først under Dokumenter.",
    "Der Raum enthält noch Dateien. Löschen Sie diese zuerst unter Dokumente.",
  ],
  "Uploads into this room are still in progress. Try again when they are finished.": [
    "Ebbe a szobába még folyamatban vannak feltöltések. Próbálja újra, ha befejeződtek.",
    "Uploads til dette rum er stadig i gang. Prøv igen, når de er færdige.",
    "Uploads in diesen Raum laufen noch. Versuchen Sie es erneut, wenn sie abgeschlossen sind.",
  ],
  "The storage of the AI Box is locked.": [
    "Az AI Box tárolója zárolva van.",
    "AI Box' lager er låst.",
    "Der Speicher der AI Box ist gesperrt.",
  ],
  "There are no rooms yet. Create one under Rooms and permissions.": [
    "Még nincs szoba. Hozzon létre egyet a Szobák és jogosultságok fülön.",
    "Der er endnu ingen rum. Opret et under Rum og rettigheder.",
    "Es gibt noch keine Räume. Legen Sie einen unter Räume und Berechtigungen an.",
  ],
  "{name} was saved.": ["{name} mentve.", "{name} er gemt.", "{name} wurde gespeichert."],
  "{name} was created. Give the user the password; at the first sign-in they register their authenticator app.":
    [
      "{name} létrejött. Adja át a felhasználónak a jelszót; az első belépéskor regisztrálja a hitelesítő alkalmazását.",
      "{name} er oprettet. Giv brugeren adgangskoden; ved første login registrerer brugeren sin godkendelsesapp.",
      "{name} wurde angelegt. Geben Sie dem Benutzer das Passwort; bei der ersten Anmeldung registriert er seine Authenticator-App.",
    ],
  "Edit {name}": ["{name} szerkesztése", "Rediger {name}", "{name} bearbeiten"],
  "New user": ["Új felhasználó", "Ny bruger", "Neuer Benutzer"],
  "This user signs in with Active Directory: name, roles, groups and rooms come from AD and the group mapping.":
    [
      "Ez a felhasználó Active Directoryval lép be: a név, a szerepkörök, a csoportok és a szobák az AD-ből és a csoportleképezésből jönnek.",
      "Denne bruger logger ind med Active Directory: navn, roller, grupper og rum kommer fra AD og gruppetilknytningen.",
      "Dieser Benutzer meldet sich über Active Directory an: Name, Rollen, Gruppen und Räume kommen aus dem AD und der Gruppenzuordnung.",
    ],
  "Display name": ["Megjelenített név", "Visningsnavn", "Anzeigename"],
  "“admin” makes the user an administrator.": [
    "Az „admin” szerepkörrel a felhasználó rendszergazda lesz.",
    "“admin” gør brugeren til administrator.",
    "„admin“ macht den Benutzer zum Administrator.",
  ],
  Groups: ["Csoportok", "Grupper", "Gruppen"],
  "Used in the permission rules as group:<name>. Relationship-analysis records are visible only to the groups their profile names.":
    [
      "A jogosultsági szabályokban group:<név> formában használható. A kapcsolatelemzés rekordjait csak a profiljukban megnevezett csoportok látják.",
      "Bruges i rettighedsreglerne som group:<navn>. Poster i relationsanalysen er kun synlige for de grupper, deres profil nævner.",
      "In den Berechtigungsregeln als group:<Name> verwendet. Datensätze der Beziehungsanalyse sehen nur die Gruppen, die ihr Profil nennt.",
    ],
  "Initial password": ["Kezdő jelszó", "Startadgangskode", "Anfangspasswort"],
  Generate: ["Generálás", "Generér", "Erzeugen"],
  "The user must change it at the first sign-in": [
    "Az első belépéskor meg kell változtatni",
    "Brugeren skal ændre den ved første login",
    "Der Benutzer muss es bei der ersten Anmeldung ändern",
  ],
  "The password of {name} was reset; every session of the user has ended.": [
    "{name} jelszava visszaállítva; a felhasználó minden munkamenete véget ért.",
    "Adgangskoden for {name} er nulstillet; alle brugerens sessioner er afsluttet.",
    "Das Passwort von {name} wurde zurückgesetzt; alle Sitzungen des Benutzers wurden beendet.",
  ],
  "New password for {name}": [
    "Új jelszó: {name}",
    "Ny adgangskode til {name}",
    "Neues Passwort für {name}",
  ],
  "Set password": ["Jelszó beállítása", "Angiv adgangskode", "Passwort setzen"],
  "Delete user": ["Felhasználó törlése", "Slet bruger", "Benutzer löschen"],
  "The user and every session of the user are deleted. Their conversations stay on the AI Box. A directory user is created again at the next sign-in if AD still allows it.":
    [
      "A felhasználó és minden munkamenete törlődik. A beszélgetései az AI Boxon maradnak. Címtár-felhasználó a következő belépéskor újra létrejön, ha az AD még engedi.",
      "Brugeren og alle brugerens sessioner slettes. Samtalerne bliver på AI Box. En katalogbruger oprettes igen ved næste login, hvis AD stadig tillader det.",
      "Der Benutzer und alle seine Sitzungen werden gelöscht. Seine Unterhaltungen bleiben auf der AI Box. Ein Verzeichnisbenutzer wird bei der nächsten Anmeldung neu angelegt, wenn das AD es noch erlaubt.",
    ],
  "{name} was deleted.": ["{name} törölve.", "{name} er slettet.", "{name} wurde gelöscht."],
  "Reset two-factor authentication": [
    "Kétfaktoros hitelesítés visszaállítása",
    "Nulstil totrinsgodkendelse",
    "Zwei-Faktor-Authentifizierung zurücksetzen",
  ],
  "The registered authenticator app stops working and every session of the user ends. At the next sign-in the user registers the app again (for example on a new phone).":
    [
      "A regisztrált hitelesítő alkalmazás megszűnik működni, és a felhasználó minden munkamenete véget ér. A következő belépéskor a felhasználó újra regisztrálja az alkalmazást (például új telefonon).",
      "Den registrerede godkendelsesapp holder op med at virke, og alle brugerens sessioner afsluttes. Ved næste login registrerer brugeren appen igen (for eksempel på en ny telefon).",
      "Die registrierte Authenticator-App funktioniert nicht mehr, und alle Sitzungen des Benutzers enden. Bei der nächsten Anmeldung registriert der Benutzer die App erneut (zum Beispiel auf einem neuen Telefon).",
    ],
  Reset: ["Visszaállítás", "Nulstil", "Zurücksetzen"],
  "The two-factor authentication of {name} was reset.": [
    "{name} kétfaktoros hitelesítése visszaállítva.",
    "Totrinsgodkendelsen for {name} er nulstillet.",
    "Die Zwei-Faktor-Authentifizierung von {name} wurde zurückgesetzt.",
  ],
  "Suspend user": ["Felhasználó felfüggesztése", "Suspender bruger", "Benutzer sperren"],
  "The user cannot sign in until reactivated, and every session of the user ends now.": [
    "A felhasználó az újraaktiválásig nem tud belépni, és minden munkamenete most véget ér.",
    "Brugeren kan ikke logge ind, før vedkommende genaktiveres, og alle brugerens sessioner afsluttes nu.",
    "Der Benutzer kann sich bis zur Reaktivierung nicht anmelden, und alle seine Sitzungen enden jetzt.",
  ],
  Suspend: ["Felfüggesztés", "Suspender", "Sperren"],
  "{name} was suspended.": [
    "{name} felfüggesztve.",
    "{name} er suspenderet.",
    "{name} wurde gesperrt.",
  ],
  "Users ({n})": ["Felhasználók ({n})", "Brugere ({n})", "Benutzer ({n})"],
  Filter: ["Szűrés", "Filtrér", "Filtern"],
  "Last sign-in": ["Utolsó belépés", "Seneste login", "Letzte Anmeldung"],
  Actions: ["Műveletek", "Handlinger", "Aktionen"],
  you: ["Ön", "dig", "Sie"],
  Local: ["Helyi", "Lokal", "Lokal"],
  Suspended: ["Felfüggesztve", "Suspenderet", "Gesperrt"],
  Locked: ["Zárolva", "Låst", "Gesperrt (Fehlversuche)"],
  "2FA not registered": ["2FA nincs regisztrálva", "2FA ikke registreret", "2FA nicht registriert"],
  "Temporary password": ["Ideiglenes jelszó", "Midlertidig adgangskode", "Vorläufiges Passwort"],
  "{n} session(s)": ["{n} munkamenet", "{n} session(er)", "{n} Sitzung(en)"],
  Unlock: ["Feloldás", "Lås op", "Entsperren"],
  "{name} was unlocked.": ["{name} feloldva.", "{name} er låst op.", "{name} wurde entsperrt."],
  "{name} was reactivated.": [
    "{name} újraaktiválva.",
    "{name} er genaktiveret.",
    "{name} wurde reaktiviert.",
  ],
  Reactivate: ["Újraaktiválás", "Genaktivér", "Reaktivieren"],
  // ---- R-A3: the ViVeSecBox users of an account (the box's tunnel map) ----
  "ViVeSecBox users signing in as this account: {users}": [
    "Ezzel a fiókkal belépő ViVeSecBox-felhasználók: {users}",
    "ViVeSecBox-brugere, der logger ind med denne konto: {users}",
    "ViVeSecBox-Benutzer, die sich mit diesem Konto anmelden: {users}",
  ],
  "The box's operator changes which account a ViVeSecBox user signs in as (manage.py tunnel-map), not this page.":
    [
      "Azt, hogy egy ViVeSecBox-felhasználó melyik fiókkal lép be, a gép üzemeltetője módosítja (manage.py tunnel-map), nem ez az oldal.",
      "Hvilken konto en ViVeSecBox-bruger logger ind med, ændres af boksens driftsansvarlige (manage.py tunnel-map), ikke på denne side.",
      "Mit welchem Konto sich ein ViVeSecBox-Benutzer anmeldet, ändert der Betreiber der Box (manage.py tunnel-map), nicht diese Seite.",
    ],
  // ---- end of R-A3 ----
  // ---- Administration: organisation templates (E18) ----
  Templates: ["Sablonok", "Skabeloner", "Vorlagen"],
  "Page: {w} × {h} mm, {orientation}": [
    "Oldal: {w} × {h} mm, {orientation}",
    "Side: {w} × {h} mm, {orientation}",
    "Seite: {w} × {h} mm, {orientation}",
  ],
  landscape: ["fekvő", "liggende", "Querformat"],
  portrait: ["álló", "stående", "Hochformat"],
  "{h} header(s), {f} footer(s), {p} picture(s)": [
    "{h} élőfej, {f} élőláb, {p} kép",
    "{h} sidehoved(er), {f} sidefod(er), {p} billede(r)",
    "{h} Kopfzeile(n), {f} Fußzeile(n), {p} Bild(er)",
  ],
  "Fonts: headings {h}, body text {b}": [
    "Betűtípusok: címsorok {h}, szövegtörzs {b}",
    "Skrifttyper: overskrifter {h}, brødtekst {b}",
    "Schriftarten: Überschriften {h}, Fließtext {b}",
  ],
  "The template had no heading styles; the built-in ones were added.": [
    "A sablonban nem volt címsorstílus; a beépítettek kerültek bele.",
    "Skabelonen havde ingen overskriftstypografier; de indbyggede er tilføjet.",
    "Die Vorlage hatte keine Überschriftenformatvorlagen; die eingebauten wurden ergänzt.",
  ],
  "Lists use a bullet character (the template has no list bullet style).": [
    "A felsorolások felsorolásjelet kapnak (a sablonban nincs felsorolásstílus).",
    "Lister får et punkttegn (skabelonen har ingen typografi for punktopstilling).",
    "Listen erhalten ein Aufzählungszeichen (die Vorlage hat keine Aufzählungsformatvorlage).",
  ],
  "Sample report": ["Mintajelentés", "Eksempelrapport", "Beispielbericht"],
  "This paragraph shows the body text in the template's style.": [
    "Ez a bekezdés a szövegtörzset mutatja a sablon stílusában.",
    "Dette afsnit viser brødteksten i skabelonens typografi.",
    "Dieser Absatz zeigt den Fließtext im Stil der Vorlage.",
  ],
  "First point": ["Első pont", "Første punkt", "Erster Punkt"],
  "Second point": ["Második pont", "Andet punkt", "Zweiter Punkt"],
  "Headings, lists, the page setup, the header and the footer come from the template.": [
    "A címsorok, a felsorolások, az oldalbeállítás, az élőfej és az élőláb a sablonból jönnek.",
    "Overskrifter, lister, sideopsætning, sidehoved og sidefod kommer fra skabelonen.",
    "Überschriften, Listen, Seiteneinrichtung, Kopf- und Fußzeile stammen aus der Vorlage.",
  ],
  "Word template": ["Word-sablon", "Word-skabelon", "Word-Vorlage"],
  "The built-in look is used again.": [
    "Ismét a beépített megjelenés érvényes.",
    "Det indbyggede udseende bruges igen.",
    "Es wird wieder das eingebaute Aussehen verwendet.",
  ],
  "Use the built-in look": [
    "Beépített megjelenés használata",
    "Brug det indbyggede udseende",
    "Eingebautes Aussehen verwenden",
  ],
  "Uploaded. Download the sample to check it, then activate it.": [
    "Feltöltve. Töltse le a mintát ellenőrzésre, majd aktiválja.",
    "Uploadet. Hent eksemplet for at kontrollere det, og aktivér det derefter.",
    "Hochgeladen. Laden Sie das Beispiel zur Prüfung herunter und aktivieren Sie die Vorlage dann.",
  ],
  "Upload a Word template": [
    "Word-sablon feltöltése",
    "Upload en Word-skabelon",
    "Word-Vorlage hochladen",
  ],
  "A Word document or template (.docx, .dotx) gives its styles, fonts, page setup, headers and footers (with the logo) to every Word file the AI Box writes. Its text is not used. Files with macros, embedded objects or linked content are refused.":
    [
      "Egy Word-dokumentum vagy -sablon (.docx, .dotx) adja a stílusait, betűtípusait, oldalbeállítását, élőfejét és élőlábát (a logóval együtt) minden Word-fájlnak, amelyet az AI Box készít. A szövegét nem használja. A makrót, beágyazott objektumot vagy csatolt tartalmat tartalmazó fájlokat elutasítja.",
      "Et Word-dokument eller en Word-skabelon (.docx, .dotx) giver sine typografier, skrifttyper, sideopsætning, sidehoveder og sidefødder (med logoet) til alle Word-filer, som AI Boxen skriver. Teksten bruges ikke. Filer med makroer, indlejrede objekter eller sammenkædet indhold afvises.",
      "Ein Word-Dokument oder eine Word-Vorlage (.docx, .dotx) gibt seine Formatvorlagen, Schriftarten, Seiteneinrichtung, Kopf- und Fußzeilen (mit dem Logo) an jede Word-Datei weiter, die die AI Box erstellt. Der Text wird nicht verwendet. Dateien mit Makros, eingebetteten Objekten oder verknüpften Inhalten werden abgelehnt.",
    ],
  "In use": ["Használatban", "I brug", "In Verwendung"],
  "Built-in look": ["Beépített megjelenés", "Indbygget udseende", "Eingebautes Aussehen"],
  "Sample of the current look": [
    "Minta a jelenlegi megjelenésből",
    "Eksempel på det nuværende udseende",
    "Beispiel des aktuellen Aussehens",
  ],
  File: ["Fájl", "Fil", "Datei"],
  Uploaded: ["Feltöltve", "Uploadet", "Hochgeladen"],
  "What it gives": ["Mit ad", "Hvad den giver", "Was sie liefert"],
  Sample: ["Minta", "Eksempel", "Beispiel"],
  "Activated: every new Word file uses this template.": [
    "Aktiválva: minden új Word-fájl ezt a sablont használja.",
    "Aktiveret: alle nye Word-filer bruger denne skabelon.",
    "Aktiviert: Jede neue Word-Datei verwendet diese Vorlage.",
  ],
  Activate: ["Aktiválás", "Aktivér", "Aktivieren"],
  "(empty column)": ["(üres oszlop)", "(tom kolonne)", "(leere Spalte)"],
  "Spreadsheet columns": ["Táblázat oszlopai", "Regnearkets kolonner", "Tabellenspalten"],
  "The default columns are used again.": [
    "Ismét az alapértelmezett oszlopok érvényesek.",
    "Standardkolonnerne bruges igen.",
    "Es werden wieder die Standardspalten verwendet.",
  ],
  "Use the default columns": [
    "Alapértelmezett oszlopok használata",
    "Brug standardkolonnerne",
    "Standardspalten verwenden",
  ],
  "Check the matched columns, then save.": [
    "Ellenőrizze a megfeleltetett oszlopokat, majd mentse.",
    "Kontrollér de matchede kolonner, og gem derefter.",
    "Prüfen Sie die zugeordneten Spalten und speichern Sie dann.",
  ],
  "Read a sample spreadsheet": [
    "Mintatáblázat beolvasása",
    "Indlæs et eksempelregneark",
    "Beispieltabelle einlesen",
  ],
  "The investigation table (XLSX) can follow your own column order and header texts. From a sample spreadsheet, the first row with text is read as the header and each header is matched to a column. An empty column stays empty for entry by hand. Which personal data a row shows does not change.":
    [
      "A vizsgálati tábla (XLSX) követheti a saját oszlopsorrendjüket és fejlécszövegeiket. A mintatáblázat első, szöveget tartalmazó sora lesz a fejléc, és minden fejléc egy oszlophoz rendelődik. Az üres oszlop üresen marad a kézi kitöltéshez. Az, hogy egy sor milyen személyes adatokat mutat, nem változik.",
      "Undersøgelsestabellen (XLSX) kan følge jeres egen kolonnerækkefølge og overskrifter. Fra et eksempelregneark læses den første række med tekst som overskrift, og hver overskrift matches med en kolonne. En tom kolonne forbliver tom til manuel udfyldning. Hvilke personoplysninger en række viser, ændres ikke.",
      "Die Untersuchungstabelle (XLSX) kann Ihrer eigenen Spaltenreihenfolge und Ihren Überschriften folgen. Aus einer Beispieltabelle wird die erste Zeile mit Text als Kopfzeile gelesen, und jede Überschrift wird einer Spalte zugeordnet. Eine leere Spalte bleibt für die manuelle Eingabe leer. Welche personenbezogenen Daten eine Zeile zeigt, ändert sich nicht.",
    ],
  "Set by {user}, {time}": [
    "Beállította: {user}, {time}",
    "Angivet af {user}, {time}",
    "Festgelegt von {user}, {time}",
  ],
  "The default columns are used.": [
    "Az alapértelmezett oszlopok érvényesek.",
    "Standardkolonnerne bruges.",
    "Es werden die Standardspalten verwendet.",
  ],
  "Header text": ["Fejlécszöveg", "Overskrift", "Überschrift"],
  Content: ["Tartalom", "Indhold", "Inhalt"],
  Width: ["Szélesség", "Bredde", "Breite"],
  required: ["kötelező", "påkrævet", "erforderlich"],
  "Add column": ["Oszlop hozzáadása", "Tilføj kolonne", "Spalte hinzufügen"],
  "Saved.": ["Mentve.", "Gemt.", "Gespeichert."],
  "{n} of {m} characters": ["{n} / {m} karakter", "{n} af {m} tegn", "{n} von {m} Zeichen"],
  Term: ["Kifejezés", "Begreb", "Begriff"],
  Meaning: ["Jelentés", "Betydning", "Bedeutung"],
  "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR): every file has the built-in look.":
    [
      "Ezen az AI Boxon nincs beállítva sablonmappa (ADAPTER_TEMPLATES_DIR): minden fájl a beépített megjelenést kapja.",
      "Der er ingen skabelonmappe konfigureret på denne AI Box (ADAPTER_TEMPLATES_DIR): alle filer får det indbyggede udseende.",
      "Auf dieser AI Box ist kein Vorlagenordner eingerichtet (ADAPTER_TEMPLATES_DIR): Jede Datei erhält das eingebaute Aussehen.",
    ],
  "The template settings cannot be read; the built-in look is used.": [
    "A sablonbeállítások nem olvashatók; a beépített megjelenés érvényes.",
    "Skabelonindstillingerne kan ikke læses; det indbyggede udseende bruges.",
    "Die Vorlageneinstellungen können nicht gelesen werden; das eingebaute Aussehen wird verwendet.",
  ],
  "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR).": [
    "Ezen az AI Boxon nincs beállítva sablonmappa (ADAPTER_TEMPLATES_DIR).",
    "Der er ingen skabelonmappe konfigureret på denne AI Box (ADAPTER_TEMPLATES_DIR).",
    "Auf dieser AI Box ist kein Vorlagenordner eingerichtet (ADAPTER_TEMPLATES_DIR).",
  ],
  "The templates cannot be saved on the AI Box.": [
    "A sablonok nem menthetők az AI Boxon.",
    "Skabelonerne kan ikke gemmes på AI Boxen.",
    "Die Vorlagen können auf der AI Box nicht gespeichert werden.",
  ],
  "The file is too large.": ["A fájl túl nagy.", "Filen er for stor.", "Die Datei ist zu groß."],
  "This is not a Word document or template (.docx, .dotx).": [
    "Ez nem Word-dokumentum vagy -sablon (.docx, .dotx).",
    "Dette er ikke et Word-dokument eller en Word-skabelon (.docx, .dotx).",
    "Dies ist kein Word-Dokument und keine Word-Vorlage (.docx, .dotx).",
  ],
  "This is not an Excel workbook (.xlsx).": [
    "Ez nem Excel-munkafüzet (.xlsx).",
    "Dette er ikke en Excel-projektmappe (.xlsx).",
    "Dies ist keine Excel-Arbeitsmappe (.xlsx).",
  ],
  "The file contains macros. Save it as a .docx or .dotx without macros.": [
    "A fájl makrókat tartalmaz. Mentse makrók nélküli .docx vagy .dotx formátumban.",
    "Filen indeholder makroer. Gem den som .docx eller .dotx uden makroer.",
    "Die Datei enthält Makros. Speichern Sie sie als .docx oder .dotx ohne Makros.",
  ],
  "The file refers to content outside itself (a linked picture, a file or network path). Embed the pictures and remove such links.":
    [
      "A fájl külső tartalomra hivatkozik (csatolt kép, fájl- vagy hálózati útvonal). Ágyazza be a képeket, és távolítsa el az ilyen hivatkozásokat.",
      "Filen henviser til indhold uden for sig selv (et sammenkædet billede, en fil- eller netværkssti). Indlejr billederne, og fjern sådanne henvisninger.",
      "Die Datei verweist auf Inhalte außerhalb ihrer selbst (ein verknüpftes Bild, einen Datei- oder Netzwerkpfad). Betten Sie die Bilder ein und entfernen Sie solche Verweise.",
    ],
  "The header, footer or styles contain something the AI Box does not take over (an embedded object, a chart, a DTD).":
    [
      "Az élőfej, az élőláb vagy a stílusok olyat tartalmaznak, amit az AI Box nem vesz át (beágyazott objektum, diagram, DTD).",
      "Sidehovedet, sidefoden eller typografierne indeholder noget, som AI Boxen ikke overtager (et indlejret objekt, et diagram, en DTD).",
      "Kopfzeile, Fußzeile oder Formatvorlagen enthalten etwas, das die AI Box nicht übernimmt (ein eingebettetes Objekt, ein Diagramm, eine DTD).",
    ],
  "A header or footer contains a field that can fetch content. Only page numbers, dates and document properties are allowed.":
    [
      "Egy élőfej vagy élőláb olyan mezőt tartalmaz, amely tartalmat tölthet be. Csak oldalszám, dátum és dokumentumtulajdonság megengedett.",
      "Et sidehoved eller en sidefod indeholder et felt, der kan hente indhold. Kun sidetal, datoer og dokumentegenskaber er tilladt.",
      "Eine Kopf- oder Fußzeile enthält ein Feld, das Inhalte abrufen kann. Erlaubt sind nur Seitenzahlen, Datumsangaben und Dokumenteigenschaften.",
    ],
  "A picture is not PNG, JPEG, GIF, BMP, TIFF, EMF, WMF or SVG, or not what its name says.": [
    "Egy kép nem PNG, JPEG, GIF, BMP, TIFF, EMF, WMF vagy SVG, vagy nem az, aminek a neve mutatja.",
    "Et billede er ikke PNG, JPEG, GIF, BMP, TIFF, EMF, WMF eller SVG, eller det er ikke det, navnet angiver.",
    "Ein Bild ist nicht PNG, JPEG, GIF, BMP, TIFF, EMF, WMF oder SVG oder nicht das, was sein Name angibt.",
  ],
  "The file is built in an unusual way. Open it in Word and save it again.": [
    "A fájl szokatlan felépítésű. Nyissa meg Wordben, és mentse újra.",
    "Filen er opbygget på en usædvanlig måde. Åbn den i Word, og gem den igen.",
    "Die Datei ist ungewöhnlich aufgebaut. Öffnen Sie sie in Word und speichern Sie sie erneut.",
  ],
  "The file is damaged or incomplete.": [
    "A fájl sérült vagy hiányos.",
    "Filen er beskadiget eller ufuldstændig.",
    "Die Datei ist beschädigt oder unvollständig.",
  ],
  "No header row was found on the first sheet.": [
    "Az első munkalapon nem található fejlécsor.",
    "Der blev ikke fundet nogen overskriftsrække på det første ark.",
    "Auf dem ersten Blatt wurde keine Kopfzeile gefunden.",
  ],
  "The header row has too many columns.": [
    "A fejlécsorban túl sok oszlop van.",
    "Overskriftsrækken har for mange kolonner.",
    "Die Kopfzeile hat zu viele Spalten.",
  ],
  "The virus scanner found malware in the file. It was not kept.": [
    "A víruskereső kártevőt talált a fájlban. A fájl nem került mentésre.",
    "Virusscanneren fandt malware i filen. Den blev ikke gemt.",
    "Der Virenscanner hat Schadsoftware in der Datei gefunden. Sie wurde nicht behalten.",
  ],
  "The virus scanner is not available, so the file cannot be checked. Try again later.": [
    "A víruskereső nem érhető el, így a fájl nem ellenőrizhető. Próbálja újra később.",
    "Virusscanneren er ikke tilgængelig, så filen kan ikke kontrolleres. Prøv igen senere.",
    "Der Virenscanner ist nicht verfügbar, daher kann die Datei nicht geprüft werden. Versuchen Sie es später erneut.",
  ],
  "The virus scanner could not check the file.": [
    "A víruskereső nem tudta ellenőrizni a fájlt.",
    "Virusscanneren kunne ikke kontrollere filen.",
    "Der Virenscanner konnte die Datei nicht prüfen.",
  ],
  "The column layout is not valid.": [
    "Az oszlopkiosztás érvénytelen.",
    "Kolonnelayoutet er ikke gyldigt.",
    "Das Spaltenlayout ist ungültig.",
  ],
  "The upload did not arrive completely. Try again.": [
    "A feltöltés nem érkezett meg teljesen. Próbálja újra.",
    "Uploaden kom ikke helt frem. Prøv igen.",
    "Der Upload ist nicht vollständig angekommen. Versuchen Sie es erneut.",
  ],
  "Word template uploaded": [
    "Word-sablon feltöltve",
    "Word-skabelon uploadet",
    "Word-Vorlage hochgeladen",
  ],
  "Template refused": ["Sablon elutasítva", "Skabelon afvist", "Vorlage abgelehnt"],
  "Word template activated": [
    "Word-sablon aktiválva",
    "Word-skabelon aktiveret",
    "Word-Vorlage aktiviert",
  ],
  "Spreadsheet columns saved": [
    "Táblázatoszlopok mentve",
    "Regnearkskolonner gemt",
    "Tabellenspalten gespeichert",
  ],
  "Organisation card saved": [
    "Szervezeti kártya mentve",
    "Organisationskort gemt",
    "Organisationskarte gespeichert",
  ],
  // ---- Relationship analysis: profile suggestions (E26e) ----
  "Suggestions from the documents": [
    "Javaslatok a dokumentumokból",
    "Forslag fra dokumenterne",
    "Vorschläge aus den Dokumenten",
  ],
  "The profile would not be valid:": [
    "A profil nem lenne érvényes:",
    "Profilen ville ikke være gyldig:",
    "Das Profil wäre nicht gültig:",
  ],
  "Accept at least one suggestion.": [
    "Fogadjon el legalább egy javaslatot.",
    "Acceptér mindst ét forslag.",
    "Nehmen Sie mindestens einen Vorschlag an.",
  ],
  "Saved as a new version. New documents are read with it at once; the others when they are processed again (Processing tab).":
    [
      "Új verzióként mentve. Az új dokumentumok azonnal ezzel készülnek, a többiek az újrafeldolgozáskor (Feldolgozás fül).",
      "Gemt som ny version. Nye dokumenter læses straks med den, de øvrige når de behandles igen (fanen Behandling).",
      "Als neue Version gespeichert. Neue Dokumente werden sofort damit gelesen, die übrigen bei der erneuten Verarbeitung (Reiter Verarbeitung).",
    ],
  "New relation type: {id}": [
    "Új kapcsolattípus: {id}",
    "Ny relationstype: {id}",
    "Neuer Beziehungstyp: {id}",
  ],
  "{relation}: new words {words}": [
    "{relation}: új kifejezések: {words}",
    "{relation}: nye ord: {words}",
    "{relation}: neue Begriffe: {words}",
  ],
  "New identifier kind with a pattern: {id}": [
    "Új azonosítófajta mintával: {id}",
    "Ny identifikatortype med et mønster: {id}",
    "Neue Kennungsart mit Muster: {id}",
  ],
  "New pattern for {id}": ["Új minta ehhez: {id}", "Nyt mønster for {id}", "Neues Muster für {id}"],
  "Links the extraction could only label because no relation type fitted, and identifiers no pattern knows, counted over the documents you may see. Accept what fits; nothing changes until you save the new version.":
    [
      "Azok a kapcsolatok, amelyeket a feldolgozás csak felcímkézni tudott, mert egyik kapcsolattípus sem illett rájuk, és azok az azonosítók, amelyeket egyik minta sem ismer – az Ön számára látható dokumentumok alapján. Fogadja el, ami illik; amíg nem menti az új verziót, semmi sem változik.",
      "Forbindelser, som udtrækningen kun kunne mærke, fordi ingen relationstype passede, og identifikatorer, som intet mønster kender – talt over de dokumenter, du kan se. Acceptér det, der passer; intet ændres, før du gemmer den nye version.",
      "Verbindungen, die die Extraktion nur beschriften konnte, weil kein Beziehungstyp passte, und Kennungen, die kein Muster kennt – gezählt über die Dokumente, die Sie sehen dürfen. Nehmen Sie an, was passt; nichts ändert sich, bevor Sie die neue Version speichern.",
    ],
  "Looking for suggestions, this can take a few minutes…": [
    "Javaslatok keresése, ez néhány percig tarthat…",
    "Leder efter forslag, det kan tage et par minutter…",
    "Vorschläge werden gesucht, das kann einige Minuten dauern…",
  ],
  "Look for suggestions": ["Javaslatok keresése", "Find forslag", "Vorschläge suchen"],
  "The language model was not available: name the new types yourself.": [
    "A nyelvi modell nem volt elérhető: az új típusokat Önnek kell elneveznie.",
    "Sprogmodellen var ikke tilgængelig: navngiv selv de nye typer.",
    "Das Sprachmodell war nicht verfügbar: Benennen Sie die neuen Typen selbst.",
  ],
  "Only the first part of the graph was examined; run it again after saving.": [
    "Csak a gráf első része került vizsgálatra; mentés után futtassa újra.",
    "Kun den første del af grafen blev undersøgt; kør det igen efter at have gemt.",
    "Nur der erste Teil des Graphen wurde untersucht; führen Sie es nach dem Speichern erneut aus.",
  ],
  "Already in the profile: these links come from documents read with an older profile, and reprocessing them types the links.":
    [
      "Már a profilban van: ezek a kapcsolatok régebbi profillal feldolgozott dokumentumokból valók; az újrafeldolgozás típust ad nekik.",
      "Allerede i profilen: disse forbindelser stammer fra dokumenter læst med en ældre profil, og genbehandling giver dem en type.",
      "Bereits im Profil: Diese Verbindungen stammen aus Dokumenten, die mit einem älteren Profil gelesen wurden; die erneute Verarbeitung gibt ihnen einen Typ.",
    ],
  "{n} links, {m} documents to reprocess": [
    "{n} kapcsolat, {m} újrafeldolgozandó dokumentum",
    "{n} forbindelser, {m} dokumenter at genbehandle",
    "{n} Verbindungen, {m} erneut zu verarbeitende Dokumente",
  ],
  "No suggestions: the profile covers what the extraction found.": [
    "Nincs javaslat: a profil lefedi, amit a feldolgozás talált.",
    "Ingen forslag: profilen dækker det, udtrækningen fandt.",
    "Keine Vorschläge: Das Profil deckt ab, was die Extraktion gefunden hat.",
  ],
  Accept: ["Elfogadás", "Acceptér", "Annehmen"],
  "{n} links in {m} documents": [
    "{n} kapcsolat {m} dokumentumban",
    "{n} forbindelser i {m} dokumenter",
    "{n} Verbindungen in {m} Dokumenten",
  ],
  "{n} values in {m} documents": [
    "{n} érték {m} dokumentumban",
    "{n} værdier i {m} dokumenter",
    "{n} Werte in {m} Dokumenten",
  ],
  "suggested by the model": [
    "a modell javaslata",
    "foreslået af modellen",
    "vom Modell vorgeschlagen",
  ],
  "to be named": ["elnevezendő", "skal navngives", "noch zu benennen"],
  "What to do": ["Teendő", "Hvad skal ske", "Was tun"],
  "New relation type": ["Új kapcsolattípus", "Ny relationstype", "Neuer Beziehungstyp"],
  "Word for an existing type": [
    "Meglévő típus kifejezése",
    "Ord for en eksisterende type",
    "Begriff für einen vorhandenen Typ",
  ],
  "Not a relation type": ["Nem kapcsolattípus", "Ikke en relationstype", "Kein Beziehungstyp"],
  "New identifier kind": ["Új azonosítófajta", "Ny identifikatortype", "Neue Kennungsart"],
  "Pattern of an existing kind": [
    "Meglévő fajta mintája",
    "Mønster for en eksisterende type",
    "Muster einer vorhandenen Art",
  ],
  "Not an identifier": ["Nem azonosító", "Ikke en identifikator", "Keine Kennung"],
  "Relation type": ["Kapcsolattípus", "Relationstype", "Beziehungstyp"],
  "Identifier kind": ["Azonosítófajta", "Identifikatortype", "Kennungsart"],
  Id: ["Azonosító", "Id", "Id"],
  "Pattern (regular expression)": [
    "Minta (reguláris kifejezés)",
    "Mønster (regulært udtryk)",
    "Muster (regulärer Ausdruck)",
  ],
  Words: ["Kifejezések", "Ord", "Begriffe"],
  "Most of these links join kinds this type does not allow; they would stay generic.": [
    "E kapcsolatok többsége olyan fajtákat köt össze, amelyeket ez a típus nem enged meg; általánosak maradnának.",
    "De fleste af disse forbindelser forbinder typer, som denne type ikke tillader; de ville forblive generelle.",
    "Die meisten dieser Verbindungen verbinden Arten, die dieser Typ nicht zulässt; sie blieben allgemein.",
  ],
  "Apply the accepted ones": [
    "Elfogadottak alkalmazása",
    "Anvend de accepterede",
    "Angenommene anwenden",
  ],
  "Version {v} would change:": [
    "A(z) {v}. verzió változásai:",
    "Version {v} ville ændre:",
    "Version {v} würde ändern:",
  ],
  "Valid {from} – {to}": [
    "Érvényes: {from} – {to}",
    "Gyldig {from} – {to}",
    "Gültig {from} – {to}",
  ],
  "Valid from {date}": ["Érvényes ettől: {date}", "Gyldig fra {date}", "Gültig ab {date}"],
  "Valid until {date}": ["Érvényes eddig: {date}", "Gyldig til {date}", "Gültig bis {date}"],
  "From {path}, page {page}": [
    "Forrás: {path}, {page}. oldal",
    "Fra {path}, side {page}",
    "Aus {path}, Seite {page}",
  ],
  "From {path}": ["Forrás: {path}", "Fra {path}", "Aus {path}"],
  "Replaces an earlier value": [
    "Korábbi értéket vált fel",
    "Erstatter en tidligere værdi",
    "Ersetzt einen früheren Wert",
  ],
  "Approved: the assistant uses it from now on.": [
    "Jóváhagyva: az asszisztens mostantól használja.",
    "Godkendt: assistenten bruger det fra nu af.",
    "Freigegeben: Der Assistent verwendet es ab jetzt.",
  ],
  Approve: ["Jóváhagyás", "Godkend", "Freigeben"],
  "Expired: the assistant no longer uses it.": [
    "Lejárt: az asszisztens már nem használja.",
    "Udløbet: assistenten bruger det ikke længere.",
    "Abgelaufen: Der Assistent verwendet es nicht mehr.",
  ],
  Expire: ["Lejárttá tétel", "Lad udløbe", "Ablaufen lassen"],
  "Archived.": ["Archiválva.", "Arkiveret.", "Archiviert."],
  Archive: ["Archiválás", "Arkivér", "Archivieren"],
  "Reopened as a draft.": [
    "Újra piszkozat lett.",
    "Genåbnet som kladde.",
    "Wieder als Entwurf geöffnet.",
  ],
  "Reopen as draft": ["Újranyitás piszkozatként", "Genåbn som kladde", "Als Entwurf wieder öffnen"],
  History: ["Előzmények", "Historik", "Verlauf"],
  "Edit fact": ["Tény szerkesztése", "Rediger fakta", "Fakt bearbeiten"],
  "New fact": ["Új tény", "Ny fakta", "Neuer Fakt"],
  "This fact is in effect. Saving makes a draft; the current value stays in use until you approve the draft.":
    [
      "Ez a tény hatályos. A mentés piszkozatot hoz létre; a jelenlegi érték a piszkozat jóváhagyásáig használatban marad.",
      "Denne fakta er gældende. Når du gemmer, oprettes en kladde; den nuværende værdi bruges, indtil du godkender kladden.",
      "Dieser Fakt ist gültig. Beim Speichern entsteht ein Entwurf; der aktuelle Wert bleibt in Gebrauch, bis Sie den Entwurf freigeben.",
    ],
  Field: ["Mező", "Felt", "Feld"],
  "Name (optional)": ["Név (nem kötelező)", "Navn (valgfrit)", "Name (optional)"],
  "For example the name of the unit, the role, the policy or the term.": [
    "Például a szervezeti egység, a szerepkör, a szabályzat vagy a fogalom neve.",
    "For eksempel navnet på enheden, rollen, politikken eller begrebet.",
    "Zum Beispiel der Name der Einheit, der Rolle, der Richtlinie oder des Begriffs.",
  ],
  Value: ["Érték", "Værdi", "Wert"],
  "A user gets the fact only when their clearance reaches this level.": [
    "A felhasználó csak akkor kapja meg a tényt, ha a jogosultsági szintje eléri ezt a szintet.",
    "En bruger får kun denne fakta, når vedkommendes sikkerhedsniveau når dette niveau.",
    "Ein Benutzer erhält den Fakt nur, wenn seine Freigabestufe diese Stufe erreicht.",
  ],
  "Valid from": ["Érvényes ettől", "Gyldig fra", "Gültig ab"],
  "History of the fact": ["A tény előzményei", "Faktaens historik", "Verlauf des Fakts"],
  "No history.": ["Nincsenek előzmények.", "Ingen historik.", "Kein Verlauf."],
  "Makes a draft with this content.": [
    "Piszkozatot készít ezzel a tartalommal.",
    "Opretter en kladde med dette indhold.",
    "Erstellt einen Entwurf mit diesem Inhalt.",
  ],
  Restore: ["Visszaállítás", "Gendan", "Wiederherstellen"],
  "A reading is already in progress.": [
    "Már folyamatban van egy beolvasás.",
    "En læsning er allerede i gang.",
    "Es läuft bereits ein Einlesen.",
  ],
  "Waiting for the model…": [
    "Várakozás a modellre…",
    "Venter på modellen…",
    "Warten auf das Modell…",
  ],
  "Reading: {done} of {n} documents, {p} proposals so far": [
    "Beolvasás: {done}/{n} dokumentum, eddig {p} javaslat",
    "Læser: {done} af {n} dokumenter, {p} forslag indtil nu",
    "Einlesen: {done} von {n} Dokumenten, bisher {p} Vorschläge",
  ],
  "Finished: {p} new proposals from {n} documents.": [
    "Kész: {p} új javaslat {n} dokumentumból.",
    "Færdig: {p} nye forslag fra {n} dokumenter.",
    "Fertig: {p} neue Vorschläge aus {n} Dokumenten.",
  ],
  "Stopped: {p} new proposals.": [
    "Leállítva: {p} új javaslat.",
    "Stoppet: {p} nye forslag.",
    "Angehalten: {p} neue Vorschläge.",
  ],
  "The reading failed.": [
    "A beolvasás nem sikerült.",
    "Læsningen mislykkedes.",
    "Das Einlesen ist fehlgeschlagen.",
  ],
  "Read documents": ["Dokumentumok beolvasása", "Læs dokumenter", "Dokumente einlesen"],
  "Pick documents the assistant should read, for example the rules of organisation and operation, a policy or a glossary. What it finds becomes drafts you review; nothing is used until you approve it.":
    [
      "Válassza ki, mely dokumentumokat olvassa be az asszisztens, például a szervezeti és működési szabályzatot, egy szabályzatot vagy egy fogalomtárat. A talált adatokból piszkozatok lesznek, amelyeket Ön ellenőriz; semmi sem kerül használatba a jóváhagyása nélkül.",
      "Vælg de dokumenter, assistenten skal læse, for eksempel forretningsorden, en politik eller en ordliste. Det, den finder, bliver til kladder, som du gennemgår; intet bruges, før du godkender det.",
      "Wählen Sie die Dokumente, die der Assistent einlesen soll, zum Beispiel die Geschäftsordnung, eine Richtlinie oder ein Glossar. Was er findet, wird zu Entwürfen, die Sie prüfen; nichts wird verwendet, bevor Sie es freigeben.",
    ],
  "Could not be read: {list}": [
    "Nem sikerült beolvasni: {list}",
    "Kunne ikke læses: {list}",
    "Konnte nicht eingelesen werden: {list}",
  ],
  "Search documents": ["Dokumentumok keresése", "Søg i dokumenter", "Dokumente suchen"],
  "No documents found.": [
    "Nincs találat.",
    "Ingen dokumenter fundet.",
    "Keine Dokumente gefunden.",
  ],
  "This app has no indexed document you may read. A reading uses the documents of this app only: the documents of another AI app are read on its own administration page.":
    [
      "Ebben az alkalmazásban nincs olyan indexelt dokumentum, amelyet olvashat. A beolvasás csak ennek az alkalmazásnak a dokumentumait használja: egy másik AI-alkalmazás dokumentumait annak saját adminisztrációs felületén lehet beolvasni.",
      "Denne app har ingen indekserede dokumenter, som du må læse. En indlæsning bruger kun denne apps dokumenter: en anden AI-apps dokumenter indlæses på dens egen administrationsside.",
      "Diese App hat kein indiziertes Dokument, das Sie lesen dürfen. Das Einlesen verwendet nur die Dokumente dieser App: Die Dokumente einer anderen KI-App werden auf deren eigener Verwaltungsseite eingelesen.",
    ],
  "Every AI app of this box (e.g. the Matrix AI and the Office AI) uses this one company profile: a change made here applies to all of them, and the administrator of each app may edit it.":
    [
      "A box minden AI-alkalmazása (pl. a Matrix AI és az Office AI) ezt az egy cégprofilt használja: az itt végzett módosítás mindegyikre érvényes, és bármelyik alkalmazás adminisztrátora szerkesztheti.",
      "Alle AI-apps på denne boks (f.eks. Matrix AI og Office AI) bruger denne ene virksomhedsprofil: en ændring her gælder for dem alle, og administratoren af hver app kan redigere den.",
      "Alle KI-Apps dieser Box (z. B. Matrix AI und Office AI) verwenden dieses eine Unternehmensprofil: Eine Änderung hier gilt für alle, und der Administrator jeder App kann es bearbeiten.",
    ],
  "{n} of {m} documents selected": [
    "{n}/{m} dokumentum kiválasztva",
    "{n} af {m} dokumenter valgt",
    "{n} von {m} Dokumenten ausgewählt",
  ],
  "Read the selected documents": [
    "A kiválasztottak beolvasása",
    "Læs de valgte dokumenter",
    "Ausgewählte Dokumente einlesen",
  ],
  "Company profile": ["Cégprofil", "Virksomhedsprofil", "Unternehmensprofil"],
  "The company profile tells the assistant and the agents who your organisation is: its details, units, roles, policies, style and terms. It is background only: answers still cite your documents alone. Only facts in effect are used, and each user gets them up to their clearance.":
    [
      "A cégprofil megmutatja az asszisztensnek és az ügynököknek, ki az Ön szervezete: adatait, egységeit, szerepköreit, szabályzatait, stílusát és fogalmait. Csak háttérinformáció: a válaszok továbbra is kizárólag az Ön dokumentumaira hivatkoznak. Csak a hatályos tények kerülnek felhasználásra, és minden felhasználó csak a jogosultsági szintjéig kapja meg őket.",
      "Virksomhedsprofilen fortæller assistenten og agenterne, hvem din organisation er: oplysninger, enheder, roller, politikker, stil og begreber. Den er kun baggrund: svar henviser stadig kun til dine dokumenter. Kun gældende fakta bruges, og hver bruger får dem op til sit sikkerhedsniveau.",
      "Das Unternehmensprofil sagt dem Assistenten und den Agenten, wer Ihre Organisation ist: Angaben, Einheiten, Rollen, Richtlinien, Stil und Begriffe. Es ist nur Hintergrund: Antworten zitieren weiterhin nur Ihre Dokumente. Nur gültige Fakten werden verwendet, und jeder Benutzer erhält sie bis zu seiner Freigabestufe.",
    ],
  "{n} in effect, {d} waiting for approval": [
    "{n} hatályos, {d} jóváhagyásra vár",
    "{n} gældende, {d} venter på godkendelse",
    "{n} gültig, {d} warten auf Freigabe",
  ],
  "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR), so the company profile cannot be kept.":
    [
      "Ezen az AI Boxon nincs sablonmappa beállítva (ADAPTER_TEMPLATES_DIR), ezért a cégprofil nem tárolható.",
      "Der er ikke konfigureret en skabelonmappe på denne AI Box (ADAPTER_TEMPLATES_DIR), så virksomhedsprofilen kan ikke gemmes.",
      "Auf dieser AI Box ist kein Vorlagenordner konfiguriert (ADAPTER_TEMPLATES_DIR), daher kann das Unternehmensprofil nicht gespeichert werden.",
    ],
  "The company profile cannot be read; the assistant gets no company background until it is fixed.":
    [
      "A cégprofil nem olvasható; amíg nem javítják, az asszisztens nem kap céges háttérinformációt.",
      "Virksomhedsprofilen kan ikke læses; assistenten får ingen virksomhedsbaggrund, før det er rettet.",
      "Das Unternehmensprofil kann nicht gelesen werden; der Assistent erhält keinen Unternehmenshintergrund, bis es behoben ist.",
    ],
  "Waiting for approval": ["Jóváhagyásra vár", "Venter på godkendelse", "Wartet auf Freigabe"],
  "Show expired and archived facts too": [
    "A lejárt és archivált tények is látszódjanak",
    "Vis også udløbne og arkiverede fakta",
    "Auch abgelaufene und archivierte Fakten anzeigen",
  ],
  Add: ["Hozzáadás", "Tilføj", "Hinzufügen"],
  "No facts yet.": ["Még nincsenek tények.", "Endnu ingen fakta.", "Noch keine Fakten."],
  "Saved as a draft. Approve it to use it.": [
    "Piszkozatként mentve. Jóváhagyás után kerül használatba.",
    "Gemt som kladde. Godkend den for at bruge den.",
    "Als Entwurf gespeichert. Geben Sie ihn frei, um ihn zu verwenden.",
  ],
  "Restored as a draft. Approve it to use it.": [
    "Piszkozatként visszaállítva. Jóváhagyás után kerül használatba.",
    "Gendannet som kladde. Godkend den for at bruge den.",
    "Als Entwurf wiederhergestellt. Geben Sie ihn frei, um ihn zu verwenden.",
  ],
  "Delete this fact?": ["Törli ezt a tényt?", "Slet denne fakta?", "Diesen Fakt löschen?"],
  "Deleted.": ["Törölve.", "Slettet.", "Gelöscht."],
  "The deletion is recorded in the history of the profile.": [
    "A törlés bekerül a profil előzményeibe.",
    "Sletningen registreres i profilens historik.",
    "Das Löschen wird im Verlauf des Profils festgehalten.",
  ],
  Draft: ["Piszkozat", "Kladde", "Entwurf"],
  "In effect": ["Hatályos", "Gældende", "Gültig"],
  Expired: ["Lejárt", "Udløbet", "Abgelaufen"],
  Archived: ["Archivált", "Arkiveret", "Archiviert"],
  Created: ["Létrehozva", "Oprettet", "Erstellt"],
  Edited: ["Szerkesztve", "Redigeret", "Bearbeitet"],
  "State changed": ["Állapot módosítva", "Status ændret", "Status geändert"],
  "Proposed from a document": [
    "Dokumentumból javasolva",
    "Foreslået ud fra et dokument",
    "Aus einem Dokument vorgeschlagen",
  ],
  "Taken over from the organisation card": [
    "Átvéve a szervezeti kártyáról",
    "Overtaget fra organisationskortet",
    "Von der Organisationskarte übernommen",
  ],
  "Setting changed": ["Beállítás módosítva", "Indstilling ændret", "Einstellung geändert"],
  "Case numbers, questions and tasks": [
    "Ügyszámok, kérdések és feladatok",
    "Sagsnumre, spørgsmål og opgaver",
    "Aktenzeichen, Fragen und Aufgaben",
  ],
  "Case numbers": ["Ügyszámok", "Sagsnumre", "Aktenzeichen"],
  "No template folder is configured on this AI Box (ADAPTER_TEMPLATES_DIR), so there is no case numbering: users type the case number freely.": [
    "Ezen az AI Boxon nincs sablonmappa beállítva (ADAPTER_TEMPLATES_DIR), ezért nincs ügyszámozás: a felhasználók szabadon írják be az ügyszámot.",
    "Der er ikke angivet nogen skabelonmappe på denne AI Box (ADAPTER_TEMPLATES_DIR), så der er ingen sagsnummerering: brugerne skriver sagsnummeret frit.",
    "Auf dieser AI Box ist kein Vorlagenordner eingerichtet (ADAPTER_TEMPLATES_DIR), daher gibt es keine Aktenzeichen-Nummerierung: Die Benutzer geben das Aktenzeichen frei ein.",
  ],
  "Administrator tip: the box can number cases automatically. Set it under Administration › Case numbers.": [
    "Adminisztrátori tipp: a box automatikusan is számozhatja az ügyeket. A beállítás helye: Adminisztráció › Ügyszámok.",
    "Tip til administratoren: boksen kan nummerere sager automatisk. Indstil det under Administration › Sagsnumre.",
    "Tipp für Administratoren: Die Box kann Fälle automatisch nummerieren. Einstellung unter Administration › Aktenzeichen.",
  ],
  "Case reference required for questions and tasks": [
    "Feladat/kérdés kötelező ügyszámmal",
    "Sagsnummer påkrævet for spørgsmål og opgaver",
    "Aktenzeichen für Fragen und Aufgaben erforderlich",
  ],
  "A case reference is now asked for before every question and task.": [
    "Mostantól minden kérdés és feladat előtt ügyszámot kér a rendszer.",
    "Der bedes nu om et sagsnummer før hvert spørgsmål og hver opgave.",
    "Vor jeder Frage und Aufgabe wird jetzt ein Aktenzeichen verlangt.",
  ],
  "A case reference is no longer required.": [
    "Az ügyszám megadása már nem kötelező.",
    "Et sagsnummer er ikke længere påkrævet.",
    "Ein Aktenzeichen ist nicht mehr erforderlich.",
  ],
  "When this is on, users of this app give a case reference before every question and task, and it is kept in the query log. When it is off, no case reference is asked for. The setting applies to this app only.":
    [
      "Bekapcsolva az alkalmazás felhasználói minden kérdés és feladat előtt ügyszámot adnak meg, amely a lekérdezési naplóba kerül. Kikapcsolva a rendszer nem kér ügyszámot. A beállítás csak erre az alkalmazásra vonatkozik.",
      "Når den er slået til, angiver brugerne af denne app et sagsnummer før hvert spørgsmål og hver opgave, og det gemmes i forespørgselsloggen. Når den er slået fra, bedes der ikke om et sagsnummer. Indstillingen gælder kun for denne app.",
      "Wenn diese Option aktiviert ist, geben die Benutzer dieser App vor jeder Frage und Aufgabe ein Aktenzeichen an, das im Abfrageprotokoll gespeichert wird. Ist sie deaktiviert, wird kein Aktenzeichen verlangt. Die Einstellung gilt nur für diese App.",
    ],
  "Legal details": ["Jogi adatok", "Juridiske oplysninger", "Rechtliche Angaben"],
  "Short name": ["Rövid név", "Kort navn", "Kurzname"],
  "Registered office": ["Székhely", "Hjemsted", "Sitz"],
  Site: ["Telephely", "Lokation", "Standort"],
  "Company registration number": ["Cégjegyzékszám", "CVR-nummer", "Handelsregisternummer"],
  "Tax number": ["Adószám", "Skattenummer", "Steuernummer"],
  Country: ["Ország", "Land", "Land"],
  "Legal form": ["Társasági forma", "Selskabsform", "Rechtsform"],
  Representation: ["Képviselet", "Tegningsret", "Vertretung"],
  "Contact details": ["Elérhetőségek", "Kontaktoplysninger", "Kontaktdaten"],
  "Central e-mail": ["Központi e-mail", "Central e-mail", "Zentrale E-Mail"],
  "Central phone": ["Központi telefon", "Centralt telefonnummer", "Zentrale Telefonnummer"],
  Website: ["Weboldal", "Websted", "Website"],
  "Postal address": ["Levelezési cím", "Postadresse", "Postanschrift"],
  "Customer service": ["Ügyfélszolgálat", "Kundeservice", "Kundendienst"],
  Introduction: ["Bemutatkozás", "Præsentation", "Vorstellung"],
  Activity: ["Tevékenység", "Aktivitet", "Tätigkeit"],
  "Products and services": [
    "Termékek és szolgáltatások",
    "Produkter og tjenester",
    "Produkte und Dienstleistungen",
  ],
  "Target markets": ["Célpiacok", "Målmarkeder", "Zielmärkte"],
  "Value proposition": ["Értékajánlat", "Værditilbud", "Wertversprechen"],
  "Short description": ["Rövid leírás", "Kort beskrivelse", "Kurzbeschreibung"],
  "Long description": ["Részletes leírás", "Lang beskrivelse", "Ausführliche Beschreibung"],
  Slogan: ["Szlogen", "Slogan", "Slogan"],
  "Language of the slogan": ["A szlogen nyelve", "Sloganets sprog", "Sprache des Slogans"],
  "The slogan appears in the header of files written in this language. A file in a language without a slogan has none.": [
    "A szlogen az ezen a nyelven írt fájlok fejlécében jelenik meg. Az a nyelv, amelyhez nincs szlogen megadva, szlogen nélkül marad.",
    "Sloganet vises i overskriften på filer skrevet på dette sprog. En fil på et sprog uden slogan har ikke noget.",
    "Der Slogan erscheint in der Kopfzeile von Dateien in dieser Sprache. Eine Datei in einer Sprache ohne Slogan hat keinen.",
  ],
  "Organisational unit": ["Szervezeti egység", "Organisatorisk enhed", "Organisationseinheit"],
  Role: ["Szerepkör", "Rolle", "Rolle"],
  Policies: ["Szabályzatok", "Politikker", "Richtlinien"],
  Policy: ["Szabályzat", "Politik", "Richtlinie"],
  "Language and style": ["Nyelv és stílus", "Sprog og stil", "Sprache und Stil"],
  "Primary language": ["Elsődleges nyelv", "Primært sprog", "Hauptsprache"],
  Tone: ["Hangnem", "Tone", "Tonfall"],
  "Brand names": ["Márkanevek", "Varemærker", "Markennamen"],
  "Preferred wording": [
    "Preferált megfogalmazás",
    "Foretrukne formuleringer",
    "Bevorzugte Formulierungen",
  ],
  "Wording to avoid": [
    "Kerülendő megfogalmazás",
    "Formuleringer der skal undgås",
    "Zu vermeidende Formulierungen",
  ],
  "Industry and legal environment": [
    "Iparági és jogi környezet",
    "Branche og juridiske rammer",
    "Branche und rechtliches Umfeld",
  ],
  Countries: ["Országok", "Lande", "Länder"],
  Industries: ["Iparágak", "Brancher", "Branchen"],
  "Compliance frameworks": [
    "Megfelelési keretrendszerek",
    "Compliance-rammer",
    "Compliance-Rahmenwerke",
  ],
  "Internal references": ["Belső hivatkozások", "Interne referencer", "Interne Verweise"],
  Terms: ["Fogalmak", "Begreber", "Begriffe"],
  Other: ["Egyéb", "Andet", "Sonstiges"],
  Note: ["Megjegyzés", "Note", "Notiz"],
  "Someone else changed the company profile meanwhile. It was reloaded; try again.": [
    "Közben valaki más módosította a cégprofilt. Újratöltöttük; próbálja újra.",
    "En anden har ændret virksomhedsprofilen i mellemtiden. Den er genindlæst; prøv igen.",
    "Jemand anderes hat das Unternehmensprofil inzwischen geändert. Es wurde neu geladen; versuchen Sie es erneut.",
  ],
  "The fact is not valid.": [
    "A tény érvénytelen.",
    "Faktaen er ikke gyldig.",
    "Der Fakt ist ungültig.",
  ],
  "The document selection is not valid.": [
    "A dokumentumválasztás érvénytelen.",
    "Dokumentvalget er ikke gyldigt.",
    "Die Dokumentauswahl ist ungültig.",
  ],
  "Company profile fact saved": [
    "Cégprofil-tény mentve",
    "Fakta i virksomhedsprofilen gemt",
    "Fakt im Unternehmensprofil gespeichert",
  ],
  "Company profile fact state changed": [
    "Cégprofil-tény állapota módosítva",
    "Status for fakta i virksomhedsprofilen ændret",
    "Status eines Fakts im Unternehmensprofil geändert",
  ],
  "Company profile fact deleted": [
    "Cégprofil-tény törölve",
    "Fakta i virksomhedsprofilen slettet",
    "Fakt im Unternehmensprofil gelöscht",
  ],
  "Company profile fact restored": [
    "Cégprofil-tény visszaállítva",
    "Fakta i virksomhedsprofilen gendannet",
    "Fakt im Unternehmensprofil wiederhergestellt",
  ],
  "Company profile reading started": [
    "Cégprofil-beolvasás elindítva",
    "Læsning til virksomhedsprofilen startet",
    "Einlesen für das Unternehmensprofil gestartet",
  ],
  "Case reference setting changed": [
    "Ügyszám-beállítás módosítva",
    "Indstilling for sagsnummer ændret",
    "Aktenzeichen-Einstellung geändert",
  ],
  "Only the first {n} matches are shown; narrow the search.": [
    "Csak az első {n} találat látszik; szűkítse a keresést.",
    "Kun de første {n} resultater vises; indsnævr søgningen.",
    "Nur die ersten {n} Treffer werden angezeigt; grenzen Sie die Suche ein.",
  ],
  // Updates of a Matrix box (E07, admin/UpdatesTab.tsx)
  Updates: ["Frissítések", "Opdateringer", "Updates"],
  "The AI Box is restarting with the new version. This page refreshes by itself.": [
    "Az AI Box az új verzióval indul újra. Az oldal magától frissül.",
    "AI Box genstarter med den nye version. Siden opdateres af sig selv.",
    "Die AI Box startet mit der neuen Version neu. Die Seite aktualisiert sich von selbst.",
  ],
  "Updates are not set up on this AI Box.": [
    "Ezen az AI Boxon nincs beállítva a frissítés.",
    "Opdateringer er ikke sat op på denne AI Box.",
    "Updates sind auf dieser AI Box nicht eingerichtet.",
  ],
  "An update installs the Matrix AI and the Office AI together; both restart while it runs.": [
    "Egy frissítés együtt telepíti a Matrix AI-t és az Office AI-t; közben mindkettő újraindul.",
    "En opdatering installerer Matrix AI og Office AI sammen; begge genstarter undervejs.",
    "Ein Update installiert Matrix AI und Office AI gemeinsam; beide starten dabei neu.",
  ],
  "Installed version": ["Telepített verzió", "Installeret version", "Installierte Version"],
  Channel: ["Csatorna", "Kanal", "Kanal"],
  "Last check": ["Utolsó ellenőrzés", "Seneste kontrol", "Letzte Prüfung"],
  "Up to date.": ["Naprakész.", "Opdateret.", "Auf dem neuesten Stand."],
  "Update checks are off on this AI Box.": [
    "Ezen az AI Boxon ki van kapcsolva a frissítések keresése.",
    "Søgning efter opdateringer er slået fra på denne AI Box.",
    "Die Suche nach Updates ist auf dieser AI Box ausgeschaltet.",
  ],
  "The last update check failed. It is retried automatically.": [
    "A legutóbbi frissítéskeresés nem sikerült. Automatikusan újrapróbálja.",
    "Den seneste søgning efter opdateringer mislykkedes. Den gentages automatisk.",
    "Die letzte Suche nach Updates ist fehlgeschlagen. Sie wird automatisch wiederholt.",
  ],
  "Downloading version {v}…": [
    "A(z) {v} verzió letöltése folyik…",
    "Henter version {v}…",
    "Version {v} wird heruntergeladen…",
  ],
  "Version {v} needs version {min} installed first.": [
    "A(z) {v} verzió előtt a(z) {min} verziót kell telepíteni.",
    "Version {v} kræver, at version {min} installeres først.",
    "Für Version {v} muss zuerst Version {min} installiert werden.",
  ],
  "Installing: {step}": ["Telepítés: {step}", "Installerer: {step}", "Installation: {step}"],
  "Going back to the previous version: {step}": [
    "Visszaállás az előző verzióra: {step}",
    "Går tilbage til den forrige version: {step}",
    "Zurück zur vorherigen Version: {step}",
  ],
  "The update failed; the previous version runs again.": [
    "A frissítés nem sikerült; ismét az előző verzió fut.",
    "Opdateringen mislykkedes; den forrige version kører igen.",
    "Das Update ist fehlgeschlagen; die vorherige Version läuft wieder.",
  ],
  "The AI Box needs attention: the previous version did not start either. Contact support.": [
    "Az AI Box beavatkozást igényel: az előző verzió sem indult el. Forduljon a supporthoz.",
    "AI Box kræver opmærksomhed: den forrige version startede heller ikke. Kontakt support.",
    "Die AI Box braucht Aufmerksamkeit: Auch die vorherige Version ist nicht gestartet. Wenden Sie sich an den Support.",
  ],
  "The updater has not picked up the request. Check that the update service runs on the AI Box.": [
    "A frissítő nem vette át a kérést. Ellenőrizze, hogy fut-e a frissítő szolgáltatás az AI Boxon.",
    "Opdateringstjenesten har ikke modtaget anmodningen. Kontrollér, at den kører på AI Box.",
    "Der Updater hat die Anfrage nicht übernommen. Prüfen Sie, ob der Update-Dienst auf der AI Box läuft.",
  ],
  "Waiting for the updater…": [
    "Várakozás a frissítőre…",
    "Venter på opdateringstjenesten…",
    "Warten auf den Updater…",
  ],
  "Check for updates": ["Frissítés keresése", "Søg efter opdateringer", "Nach Updates suchen"],
  "Checking for updates…": [
    "Frissítések keresése…",
    "Søger efter opdateringer…",
    "Suche nach Updates…",
  ],
  "The AI Box checked for updates a moment ago. Try again in a minute.": [
    "Az AI Box az imént kereste a frissítéseket. Egy perc múlva próbálja újra.",
    "AI Box søgte efter opdateringer for et øjeblik siden. Prøv igen om et minut.",
    "Die AI Box hat gerade erst nach Updates gesucht. Versuchen Sie es in einer Minute erneut.",
  ],
  "No update check can run now.": [
    "Most nem indítható frissítéskeresés.",
    "Der kan ikke søges efter opdateringer lige nu.",
    "Eine Update-Suche ist gerade nicht möglich.",
  ],
  // ---- E70: shutting the box down ----
  "{d} d {h} h": ["{d} nap {h} óra", "{d} d. {h} t.", "{d} T. {h} Std."],
  "{h} h {m} min": ["{h} óra {m} perc", "{h} t. {m} min.", "{h} Std. {m} Min."],
  "{m} min": ["{m} perc", "{m} min.", "{m} Min."],
  "Shut down and restart": [
    "Leállítás és újraindítás",
    "Luk ned og genstart",
    "Herunterfahren und Neustart",
  ],
  Restart: ["Újraindítás", "Genstart", "Neu starten"],
  "Shut down": ["Leállítás", "Luk ned", "Herunterfahren"],
  "This AI Box cannot be shut down from the administration page.": [
    "Ez az AI Box nem állítható le az adminisztrációs oldalról.",
    "Denne AI Box kan ikke lukkes ned fra administrationssiden.",
    "Diese AI Box kann nicht über die Verwaltungsseite heruntergefahren werden.",
  ],
  "The status service of the AI Box does not answer, so it cannot be shut down from here.": [
    "Az AI Box állapotszolgáltatása nem válaszol, ezért innen nem állítható le.",
    "AI Box' statustjeneste svarer ikke, så den kan ikke lukkes ned herfra.",
    "Der Statusdienst der AI Box antwortet nicht, daher kann sie hier nicht heruntergefahren werden.",
  ],
  "Shutting down from the administration page is switched off on this AI Box.": [
    "Ezen az AI Boxon ki van kapcsolva az adminisztrációs oldalról történő leállítás.",
    "Nedlukning fra administrationssiden er slået fra på denne AI Box.",
    "Das Herunterfahren über die Verwaltungsseite ist auf dieser AI Box ausgeschaltet.",
  ],
  "An update is running. Wait until it has finished.": [
    "Frissítés fut. Várja meg, amíg befejeződik.",
    "En opdatering kører. Vent, til den er færdig.",
    "Ein Update läuft. Warten Sie, bis es abgeschlossen ist.",
  ],
  "Use these buttons instead of the power button or the power cable: the AI Box first finishes or stops its tasks. It stops the Matrix AI, the Office AI and the connection to the ViVeSecBox together.":
    [
      "A bekapcsológomb vagy a tápkábel helyett ezeket a gombokat használja: az AI Box előbb befejezi vagy leállítja a feladatait. A Matrix AI, az Office AI és a ViVeSecBox-kapcsolat együtt áll le.",
      "Brug disse knapper i stedet for tænd/sluk-knappen eller strømkablet: AI Box afslutter eller stopper først sine opgaver. Matrix AI, Office AI og forbindelsen til ViVeSecBox stopper samtidig.",
      "Verwenden Sie diese Schaltflächen statt des Ein-/Ausschalters oder des Netzkabels: Die AI Box beendet oder stoppt zuerst ihre Aufgaben. Matrix AI, Office AI und die Verbindung zur ViVeSecBox werden zusammen beendet.",
    ],
  "Shut down the AI Box?": [
    "Leállítja az AI Boxot?",
    "Lukke AI Box ned?",
    "AI Box herunterfahren?",
  ],
  "Restart the AI Box?": ["Újraindítja az AI Boxot?", "Genstarte AI Box?", "AI Box neu starten?"],
  "This stops the whole machine: the Matrix AI, the Office AI and the connection to the ViVeSecBox. Signed-in users are not warned.":
    [
      "Ez az egész gépet leállítja: a Matrix AI-t, az Office AI-t és a ViVeSecBox-kapcsolatot. A bejelentkezett felhasználók nem kapnak figyelmeztetést.",
      "Dette stopper hele maskinen: Matrix AI, Office AI og forbindelsen til ViVeSecBox. Brugere, der er logget ind, får ingen advarsel.",
      "Dies stoppt die ganze Maschine: Matrix AI, Office AI und die Verbindung zur ViVeSecBox. Angemeldete Benutzer werden nicht gewarnt.",
    ],
  "Let the running tasks finish first (at most {n} minutes); no new task starts meanwhile": [
    "Előbb fejeződjenek be a futó feladatok (legfeljebb {n} perc); közben nem indul új feladat",
    "Lad de kørende opgaver blive færdige først (højst {n} minutter); imens starter ingen ny opgave",
    "Laufende Aufgaben zuerst beenden lassen (höchstens {n} Minuten); währenddessen startet keine neue Aufgabe",
  ],
  "Now: running tasks are interrupted": [
    "Azonnal: a futó feladatok megszakadnak",
    "Nu: kørende opgaver afbrydes",
    "Sofort: laufende Aufgaben werden abgebrochen",
  ],
  "The AI Box has no light: it is off when its fan stops. To switch it on again, press its power button.":
    [
      "Az AI Boxon nincs jelzőfény: akkor van kikapcsolva, amikor a ventilátora leáll. Újra bekapcsolni a bekapcsológombjával lehet.",
      "AI Box har ingen lampe: den er slukket, når blæseren stopper. Tryk på tænd/sluk-knappen for at tænde den igen.",
      "Die AI Box hat keine Leuchte: Sie ist aus, wenn ihr Lüfter stoppt. Zum Wiedereinschalten drücken Sie ihren Einschaltknopf.",
    ],
  "The AI Box is unavailable for a few minutes while it restarts.": [
    "Az AI Box néhány percig nem érhető el, amíg újraindul.",
    "AI Box er utilgængelig i nogle minutter, mens den genstarter.",
    "Die AI Box ist einige Minuten nicht erreichbar, während sie neu startet.",
  ],
  "Requested by {user}.": ["Kérte: {user}.", "Anmodet af {user}.", "Angefordert von {user}."],
  "The AI Box has restarted and runs again.": [
    "Az AI Box újraindult, és ismét fut.",
    "AI Box er genstartet og kører igen.",
    "Die AI Box wurde neu gestartet und läuft wieder.",
  ],
  "The AI Box has not picked up the request. Check that its power service runs (vivesec-matrix-power-request.path).":
    [
      "Az AI Box nem vette át a kérést. Ellenőrizze, hogy fut-e a leállító szolgáltatása (vivesec-matrix-power-request.path).",
      "AI Box har ikke modtaget anmodningen. Kontrollér, at dens strømtjeneste kører (vivesec-matrix-power-request.path).",
      "Die AI Box hat die Anfrage nicht übernommen. Prüfen Sie, ob ihr Energiedienst läuft (vivesec-matrix-power-request.path).",
    ],
  "Handing the request to the AI Box…": [
    "A kérés átadása az AI Boxnak…",
    "Anmodningen gives videre til AI Box…",
    "Die Anfrage wird an die AI Box übergeben…",
  ],
  "Shutting down: waiting for the running tasks": [
    "Leállítás: várakozás a futó feladatokra",
    "Lukker ned: venter på de kørende opgaver",
    "Herunterfahren: Warten auf die laufenden Aufgaben",
  ],
  "Restarting: waiting for the running tasks": [
    "Újraindítás: várakozás a futó feladatokra",
    "Genstarter: venter på de kørende opgaver",
    "Neustart: Warten auf die laufenden Aufgaben",
  ],
  "No new task starts. At {time} it goes ahead anyway ({left} left).": [
    "Új feladat nem indul. {time}-kor mindenképp folytatódik (még {left}).",
    "Ingen ny opgave starter. Kl. {time} fortsætter den under alle omstændigheder ({left} tilbage).",
    "Keine neue Aufgabe startet. Um {time} geht es in jedem Fall weiter (noch {left}).",
  ],
  "No new task starts.": [
    "Új feladat nem indul.",
    "Ingen ny opgave starter.",
    "Keine neue Aufgabe startet.",
  ],
  Application: ["Alkalmazás", "Program", "Anwendung"],
  "does not answer (taken as idle)": [
    "nem válaszol (tétlennek tekintve)",
    "svarer ikke (regnes som ledig)",
    "antwortet nicht (gilt als untätig)",
  ],
  "Cancel the shutdown": [
    "Leállítás visszavonása",
    "Annullér nedlukningen",
    "Herunterfahren abbrechen",
  ],
  "Cancel the restart": ["Újraindítás visszavonása", "Annullér genstarten", "Neustart abbrechen"],
  "Shut down now": ["Leállítás most", "Luk ned nu", "Jetzt herunterfahren"],
  "Restart now": ["Újraindítás most", "Genstart nu", "Jetzt neu starten"],
  "The AI Box is shutting down: its services are stopping.": [
    "Az AI Box leáll: a szolgáltatásai leállnak.",
    "AI Box lukker ned: dens tjenester stopper.",
    "Die AI Box fährt herunter: Ihre Dienste werden beendet.",
  ],
  "The AI Box is restarting: its services are stopping.": [
    "Az AI Box újraindul: a szolgáltatásai leállnak.",
    "AI Box genstarter: dens tjenester stopper.",
    "Die AI Box startet neu: Ihre Dienste werden beendet.",
  ],
  "The request of {time} was refused.": [
    "A(z) {time}-kori kérést az AI Box elutasította.",
    "Anmodningen fra {time} blev afvist.",
    "Die Anfrage von {time} wurde abgelehnt.",
  ],
  "The shutdown failed at {time}; the AI Box runs on.": [
    "A leállítás {time}-kor nem sikerült; az AI Box tovább fut.",
    "Nedlukningen mislykkedes {time}; AI Box kører videre.",
    "Das Herunterfahren ist um {time} fehlgeschlagen; die AI Box läuft weiter.",
  ],
  "The AI Box is restarting ({elapsed}). This page reconnects by itself when it runs again.": [
    "Az AI Box újraindul ({elapsed}). Az oldal magától újrakapcsolódik, amikor ismét fut.",
    "AI Box genstarter ({elapsed}). Siden genopretter forbindelsen af sig selv, når den kører igen.",
    "Die AI Box startet neu ({elapsed}). Die Seite verbindet sich von selbst wieder, sobald sie läuft.",
  ],
  "The AI Box is shutting down ({elapsed}). It should be off in about {left}.": [
    "Az AI Box leáll ({elapsed}). Nagyjából {left} múlva kell kikapcsolnia.",
    "AI Box lukker ned ({elapsed}). Den bør være slukket om cirka {left}.",
    "Die AI Box fährt herunter ({elapsed}). Sie sollte in etwa {left} aus sein.",
  ],
  "The AI Box should be off by now ({elapsed}).": [
    "Az AI Boxnak mostanra ki kell kapcsolnia ({elapsed}).",
    "AI Box bør være slukket nu ({elapsed}).",
    "Die AI Box sollte jetzt aus sein ({elapsed}).",
  ],
  "The AI Box has no light: it is off when its fan stops. Only then unplug it. To switch it on again, press its power button.":
    [
      "Az AI Boxon nincs jelzőfény: akkor van kikapcsolva, amikor a ventilátora leáll. Csak ezután húzza ki. Újra bekapcsolni a bekapcsológombjával lehet.",
      "AI Box har ingen lampe: den er slukket, når blæseren stopper. Først derefter må stikket tages ud. Tryk på tænd/sluk-knappen for at tænde den igen.",
      "Die AI Box hat keine Leuchte: Sie ist aus, wenn ihr Lüfter stoppt. Erst dann den Stecker ziehen. Zum Wiedereinschalten drücken Sie ihren Einschaltknopf.",
    ],
  "Machine status": ["A gép állapota", "Maskinens status", "Maschinenstatus"],
  "These values are old: the AI Box last reported at {time}.": [
    "Ezek az értékek régiek: az AI Box utoljára {time}-kor jelentett.",
    "Disse værdier er gamle: AI Box rapporterede sidst {time}.",
    "Diese Werte sind veraltet: Die AI Box hat zuletzt um {time} gemeldet.",
  ],
  "Running since": ["Fut ekkortól", "Kører siden", "Läuft seit"],
  "Load (1, 5, 15 minutes)": [
    "Terhelés (1, 5, 15 perc)",
    "Belastning (1, 5, 15 minutter)",
    "Last (1, 5, 15 Minuten)",
  ],
  "{n} processor cores": ["{n} processzormag", "{n} processorkerner", "{n} Prozessorkerne"],
  "Processor temperature": [
    "Processzor hőmérséklete",
    "Processortemperatur",
    "Prozessortemperatur",
  ],
  "Memory in use": ["Használt memória", "Hukommelse i brug", "Belegter Speicher"],
  "{used} of {total}": ["{used} / {total}", "{used} af {total}", "{used} von {total}"],
  "Graphics processor": ["Grafikus processzor", "Grafikprocessor", "Grafikprozessor"],
  "Encrypted storage": ["Titkosított tároló", "Krypteret lager", "Verschlüsselter Speicher"],
  "not set up": ["nincs beállítva", "ikke sat op", "nicht eingerichtet"],
  open: ["nyitva", "åben", "geöffnet"],
  locked: ["zárva", "låst", "gesperrt"],
  "Tasks of this application": [
    "Ennek az alkalmazásnak a feladatai",
    "Dette programs opgaver",
    "Aufgaben dieser Anwendung",
  ],
  "{running} running, {queued} waiting": [
    "{running} fut, {queued} várakozik",
    "{running} kører, {queued} venter",
    "{running} laufen, {queued} warten",
  ],
  "Reported at": ["Jelentés ideje", "Rapporteret", "Gemeldet um"],
  "{free} free of {total}": [
    "{free} szabad ({total}-ból)",
    "{free} fri af {total}",
    "{free} frei von {total}",
  ],
  "The shutdown was cancelled at {time}; the AI Box runs on.": [
    "A leállítást {time}-kor visszavonták; az AI Box tovább fut.",
    "Nedlukningen blev annulleret {time}; AI Box kører videre.",
    "Das Herunterfahren wurde um {time} abgebrochen; die AI Box läuft weiter.",
  ],
  "The shutdown was stopped at {time}; the AI Box runs on.": [
    "A leállítás {time}-kor megszakadt; az AI Box tovább fut.",
    "Nedlukningen blev stoppet {time}; AI Box kører videre.",
    "Das Herunterfahren wurde um {time} gestoppt; die AI Box läuft weiter.",
  ],
  "The restart was cancelled at {time}; the AI Box runs on.": [
    "Az újraindítást {time}-kor visszavonták; az AI Box tovább fut.",
    "Genstarten blev annulleret {time}; AI Box kører videre.",
    "Der Neustart wurde um {time} abgebrochen; die AI Box läuft weiter.",
  ],
  "The restart was stopped at {time}; the AI Box runs on.": [
    "Az újraindítás {time}-kor megszakadt; az AI Box tovább fut.",
    "Genstarten blev stoppet {time}; AI Box kører videre.",
    "Der Neustart wurde um {time} gestoppt; die AI Box läuft weiter.",
  ],
  "Last shut down at {time} by {user}; its services stopped in {took}.": [
    "Utoljára {time}-kor állította le {user}; a szolgáltatásai {took} alatt álltak le.",
    "Sidst lukket ned {time} af {user}; tjenesterne stoppede på {took}.",
    "Zuletzt um {time} von {user} heruntergefahren; die Dienste stoppten in {took}.",
  ],
  "Last restarted at {time} by {user}; its services stopped in {took}.": [
    "Utoljára {time}-kor indította újra {user}; a szolgáltatásai {took} alatt álltak le.",
    "Sidst genstartet {time} af {user}; tjenesterne stoppede på {took}.",
    "Zuletzt um {time} von {user} neu gestartet; die Dienste stoppten in {took}.",
  ],
  "Last shut down at {time} with the power button; its services stopped in {took}.": [
    "Utoljára {time}-kor állították le a bekapcsológombbal; a szolgáltatásai {took} alatt álltak le.",
    "Sidst lukket ned {time} med tænd/sluk-knappen; tjenesterne stoppede på {took}.",
    "Zuletzt um {time} mit dem Netzschalter heruntergefahren; die Dienste stoppten in {took}.",
  ],
  "Last shut down at {time} on the machine itself; its services stopped in {took}.": [
    "Utoljára {time}-kor állították le magán a gépen; a szolgáltatásai {took} alatt álltak le.",
    "Sidst lukket ned {time} på selve maskinen; tjenesterne stoppede på {took}.",
    "Zuletzt um {time} direkt am Gerät heruntergefahren; die Dienste stoppten in {took}.",
  ],
  "Last restarted at {time} on the machine itself; its services stopped in {took}.": [
    "Utoljára {time}-kor indították újra magán a gépen; a szolgáltatásai {took} alatt álltak le.",
    "Sidst genstartet {time} på selve maskinen; tjenesterne stoppede på {took}.",
    "Zuletzt um {time} direkt am Gerät neu gestartet; die Dienste stoppten in {took}.",
  ],
  "Started with the power button of the AI Box.": [
    "Az AI Box bekapcsológombjával indították.",
    "Startet med AI Box'ens tænd/sluk-knap.",
    "Mit dem Netzschalter der AI Box ausgelöst.",
  ],
  "Started on the machine itself (for example from the command line).": [
    "Magán a gépen indították (például parancssorból).",
    "Startet på selve maskinen (for eksempel fra kommandolinjen).",
    "Direkt am Gerät ausgelöst (zum Beispiel über die Kommandozeile).",
  ],
  "An update is running: the AI Box waits until it has finished, then shuts down.": [
    "Frissítés fut: az AI Box megvárja, amíg befejeződik, majd leáll.",
    "En opdatering kører: AI Box'en venter, til den er færdig, og lukker derefter ned.",
    "Ein Update läuft: Die AI Box wartet, bis es abgeschlossen ist, und fährt dann herunter.",
  ],
  "The AI Box was switched on again and runs.": [
    "Az AI Boxot újra bekapcsolták, és fut.",
    "AI Box'en er tændt igen og kører.",
    "Die AI Box wurde wieder eingeschaltet und läuft.",
  ],
  "This page notices by itself when the AI Box is switched on again.": [
    "Ez az oldal magától észreveszi, amikor az AI Boxot újra bekapcsolják.",
    "Denne side opdager selv, når AI Box'en tændes igen.",
    "Diese Seite bemerkt von selbst, wenn die AI Box wieder eingeschaltet wird.",
  ],
  "Use these buttons or a short press of the power button: the AI Box first finishes its running tasks (a second press of the power button shuts it down at once). Never unplug the power cable while it runs. It stops the Matrix AI, the Office AI and the connection to the ViVeSecBox together.": [
    "Használja ezeket a gombokat vagy a bekapcsológomb rövid megnyomását: az AI Box előbb befejezi a futó feladatait (a bekapcsológomb második megnyomására azonnal leáll). Működés közben soha ne húzza ki a tápkábelt. A Matrix AI, az Office AI és a ViVeSecBox-kapcsolat együtt áll le.",
    "Brug disse knapper eller et kort tryk på tænd/sluk-knappen: AI Box'en afslutter først sine kørende opgaver (et andet tryk på tænd/sluk-knappen lukker den ned med det samme). Træk aldrig strømkablet ud, mens den kører. Matrix AI, Office AI og forbindelsen til ViVeSecBox stopper samtidig.",
    "Verwenden Sie diese Schaltflächen oder einen kurzen Druck auf den Netzschalter: Die AI Box beendet zuerst ihre laufenden Aufgaben (ein zweiter Druck auf den Netzschalter fährt sie sofort herunter). Ziehen Sie im Betrieb nie das Netzkabel. Matrix AI, Office AI und die Verbindung zur ViVeSecBox stoppen gemeinsam.",
  ],
  "Power button": ["Bekapcsológomb", "Tænd/sluk-knap", "Netzschalter"],
  "waits for the tasks": [
    "megvárja a feladatokat",
    "venter på opgaverne",
    "wartet auf die Aufgaben",
  ],
  "shuts down at once": ["azonnal leállít", "lukker ned med det samme", "fährt sofort herunter"],
  "An update was running.": ["Frissítés futott.", "En opdatering kørte.", "Ein Update lief."],
  "The request was older than the last restart of the AI Box.": [
    "A kérés régebbi volt az AI Box utolsó újraindításánál.",
    "Anmodningen var ældre end AI Box' seneste genstart.",
    "Die Anfrage war älter als der letzte Neustart der AI Box.",
  ],
  "An administrator cancelled it.": [
    "Egy adminisztrátor visszavonta.",
    "En administrator annullerede den.",
    "Ein Administrator hat sie abgebrochen.",
  ],
  "The machine did not accept the command.": [
    "A gép nem fogadta el a parancsot.",
    "Maskinen accepterede ikke kommandoen.",
    "Die Maschine hat den Befehl nicht angenommen.",
  ],
  "The AI Box gave an unknown reason.": [
    "Az AI Box ismeretlen okot adott meg.",
    "AI Box angav en ukendt årsag.",
    "Die AI Box nannte einen unbekannten Grund.",
  ],
  "System disk": ["Rendszerlemez", "Systemdisk", "Systemlaufwerk"],
  Data: ["Adatok", "Data", "Daten"],
  "Language models": ["Nyelvi modellek", "Sprogmodeller", "Sprachmodelle"],
  "A request is already waiting for the AI Box.": [
    "Egy kérés már vár az AI Boxra.",
    "En anmodning venter allerede på AI Box.",
    "Eine Anfrage wartet bereits auf die AI Box.",
  ],
  "The AI Box is shutting down and takes no new tasks. Try again after it is back.": [
    "Az AI Box leáll, és nem fogad új feladatot. Próbálja újra, amikor ismét fut.",
    "AI Box lukker ned og modtager ingen nye opgaver. Prøv igen, når den kører igen.",
    "Die AI Box fährt herunter und nimmt keine neuen Aufgaben an. Versuchen Sie es erneut, wenn sie wieder läuft.",
  ],
  "The AI Box is restarting and takes no new tasks. Try again after it is back.": [
    "Az AI Box újraindul, és nem fogad új feladatot. Próbálja újra, amikor ismét fut.",
    "AI Box genstarter og modtager ingen nye opgaver. Prøv igen, når den kører igen.",
    "Die AI Box startet neu und nimmt keine neuen Aufgaben an. Versuchen Sie es erneut, wenn sie wieder läuft.",
  ],
  "The AI Box is already shutting down.": [
    "Az AI Box már leállóban van.",
    "AI Box lukker allerede ned.",
    "Die AI Box fährt bereits herunter.",
  ],
  "The shutdown is no longer waiting for the tasks. Refresh the page.": [
    "A leállítás már nem vár a feladatokra. Frissítse az oldalt.",
    "Nedlukningen venter ikke længere på opgaverne. Opdater siden.",
    "Das Herunterfahren wartet nicht mehr auf die Aufgaben. Aktualisieren Sie die Seite.",
  ],
  "Version {v} is ready to install.": [
    "A(z) {v} verzió telepíthető.",
    "Version {v} er klar til installation.",
    "Version {v} ist bereit zur Installation.",
  ],
  "Security update": ["Biztonsági frissítés", "Sikkerhedsopdatering", "Sicherheitsupdate"],
  "Release notes": ["Kiadási megjegyzések", "Udgivelsesnoter", "Versionshinweise"],
  "Download size: {n} MB": [
    "Letöltési méret: {n} MB",
    "Downloadstørrelse: {n} MB",
    "Downloadgröße: {n} MB",
  ],
  "Before installing, the data is copied aside, because this version changes how it is stored.": [
    "Telepítés előtt az adatokról másolat készül, mert ez a verzió megváltoztatja a tárolásukat.",
    "Før installationen kopieres data til side, fordi denne version ændrer, hvordan de gemmes.",
    "Vor der Installation werden die Daten beiseitekopiert, weil diese Version ihre Speicherung ändert.",
  ],
  "The search index is rebuilt after installing; until then answers may be incomplete.": [
    "Telepítés után a keresőindex újraépül; addig a válaszok hiányosak lehetnek.",
    "Søgeindekset genopbygges efter installationen; indtil da kan svar være ufuldstændige.",
    "Der Suchindex wird nach der Installation neu aufgebaut; bis dahin können Antworten unvollständig sein.",
  ],
  "Install now": ["Telepítés most", "Installér nu", "Jetzt installieren"],
  "Back to the previous version": [
    "Vissza az előző verzióra",
    "Tilbage til den forrige version",
    "Zurück zur vorherigen Version",
  ],
  "Last update: {v}, before it: {prev}": [
    "Utolsó frissítés: {v}, előtte: {prev}",
    "Seneste opdatering: {v}, før den: {prev}",
    "Letztes Update: {v}, davor: {prev}",
  ],
  Installed: ["Telepítve", "Installeret", "Installiert"],
  "Rolled back, data restored": [
    "Visszaállítva, adatokkal együtt",
    "Rullet tilbage, data gendannet",
    "Zurückgesetzt, Daten wiederhergestellt",
  ],
  "Rolled back": ["Visszaállítva", "Rullet tilbage", "Zurückgesetzt"],
  "Install version {v}?": [
    "Telepíti a(z) {v} verziót?",
    "Installér version {v}?",
    "Version {v} installieren?",
  ],
  "The AI Box is unavailable for a few minutes while the new version starts. If it does not start, the previous version comes back automatically.":
    [
      "Az AI Box néhány percig nem érhető el, amíg az új verzió elindul. Ha nem indul el, automatikusan visszaáll az előző verzió.",
      "AI Box er utilgængelig i nogle minutter, mens den nye version starter. Hvis den ikke starter, vender den forrige version automatisk tilbage.",
      "Die AI Box ist einige Minuten nicht erreichbar, während die neue Version startet. Startet sie nicht, kehrt die vorherige Version automatisch zurück.",
    ],
  "Go back to version {v}?": [
    "Visszaáll a(z) {v} verzióra?",
    "Gå tilbage til version {v}?",
    "Zurück zu Version {v}?",
  ],
  "Go back": ["Visszaállás", "Gå tilbage", "Zurücksetzen"],
  "The AI Box is unavailable for a few minutes while the previous version starts.": [
    "Az AI Box néhány percig nem érhető el, amíg az előző verzió elindul.",
    "AI Box er utilgængelig i nogle minutter, mens den forrige version starter.",
    "Die AI Box ist einige Minuten nicht erreichbar, während die vorherige Version startet.",
  ],
  "Also restore the data as it was before the update (everything saved since then is lost)": [
    "Az adatokat is állítsa vissza a frissítés előtti állapotra (az azóta mentett adatok elvesznek)",
    "Gendan også data, som de var før opdateringen (alt gemt siden da går tabt)",
    "Auch die Daten auf den Stand vor dem Update zurücksetzen (alles seitdem Gespeicherte geht verloren)",
  ],
  "Checking the downloaded files": [
    "A letöltött fájlok ellenőrzése",
    "Kontrollerer de hentede filer",
    "Prüfung der heruntergeladenen Dateien",
  ],
  "Copying the data aside": [
    "Másolat készítése az adatokról",
    "Kopierer data til side",
    "Daten werden beiseitekopiert",
  ],
  "Loading the new version": [
    "Az új verzió betöltése",
    "Indlæser den nye version",
    "Neue Version wird geladen",
  ],
  "Unpacking the installer": [
    "A telepítő kicsomagolása",
    "Pakker installationsprogrammet ud",
    "Installationsprogramm wird entpackt",
  ],
  "Starting the services": [
    "A szolgáltatások indítása",
    "Starter tjenesterne",
    "Dienste werden gestartet",
  ],
  "Putting the data copy back": [
    "Az adatmásolat visszaállítása",
    "Lægger datakopien tilbage",
    "Datenkopie wird zurückgespielt",
  ],
  "This version is no longer ready to install. Refresh the page.": [
    "Ez a verzió már nem telepíthető. Frissítse az oldalt.",
    "Denne version er ikke længere klar til installation. Opdater siden.",
    "Diese Version ist nicht mehr installationsbereit. Laden Sie die Seite neu.",
  ],
  "A request is already waiting for the updater.": [
    "Már vár egy kérés a frissítőre.",
    "En anmodning venter allerede på opdateringstjenesten.",
    "Eine Anfrage wartet bereits auf den Updater.",
  ],
  "There is no earlier version to go back to.": [
    "Nincs korábbi verzió, amelyre vissza lehetne állni.",
    "Der er ingen tidligere version at gå tilbage til.",
    "Es gibt keine frühere Version, zu der zurückgekehrt werden kann.",
  ],
  "The last update took no data copy.": [
    "A legutóbbi frissítés nem készített adatmásolatot.",
    "Den seneste opdatering tog ingen datakopi.",
    "Das letzte Update hat keine Datenkopie angelegt.",
  ],
  "Update approved": ["Frissítés jóváhagyva", "Opdatering godkendt", "Update freigegeben"],
  "The previous version runs already.": [
    "Már az előző verzió fut.",
    "Den forrige version kører allerede.",
    "Die vorherige Version läuft bereits.",
  ],
  "The last installation was interrupted. Go back to the previous version or install again.": [
    "A legutóbbi telepítés megszakadt. Álljon vissza az előző verzióra, vagy telepítse újra.",
    "Den seneste installation blev afbrudt. Gå tilbage til den forrige version, eller installér igen.",
    "Die letzte Installation wurde unterbrochen. Kehren Sie zur vorherigen Version zurück oder installieren Sie erneut.",
  ],
  "The previous version runs already; going back now only restores the data copy.": [
    "Már az előző verzió fut; a visszaállás most csak az adatmásolatot állítja vissza.",
    "Den forrige version kører allerede; at gå tilbage nu gendanner kun datakopien.",
    "Die vorherige Version läuft bereits; das Zurücksetzen stellt jetzt nur die Datenkopie wieder her.",
  ],
  "Rollback requested": [
    "Visszaállítás kérve",
    "Tilbagerulning anmodet",
    "Zurücksetzen angefordert",
  ],
  "Update check requested": [
    "Frissítéskeresés kérve",
    "Opdateringssøgning anmodet",
    "Update-Suche angefordert",
  ],
  "No access to this app": [
    "Nincs hozzáférése ehhez az alkalmazáshoz",
    "Ingen adgang til denne app",
    "Kein Zugriff auf diese App",
  ],
  "Your account has no access to this app of the AI Box. Ask the administrator to grant it, or sign in with another account.":
    [
      "A fiókja nem fér hozzá az AI Box ezen alkalmazásához. Kérjen hozzáférést a rendszergazdától, vagy jelentkezzen be másik fiókkal.",
      "Din konto har ingen adgang til denne app i AI Box. Bed administratoren om adgang, eller log ind med en anden konto.",
      "Ihr Konto hat keinen Zugriff auf diese App der AI Box. Bitten Sie den Administrator um Zugriff, oder melden Sie sich mit einem anderen Konto an.",
    ],
  "The code is wrong or has expired. Ask for a new code on the AI Box's web page.": [
    "A kód hibás vagy lejárt. Kérjen új kódot az AI Box weboldalán.",
    "Koden er forkert eller udløbet. Bed om en ny kode på AI Box' webside.",
    "Der Code ist falsch oder abgelaufen. Fordern Sie auf der Webseite der AI Box einen neuen Code an.",
  ],
  "Too many wrong codes. Wait a few minutes and try again.": [
    "Túl sok hibás kód. Várjon néhány percet, majd próbálja újra.",
    "For mange forkerte koder. Vent et par minutter, og prøv igen.",
    "Zu viele falsche Codes. Warten Sie einige Minuten und versuchen Sie es erneut.",
  ],
  "This account or this ViVeSecBox user is already linked.": [
    "Ez a fiók vagy ez a ViVeSecBox-felhasználó már össze van kapcsolva.",
    "Denne konto eller denne ViVeSecBox-bruger er allerede tilknyttet.",
    "Dieses Konto oder dieser ViVeSecBox-Benutzer ist bereits verknüpft.",
  ],
  "The link cannot be saved now. Ask the administrator of the AI Box.": [
    "Az összekapcsolás most nem menthető. Forduljon az AI Box rendszergazdájához.",
    "Tilknytningen kan ikke gemmes nu. Kontakt administratoren af AI Box.",
    "Die Verknüpfung kann jetzt nicht gespeichert werden. Wenden Sie sich an den Administrator der AI Box.",
  ],
  "Change your temporary password first.": [
    "Előbb változtassa meg az ideiglenes jelszavát.",
    "Skift først din midlertidige adgangskode.",
    "Ändern Sie zuerst Ihr vorläufiges Passwort.",
  ],
  "Your account has no access to this app.": [
    "A fiókja nem fér hozzá ehhez az alkalmazáshoz.",
    "Din konto har ingen adgang til denne app.",
    "Ihr Konto hat keinen Zugriff auf diese App.",
  ],
  "The link service is not available. Try again in a minute.": [
    "Az összekapcsolás szolgáltatás nem érhető el. Próbálja újra egy perc múlva.",
    "Tilknytningstjenesten er ikke tilgængelig. Prøv igen om et minut.",
    "Der Verknüpfungsdienst ist nicht verfügbar. Versuchen Sie es in einer Minute erneut.",
  ],
  "Link to the ViVeSecBox": [
    "Összekapcsolás a ViVeSecBox-szal",
    "Tilknyt til ViVeSecBox",
    "Mit der ViVeSecBox verknüpfen",
  ],
  "This account is linked to the ViVeSecBox user {user}.": [
    "Ez a fiók össze van kapcsolva a(z) {user} ViVeSecBox-felhasználóval.",
    "Denne konto er tilknyttet ViVeSecBox-brugeren {user}.",
    "Dieses Konto ist mit dem ViVeSecBox-Benutzer {user} verknüpft.",
  ],
  "Here you also reach that user's drives; in the ViVeSecBox that user sees your rooms read-only.":
    [
      "Itt annak a felhasználónak a meghajtóit is eléri; a ViVeSecBoxban az a felhasználó csak olvasásra látja az Ön szobáit.",
      "Her når du også den brugers drev; i ViVeSecBox ser den bruger dine rum skrivebeskyttet.",
      "Hier erreichen Sie auch die Laufwerke dieses Benutzers; in der ViVeSecBox sieht dieser Benutzer Ihre Räume schreibgeschützt.",
    ],
  "Remove the link": [
    "Összekapcsolás megszüntetése",
    "Fjern tilknytningen",
    "Verknüpfung entfernen",
  ],
  "Open the AI from the ViVeSecBox, signed in as your own ViVeSecBox user, choose Local account and type this code:":
    [
      "Nyissa meg az AI-t a ViVeSecBoxból a saját ViVeSecBox-felhasználójával bejelentkezve, válassza a Helyi fiók gombot, és írja be ezt a kódot:",
      "Åbn AI'en fra ViVeSecBox, logget ind som din egen ViVeSecBox-bruger, vælg Lokal konto, og indtast denne kode:",
      "Öffnen Sie die KI aus der ViVeSecBox, angemeldet als Ihr eigener ViVeSecBox-Benutzer, wählen Sie Lokales Konto und geben Sie diesen Code ein:",
    ],
  "Valid until {time}. This window notices when the link is made.": [
    "Érvényes eddig: {time}. Ez az ablak észreveszi, ha az összekapcsolás létrejött.",
    "Gyldig indtil {time}. Dette vindue opdager, når tilknytningen er oprettet.",
    "Gültig bis {time}. Dieses Fenster bemerkt, wenn die Verknüpfung hergestellt ist.",
  ],
  "Link this account to your own ViVeSecBox user: then you also reach that user's drives here, and in the ViVeSecBox that user sees your rooms read-only.":
    [
      "Kapcsolja össze ezt a fiókot a saját ViVeSecBox-felhasználójával: ekkor itt annak a meghajtóit is eléri, a ViVeSecBoxban pedig az a felhasználó csak olvasásra látja az Ön szobáit.",
      "Tilknyt denne konto til din egen ViVeSecBox-bruger: så når du også den brugers drev her, og i ViVeSecBox ser den bruger dine rum skrivebeskyttet.",
      "Verknüpfen Sie dieses Konto mit Ihrem eigenen ViVeSecBox-Benutzer: Dann erreichen Sie hier auch dessen Laufwerke, und in der ViVeSecBox sieht dieser Benutzer Ihre Räume schreibgeschützt.",
    ],
  "You get a short code; your ViVeSecBox user types it and approves the link. Only link your own users.":
    [
      "Kap egy rövid kódot; a ViVeSecBox-felhasználója beírja, és jóváhagyja az összekapcsolást. Csak a saját felhasználóit kapcsolja össze.",
      "Du får en kort kode; din ViVeSecBox-bruger indtaster den og godkender tilknytningen. Tilknyt kun dine egne brugere.",
      "Sie erhalten einen kurzen Code; Ihr ViVeSecBox-Benutzer gibt ihn ein und bestätigt die Verknüpfung. Verknüpfen Sie nur Ihre eigenen Benutzer.",
    ],
  "Create a code": ["Kód kérése", "Opret en kode", "Code erzeugen"],
  "Local account": ["Helyi fiók", "Lokal konto", "Lokales Konto"],
  "Your ViVeSecBox user is linked to the local account {account}.": [
    "Az Ön ViVeSecBox-felhasználója össze van kapcsolva a(z) {account} helyi fiókkal.",
    "Din ViVeSecBox-bruger er tilknyttet den lokale konto {account}.",
    "Ihr ViVeSecBox-Benutzer ist mit dem lokalen Konto {account} verknüpft.",
  ],
  "You see its rooms here read-only. The link is removed by that account or by an administrator of the AI Box.":
    [
      "Itt csak olvasásra látja annak szobáit. Az összekapcsolást az a fiók vagy az AI Box rendszergazdája szüntetheti meg.",
      "Du ser dens rum her skrivebeskyttet. Tilknytningen fjernes af den konto eller af en administrator af AI Box.",
      "Sie sehen dessen Räume hier schreibgeschützt. Die Verknüpfung entfernt dieses Konto oder ein Administrator der AI Box.",
    ],
  "The code belongs to the local account {account}.": [
    "A kód a(z) {account} helyi fiókhoz tartozik.",
    "Koden tilhører den lokale konto {account}.",
    "Der Code gehört zum lokalen Konto {account}.",
  ],
  "If you approve, that account reaches your drives on the AI Box's own web page, and you see its rooms here read-only. Only approve your own account.":
    [
      "Ha jóváhagyja, az a fiók eléri az Ön meghajtóit az AI Box saját weboldalán, Ön pedig itt csak olvasásra látja annak szobáit. Csak a saját fiókját hagyja jóvá.",
      "Hvis du godkender, når den konto dine drev på AI Box' egen webside, og du ser dens rum her skrivebeskyttet. Godkend kun din egen konto.",
      "Wenn Sie bestätigen, erreicht dieses Konto Ihre Laufwerke auf der eigenen Webseite der AI Box, und Sie sehen dessen Räume hier schreibgeschützt. Bestätigen Sie nur Ihr eigenes Konto.",
    ],
  "Approve the link": [
    "Összekapcsolás jóváhagyása",
    "Godkend tilknytningen",
    "Verknüpfung bestätigen",
  ],
  "Link your ViVeSecBox user to your local account of the AI Box. Ask for a code on the AI Box's web page (Account menu, Link to the ViVeSecBox) and type it here.":
    [
      "Kapcsolja össze ViVeSecBox-felhasználóját az AI Box helyi fiókjával. Kérjen kódot az AI Box weboldalán (Fiók menü, Összekapcsolás a ViVeSecBox-szal), és írja be ide.",
      "Tilknyt din ViVeSecBox-bruger til din lokale konto i AI Box. Bed om en kode på AI Box' webside (menuen Konto, Tilknyt til ViVeSecBox), og indtast den her.",
      "Verknüpfen Sie Ihren ViVeSecBox-Benutzer mit Ihrem lokalen Konto der AI Box. Fordern Sie auf der Webseite der AI Box einen Code an (Menü Konto, Mit der ViVeSecBox verknüpfen) und geben Sie ihn hier ein.",
    ],
  Code: ["Kód", "Kode", "Code"],
  "Check the code": ["Kód ellenőrzése", "Kontrollér koden", "Code prüfen"],
  "Linked to the local account {account}": [
    "Összekapcsolva a(z) {account} helyi fiókkal",
    "Tilknyttet den lokale konto {account}",
    "Mit dem lokalen Konto {account} verknüpft",
  ],
  "Link your local account": [
    "Helyi fiók összekapcsolása",
    "Tilknyt din lokale konto",
    "Lokales Konto verknüpfen",
  ],
  "ViVeSecBox user: {user}": [
    "ViVeSecBox-felhasználó: {user}",
    "ViVeSecBox-bruger: {user}",
    "ViVeSecBox-Benutzer: {user}",
  ],
  "The office agent is not switched on on this box.": [
    "Ezen a dobozon nincs bekapcsolva az irodai agent.",
    "Kontoragenten er ikke slået til på denne boks.",
    "Der Office-Agent ist auf dieser Box nicht eingeschaltet.",
  ],
  "A folder or file path is not valid.": [
    "Egy mappa vagy fájl elérési útja érvénytelen.",
    "En mappe- eller filsti er ikke gyldig.",
    "Ein Ordner- oder Dateipfad ist ungültig.",
  ],
  "The task request is not valid.": [
    "A feladatkérés érvénytelen.",
    "Opgaveanmodningen er ikke gyldig.",
    "Die Aufgabenanfrage ist ungültig.",
  ],
  "The chosen folders hold no file the task can read.": [
    "A kiválasztott mappákban nincs olyan fájl, amelyet a feladat be tud olvasni.",
    "De valgte mapper indeholder ingen fil, som opgaven kan læse.",
    "Die gewählten Ordner enthalten keine Datei, die die Aufgabe lesen kann.",
  ],
  "The request or the answer is empty.": [
    "A kérés vagy a válasz üres.",
    "Anmodningen eller svaret er tomt.",
    "Die Anfrage oder die Antwort ist leer.",
  ],
  "Too many folders and files: choose at most {n}.": [
    "Túl sok mappa és fájl: legfeljebb {n} választható.",
    "For mange mapper og filer: vælg højst {n}.",
    "Zu viele Ordner und Dateien: Wählen Sie höchstens {n}.",
  ],
  "A parameter is not valid: at most 20, with short names and values.": [
    "Egy paraméter érvénytelen: legfeljebb 20 adható meg, rövid névvel és értékkel.",
    "En parameter er ikke gyldig: højst 20, med korte navne og værdier.",
    "Ein Parameter ist ungültig: höchstens 20, mit kurzen Namen und Werten.",
  ],
  "The request is too long.": [
    "A kérés túl hosszú.",
    "Anmodningen er for lang.",
    "Die Anfrage ist zu lang.",
  ],
  "A folder or file is outside the rooms you may use.": [
    "Egy mappa vagy fájl kívül esik azokon a szobákon, amelyeket használhat.",
    "En mappe eller fil ligger uden for de rum, du må bruge.",
    "Ein Ordner oder eine Datei liegt außerhalb der Räume, die Sie nutzen dürfen.",
  ],
  "Some of the chosen files or folders do not exist or could not be fetched.": [
    "A kiválasztott fájlok vagy mappák egy része nem létezik, vagy nem sikerült lekérni.",
    "Nogle af de valgte filer eller mapper findes ikke eller kunne ikke hentes.",
    "Einige der gewählten Dateien oder Ordner existieren nicht oder konnten nicht abgerufen werden.",
  ],
  "Too many of your tasks are waiting. Try again when one has finished.": [
    "Túl sok feladata várakozik. Próbálja újra, amikor valamelyik befejeződött.",
    "For mange af dine opgaver venter. Prøv igen, når en af dem er færdig.",
    "Zu viele Ihrer Aufgaben warten. Versuchen Sie es erneut, wenn eine abgeschlossen ist.",
  ],
  "The files cannot be reached right now. Try again later.": [
    "A fájlok most nem érhetők el. Próbálja újra később.",
    "Filerne kan ikke nås lige nu. Prøv igen senere.",
    "Die Dateien sind gerade nicht erreichbar. Versuchen Sie es später erneut.",
  ],
  "The chosen folders hold more files than a task may read.": [
    "A kiválasztott mappákban több fájl van, mint amennyit egy feladat beolvashat.",
    "De valgte mapper indeholder flere filer, end en opgave må læse.",
    "Die gewählten Ordner enthalten mehr Dateien, als eine Aufgabe lesen darf.",
  ],
  "The chosen files are larger than a task may read.": [
    "A kiválasztott fájlok nagyobbak, mint amennyit egy feladat beolvashat.",
    "De valgte filer er større, end en opgave må læse.",
    "Die gewählten Dateien sind größer, als eine Aufgabe lesen darf.",
  ],
  "The files could not be read right now. Try again later.": [
    "A fájlokat most nem sikerült beolvasni. Próbálja újra később.",
    "Filerne kunne ikke læses lige nu. Prøv igen senere.",
    "Die Dateien konnten gerade nicht gelesen werden. Versuchen Sie es später erneut.",
  ],
  "A table of the chosen files could not be loaded for the task.": [
    "A kiválasztott fájlok egyik táblázatát nem sikerült betölteni a feladathoz.",
    "En tabel i de valgte filer kunne ikke indlæses til opgaven.",
    "Eine Tabelle der gewählten Dateien konnte nicht für die Aufgabe geladen werden.",
  ],
  "The task stopped on an internal error of the box. Try again; if it happens again, tell your administrator.":
    [
      "A feladat a box belső hibája miatt leállt. Próbálja újra; ha ismét előfordul, szóljon a rendszergazdának.",
      "Opgaven stoppede på grund af en intern fejl i boksen. Prøv igen; sker det igen, så kontakt din administrator.",
      "Die Aufgabe wurde wegen eines internen Fehlers der Box abgebrochen. Versuchen Sie es erneut; tritt es wieder auf, wenden Sie sich an Ihren Administrator.",
    ],
  "This question has already been answered.": [
    "Erre a kérdésre már érkezett válasz.",
    "Dette spørgsmål er allerede besvaret.",
    "Diese Frage wurde bereits beantwortet.",
  ],
  "The box did not recognise the question of this answer.": [
    "A doboz nem ismerte fel, melyik kérdésre szól ez a válasz.",
    "Boksen genkendte ikke spørgsmålet til dette svar.",
    "Die Box hat die Frage zu dieser Antwort nicht erkannt.",
  ],
  "There is no result to approve yet.": [
    "Még nincs jóváhagyható eredmény.",
    "Der er endnu intet resultat at godkende.",
    "Es gibt noch kein Ergebnis zum Freigeben.",
  ],
  "Approve the result before saving it.": [
    "Mentés előtt hagyja jóvá az eredményt.",
    "Godkend resultatet, før du gemmer det.",
    "Geben Sie das Ergebnis frei, bevor Sie es speichern.",
  ],
  "The language model is not available right now. Try again later.": [
    "A nyelvi modell most nem érhető el. Próbálja újra később.",
    "Sprogmodellen er ikke tilgængelig lige nu. Prøv igen senere.",
    "Das Sprachmodell ist gerade nicht verfügbar. Versuchen Sie es später erneut.",
  ],
  "The task was stopped.": [
    "A feladat leállt.",
    "Opgaven blev stoppet.",
    "Die Aufgabe wurde gestoppt.",
  ],
  "Your access is locked.": [
    "A hozzáférése zárolva van.",
    "Din adgang er låst.",
    "Ihr Zugriff ist gesperrt.",
  ],
  "The box cannot log the request right now, so it does not run it.": [
    "A doboz most nem tudja naplózni a kérést, ezért nem futtatja.",
    "Boksen kan ikke logge anmodningen lige nu, så den kører den ikke.",
    "Die Box kann die Anfrage gerade nicht protokollieren und führt sie daher nicht aus.",
  ],
  "This proposal has expired or has already been started.": [
    "Ez a javaslat lejárt, vagy már elindították.",
    "Dette forslag er udløbet eller er allerede startet.",
    "Dieser Vorschlag ist abgelaufen oder wurde bereits gestartet.",
  ],
  "A chosen folder or file, or the task, was not found, or you may not see it.": [
    "Egy kiválasztott mappa vagy fájl, illetve a feladat nem található, vagy Ön nem láthatja.",
    "En valgt mappe eller fil, eller opgaven, blev ikke fundet, eller du må ikke se den.",
    "Ein gewählter Ordner, eine Datei oder die Aufgabe wurde nicht gefunden, oder Sie dürfen sie nicht sehen.",
  ],
  "The box refused the request.": [
    "A doboz elutasította a kérést.",
    "Boksen afviste anmodningen.",
    "Die Box hat die Anfrage abgelehnt.",
  ],
  "The box did not answer.": [
    "A doboz nem válaszolt.",
    "Boksen svarede ikke.",
    "Die Box hat nicht geantwortet.",
  ],
  "The task produced no result.": [
    "A feladat nem adott eredményt.",
    "Opgaven gav intet resultat.",
    "Die Aufgabe hat kein Ergebnis geliefert.",
  ],
  "No result: the reason and what is missing": [
    "Nincs eredmény: az ok és ami hiányzik",
    "Intet resultat: årsagen og det, der mangler",
    "Kein Ergebnis: der Grund und was fehlt",
  ],
  "Waiting in the queue (position {n}).": [
    "Várakozik a sorban ({n}. hely).",
    "Venter i køen (plads {n}).",
    "Wartet in der Warteschlange (Position {n}).",
  ],
  "The model is busy with other work – waiting in the queue (position {n})…": [
    "A modell most más munkán dolgozik – a kérdés a sorban várakozik ({n}. hely)…",
    "Modellen arbejder på andet lige nu – spørgsmålet venter i køen (plads {n})…",
    "Das Modell ist gerade mit anderen Aufgaben beschäftigt – die Frage wartet in der Warteschlange (Position {n})…",
  ],
  "Loading the language model – the first answer after a pause takes longer…": [
    "A nyelvi modell betöltése folyamatban – szünet után az első válasz tovább tart…",
    "Sprogmodellen indlæses – det første svar efter en pause tager længere tid…",
    "Das Sprachmodell wird geladen – die erste Antwort nach einer Pause dauert länger…",
  ],
  "Waiting in the queue.": [
    "Várakozik a sorban.",
    "Venter i køen.",
    "Wartet in der Warteschlange.",
  ],
  "Estimated time left: under 1 min": [
    "Becsült hátralévő idő: 1 percnél kevesebb",
    "Anslået tid tilbage: under 1 min",
    "Geschätzte Restzeit: unter 1 Min.",
  ],
  "Estimated time left: about {n} min": [
    "Becsült hátralévő idő: kb. {n} perc",
    "Anslået tid tilbage: ca. {n} min",
    "Geschätzte Restzeit: ca. {n} Min.",
  ],
  "Estimated time left: about {a}–{b} min": [
    "Becsült hátralévő idő: kb. {a}–{b} perc",
    "Anslået tid tilbage: ca. {a}–{b} min",
    "Geschätzte Restzeit: ca. {a}–{b} Min.",
  ],
  "Estimate after the second step": [
    "Becslés a második lépés után",
    "Skøn efter andet trin",
    "Schätzung nach dem zweiten Schritt",
  ],
  "Checking the result: no time estimate": [
    "Az eredmény ellenőrzése: nincs időbecslés",
    "Resultatet kontrolleres: intet tidsskøn",
    "Das Ergebnis wird geprüft: keine Zeitschätzung",
  ],
  "Taking longer than usual: no time estimate": [
    "A szokásosnál tovább tart: nincs időbecslés",
    "Tager længere tid end normalt: intet tidsskøn",
    "Dauert länger als üblich: keine Zeitschätzung",
  ],
  "Estimate after the first finished tasks": [
    "Becslés az első befejezett feladatok után",
    "Skøn efter de første afsluttede opgaver",
    "Schätzung nach den ersten abgeschlossenen Aufgaben",
  ],
  "Task finished": ["Feladat befejeződött", "Opgaven er afsluttet", "Aufgabe beendet"],
  "Notify me when a task finishes": [
    "Értesítést kérek, ha egy feladat befejeződik",
    "Giv mig besked, når en opgave er afsluttet",
    "Benachrichtigen, wenn eine Aufgabe beendet ist",
  ],
  "Step {done} of {total}.": [
    "{done}. lépés a(z) {total}-ből.",
    "Trin {done} af {total}.",
    "Schritt {done} von {total}.",
  ],
  "The task was interrupted (the box restarted).": [
    "A feladat megszakadt (a doboz újraindult).",
    "Opgaven blev afbrudt (boksen genstartede).",
    "Die Aufgabe wurde unterbrochen (die Box wurde neu gestartet).",
  ],
  "Answered: the task continues as a new run.": [
    "Megválaszolva: a feladat új futásként folytatódik.",
    "Besvaret: opgaven fortsætter som en ny kørsel.",
    "Beantwortet: Die Aufgabe läuft als neuer Durchlauf weiter.",
  ],
  Answered: ["Megválaszolva", "Besvaret", "Beantwortet"],
  "{title} – refinement": ["{title} – finomítás", "{title} – forfining", "{title} – Verfeinerung"],
  "Add folders or files": [
    "Mappák vagy fájlok hozzáadása",
    "Tilføj mapper eller filer",
    "Ordner oder Dateien hinzufügen",
  ],
  "Does the answer refer to a file the task did not read? Add it here: it joins the task's files.":
    [
      "A válasz olyan fájlra utal, amelyet a feladat nem olvasott? Itt hozzáadhatja: bekerül a feladat fájljai közé.",
      "Henviser svaret til en fil, som opgaven ikke har læst? Tilføj den her: den kommer med blandt opgavens filer.",
      "Bezieht sich die Antwort auf eine Datei, die die Aufgabe nicht gelesen hat? Fügen Sie sie hier hinzu: Sie wird zu den Dateien der Aufgabe hinzugefügt.",
    ],
  "The task's questions were answered {n} times, so it no longer stopped to ask: what was still open was computed with the assumed answer. Check the open questions in the result.":
    [
      "A feladat kérdéseire {n} alkalommal érkezett válasz, ezért már nem állt meg újabb kérdéssel: ami még nyitott maradt, azt a feltételezett válasszal számolta. Ellenőrizze az eredményben a nyitott kérdéseket.",
      "Opgavens spørgsmål blev besvaret {n} gange, så den stoppede ikke for at spørge igen: det, der stadig var åbent, blev beregnet med det antagne svar. Kontrollér de åbne spørgsmål i resultatet.",
      "Die Fragen der Aufgabe wurden {n}-mal beantwortet, daher hielt sie nicht erneut für eine Frage an: Was noch offen war, wurde mit der angenommenen Antwort berechnet. Prüfen Sie die offenen Fragen im Ergebnis.",
    ],
  "Ready: check the result, then approve it.": [
    "Kész: ellenőrizze az eredményt, majd hagyja jóvá.",
    "Klar: kontrollér resultatet, og godkend det derefter.",
    "Fertig: Prüfen Sie das Ergebnis und geben Sie es dann frei.",
  ],
  "Partly ready: some figures were not computed or a control failed.": [
    "Részben kész: néhány számot nem sikerült kiszámítani, vagy egy kontroll nem teljesült.",
    "Delvist klar: nogle tal blev ikke beregnet, eller en kontrol fejlede.",
    "Teilweise fertig: Einige Zahlen wurden nicht berechnet oder eine Kontrolle ist fehlgeschlagen.",
  ],
  "The task has a question for you.": [
    "A feladatnak kérdése van Önhöz.",
    "Opgaven har et spørgsmål til dig.",
    "Die Aufgabe hat eine Frage an Sie.",
  ],
  "This whole folder": ["Az egész mappa", "Hele denne mappe", "Dieser ganze Ordner"],
  "No result": ["Nincs eredmény", "Intet resultat", "Kein Ergebnis"],
  "Partly ready": ["Részben kész", "Delvist klar", "Teilweise fertig"],
  "Has a question": ["Kérdése van", "Har et spørgsmål", "Hat eine Frage"],
  "The folder could not be listed.": [
    "A mappa tartalmát nem sikerült lekérni.",
    "Mappen kunne ikke vises.",
    "Der Ordner konnte nicht aufgelistet werden.",
  ],
  "At most {n} folders and files can be chosen.": [
    "Legfeljebb {n} mappa és fájl választható.",
    "Der kan højst vælges {n} mapper og filer.",
    "Es können höchstens {n} Ordner und Dateien gewählt werden.",
  ],
  "Parameter name": ["Paraméter neve", "Parameternavn", "Parametername"],
  "Parameter value": ["Paraméter értéke", "Parameterværdi", "Parameterwert"],
  "Add parameter": ["Paraméter hozzáadása", "Tilføj parameter", "Parameter hinzufügen"],
  "Task on files": ["Feladat fájlokon", "Opgave på filer", "Aufgabe mit Dateien"],
  "The task reads every chosen file in full and computes its result from them. Write what it should do, then send.":
    [
      "A feladat minden kiválasztott fájlt teljes egészében beolvas, és ezekből számítja ki az eredményt. Írja meg, mit tegyen, majd küldje el.",
      "Opgaven læser hver valgt fil helt og beregner sit resultat ud fra dem. Skriv, hvad den skal gøre, og send.",
      "Die Aufgabe liest jede gewählte Datei vollständig und berechnet daraus ihr Ergebnis. Schreiben Sie, was sie tun soll, und senden Sie es ab.",
    ],
  "Files are chosen, so the switch is on Task: your message runs as a task on them.": [
    "Fájlokat választott ki, ezért a kapcsoló Feladaton áll: az üzenete feladatként fut rajtuk.",
    "Der er valgt filer, så kontakten står på Opgave: din besked køres som en opgave på dem.",
    "Es sind Dateien gewählt, daher steht der Schalter auf Aufgabe: Ihre Nachricht läuft als Aufgabe auf ihnen.",
  ],
  "Back to chat": ["Vissza a chathez", "Tilbage til chat", "Zurück zum Chat"],
  "Hide the file list": ["Fájllista elrejtése", "Skjul fillisten", "Dateiliste ausblenden"],
  "Choose folders and files": [
    "Mappák és fájlok kiválasztása",
    "Vælg mapper og filer",
    "Ordner und Dateien wählen",
  ],
  Parameters: ["Paraméterek", "Parametre", "Parameter"],
  "Values the task should use, for example reference_date = 2026-06-30.": [
    "A feladat által használandó értékek, például reference_date = 2026-06-30.",
    "Værdier, opgaven skal bruge, for eksempel reference_date = 2026-06-30.",
    "Werte, die die Aufgabe verwenden soll, zum Beispiel reference_date = 2026-06-30.",
  ],
  "Loading…": ["Betöltés…", "Indlæser…", "Wird geladen…"],
  "Answer the question": ["Válaszoljon a kérdésre", "Besvar spørgsmålet", "Frage beantworten"],
  "Open the result": ["Eredmény megnyitása", "Åbn resultatet", "Ergebnis öffnen"],
  "Show the steps": ["Lépések megjelenítése", "Vis trinnene", "Schritte anzeigen"],
  "The task needs your answer before it computes anything.": [
    "A feladatnak az Ön válaszára van szüksége, mielőtt bármit kiszámítana.",
    "Opgaven skal have dit svar, før den beregner noget.",
    "Die Aufgabe braucht Ihre Antwort, bevor sie etwas berechnet.",
  ],
  "Or write another answer": [
    "Vagy írjon más választ",
    "Eller skriv et andet svar",
    "Oder schreiben Sie eine andere Antwort",
  ],
  "Your answer": ["Az Ön válasza", "Dit svar", "Ihre Antwort"],
  "Send the answers": ["Válaszok elküldése", "Send svarene", "Antworten senden"],
  "The file was not put on a drive (there is no drive connection from here).": [
    "A fájl nem került meghajtóra (innen nincs kapcsolat a meghajtókkal).",
    "Filen blev ikke lagt på et drev (der er ingen drevforbindelse herfra).",
    "Die Datei wurde nicht auf einem Laufwerk abgelegt (von hier gibt es keine Laufwerksverbindung).",
  ],
  "The file was not put on a drive (the app was not opened from a ViVeSecBox room with a drive).": [
    "A fájl nem került meghajtóra (az alkalmazást nem meghajtós ViVeSecBox-szobából nyitották meg).",
    "Filen blev ikke lagt på et drev (appen blev ikke åbnet fra et ViVeSecBox-rum med et drev).",
    "Die Datei wurde nicht auf einem Laufwerk abgelegt (die App wurde nicht aus einem ViVeSecBox-Raum mit Laufwerk geöffnet).",
  ],
  "You may not write into this room.": [
    "Ebbe a szobába nem írhat.",
    "Du må ikke skrive i dette rum.",
    "Sie dürfen in diesen Raum nicht schreiben.",
  ],
  "This room does not accept this file type.": [
    "Ez a szoba nem fogadja ezt a fájltípust.",
    "Dette rum accepterer ikke denne filtype.",
    "Dieser Raum akzeptiert diesen Dateityp nicht.",
  ],
  "The result folder is outside your rooms.": [
    "Az eredménymappa kívül esik az Ön szobáin.",
    "Resultatmappen ligger uden for dine rum.",
    "Der Ergebnisordner liegt außerhalb Ihrer Räume.",
  ],
  "A file stands where the result folder should be.": [
    "Az eredménymappa helyén egy fájl van.",
    "Der ligger en fil, hvor resultatmappen skulle være.",
    "An der Stelle des Ergebnisordners liegt eine Datei.",
  ],
  "A file of that name already exists.": [
    "Már létezik ilyen nevű fájl.",
    "Der findes allerede en fil med det navn.",
    "Eine Datei mit diesem Namen existiert bereits.",
  ],
  "The drive did not take the file ({reason}).": [
    "A meghajtó nem fogadta a fájlt ({reason}).",
    "Drevet modtog ikke filen ({reason}).",
    "Das Laufwerk hat die Datei nicht angenommen ({reason}).",
  ],
  "Saved to {path}.": ["Mentve ide: {path}.", "Gemt i {path}.", "Gespeichert unter {path}."],
  "The file can be downloaded here.": [
    "A fájl itt letölthető.",
    "Filen kan downloades her.",
    "Die Datei kann hier heruntergeladen werden.",
  ],
  "The file could not be downloaded.": [
    "A fájlt nem sikerült letölteni.",
    "Filen kunne ikke downloades.",
    "Die Datei konnte nicht heruntergeladen werden.",
  ],
  "The file is ready to download.": [
    "A fájl letölthető.",
    "Filen er klar til download.",
    "Die Datei steht zum Herunterladen bereit.",
  ],
  "Open the continued task": [
    "A folytatott feladat megnyitása",
    "Åbn den fortsatte opgave",
    "Fortgesetzte Aufgabe öffnen",
  ],
  "Refine the result": ["Eredmény finomítása", "Finpuds resultatet", "Ergebnis verfeinern"],
  "What should change or be added? The task runs again on the same files, with the original request, the conversation and this result.":
    [
      "Mi változzon, vagy mi kerüljön bele? A feladat ugyanazokon a fájlokon fut újra, az eredeti kéréssel, a beszélgetéssel és ezzel az eredménnyel együtt.",
      "Hvad skal ændres eller tilføjes? Opgaven kører igen på de samme filer, med den oprindelige anmodning, samtalen og dette resultat.",
      "Was soll sich ändern oder hinzukommen? Die Aufgabe läuft erneut auf denselben Dateien, mit der ursprünglichen Anfrage, der Unterhaltung und diesem Ergebnis.",
    ],
  Refine: ["Finomítás", "Finpuds", "Verfeinern"],
  "Open the refined task": [
    "A finomított feladat megnyitása",
    "Åbn den finpudsede opgave",
    "Verfeinerte Aufgabe öffnen",
  ],
  "Open the earlier task": [
    "A korábbi feladat megnyitása",
    "Åbn den tidligere opgave",
    "Frühere Aufgabe öffnen",
  ],
  "Original request: {query}": [
    "Eredeti kérés: {query}",
    "Oprindelig anmodning: {query}",
    "Ursprüngliche Anfrage: {query}",
  ],
  "Read together with the conversation and the previous result.": [
    "A beszélgetéssel és az előző eredménnyel együtt értelmezve.",
    "Læst sammen med samtalen og det forrige resultat.",
    "Zusammen mit der Unterhaltung und dem vorigen Ergebnis gelesen.",
  ],
  "Check the result above. It can be saved as DOCX or XLSX only after you approved it.": [
    "Ellenőrizze a fenti eredményt. DOCX-ként vagy XLSX-ként csak a jóváhagyása után menthető.",
    "Kontrollér resultatet ovenfor. Det kan kun gemmes som DOCX eller XLSX, efter du har godkendt det.",
    "Prüfen Sie das Ergebnis oben. Es kann erst nach Ihrer Freigabe als DOCX oder XLSX gespeichert werden.",
  ],
  "Approve the result": ["Eredmény jóváhagyása", "Godkend resultatet", "Ergebnis freigeben"],
  "Approved at {time}.": ["Jóváhagyva: {time}.", "Godkendt {time}.", "Freigegeben am {time}."],
  "Approved.": ["Jóváhagyva.", "Godkendt.", "Freigegeben."],
  "Save as DOCX": ["Mentés DOCX-ként", "Gem som DOCX", "Als DOCX speichern"],
  "Save as XLSX": ["Mentés XLSX-ként", "Gem som XLSX", "Als XLSX speichern"],
  "Save as PDF": ["Mentés PDF-ként", "Gem som PDF", "Als PDF speichern"],
  "Saved to {path} as {format}.": [
    "Mentve ide: {path}, {format} formátumban.",
    "Gemt i {path} som {format}.",
    "Gespeichert unter {path} als {format}.",
  ],
  "Asked for in the request: {format}": [
    "A kérésben kért formátum: {format}",
    "Format, der er bedt om i forespørgslen: {format}",
    "In der Anfrage gewünschtes Format: {format}",
  ],
  "Not read by the task": [
    "A feladat nem olvasta be",
    "Ikke læst af opgaven",
    "Von der Aufgabe nicht gelesen",
  ],
  "Untested calculation": [
    "Nem tesztelt számítás",
    "Ikke-testet beregning",
    "Ungetestete Berechnung",
  ],
  "Tested calculation": ["Tesztelt számítás", "Testet beregning", "Getestete Berechnung"],
  "Computed by a query written for this task, not a tested calculation.": [
    "Egy erre a feladatra írt lekérdezés számította ki, nem tesztelt számítás.",
    "Beregnet af en forespørgsel skrevet til denne opgave, ikke en testet beregning.",
    "Berechnet von einer für diese Aufgabe geschriebenen Abfrage, keine getestete Berechnung.",
  ],
  "The figures of the tested calculation {method}, in the order chosen for this task.": [
    "A(z) {method} tesztelt számítás számai, az erre a feladatra választott sorrendben.",
    "Tallene fra den testede beregning {method}, i den rækkefølge, der er valgt til denne opgave.",
    "Die Zahlen der getesteten Berechnung {method}, in der für diese Aufgabe gewählten Reihenfolge.",
  ],
  "Computed by the tested calculation {method}.": [
    "A(z) {method} tesztelt számítás számította ki.",
    "Beregnet af den testede beregning {method}.",
    "Berechnet von der getesteten Berechnung {method}.",
  ],
  "{n} rows.": ["{n} sor.", "{n} rækker.", "{n} Zeilen."],
  "The preview shows the first {shown}; every row is in the XLSX workbook.": [
    "Az előnézet az első {shown} sort mutatja; minden sor benne van az XLSX-munkafüzetben.",
    "Forhåndsvisningen viser de første {shown}; alle rækker er i XLSX-projektmappen.",
    "Die Vorschau zeigt die ersten {shown}; alle Zeilen stehen in der XLSX-Arbeitsmappe.",
  ],
  passed: ["teljesült", "bestået", "bestanden"],
  "failed: {n} rows break it": [
    "nem teljesült: {n} sor sérti",
    "fejlet: {n} rækker bryder den",
    "fehlgeschlagen: {n} Zeilen verletzen sie",
  ],
  "skipped: the method's own checks cover it": [
    "kihagyva: a módszer saját ellenőrzései lefedik",
    "sprunget over: metodens egne kontroller dækker den",
    "übersprungen: die eigenen Prüfungen der Methode decken sie ab",
  ],
  "not checked": ["nincs ellenőrizve", "ikke kontrolleret", "nicht geprüft"],
  "Draft — not saved yet": [
    "Piszkozat — még nincs mentve",
    "Kladde — endnu ikke gemt",
    "Entwurf — noch nicht gespeichert",
  ],
  "Approved result — not saved yet": [
    "Jóváhagyott eredmény — még nincs mentve",
    "Godkendt resultat — endnu ikke gemt",
    "Freigegebenes Ergebnis — noch nicht gespeichert",
  ],
  "Approved result — saved": [
    "Jóváhagyott eredmény — mentve",
    "Godkendt resultat — gemt",
    "Freigegebenes Ergebnis — gespeichert",
  ],
  "Task result": ["A feladat eredménye", "Opgavens resultat", "Ergebnis der Aufgabe"],
  "Result tables": ["Eredménytáblák", "Resultattabeller", "Ergebnistabellen"],
  Controls: ["Kontrollok", "Kontroller", "Kontrollen"],
  "Not computed": ["Nem számított értékek", "Ikke beregnet", "Nicht berechnet"],
  Assumptions: ["Feltételezések", "Antagelser", "Annahmen"],
  "Not covered": ["Nem lefedett", "Ikke dækket", "Nicht abgedeckt"],
  "Open questions": ["Nyitott kérdések", "Åbne spørgsmål", "Offene Fragen"],
  "Assumed answer: {answer}": [
    "Feltételezett válasz: {answer}",
    "Antaget svar: {answer}",
    "Angenommene Antwort: {answer}",
  ],
  "No source, left open": [
    "Nincs forrás, nyitva maradt",
    "Ingen kilde, efterladt åben",
    "Keine Quelle, offen gelassen",
  ],
  Methods: ["Módszerek", "Metoder", "Methoden"],
  "tested calculation, its figures are the method's own": [
    "tesztelt számítás, a számai a módszer saját számai",
    "testet beregning, tallene er metodens egne",
    "getestete Berechnung, ihre Zahlen sind die der Methode",
  ],
  "followed as a guide by queries written for this task": [
    "útmutatóként követték az erre a feladatra írt lekérdezések",
    "fulgt som vejledning af forespørgsler skrevet til denne opgave",
    "als Leitfaden befolgt von Abfragen, die für diese Aufgabe geschrieben wurden",
  ],
  Sources: ["Források", "Kilder", "Quellen"],
  "Source {n}": ["Forrás {n}", "Kilde {n}", "Quelle {n}"],
  "Source {n}: {name}": ["Forrás {n}: {name}", "Kilde {n}: {name}", "Quelle {n}: {name}"],
  "{n} rows": ["{n} sor", "{n} rækker", "{n} Zeilen"],
  document: ["dokumentum", "dokument", "Dokument"],
  Trace: ["Nyomvonal", "Sporing", "Ablaufprotokoll"],
  "Run as a task on these files?": [
    "Futtassam feladatként ezeken a fájlokon?",
    "Skal den køres som en opgave på disse filer?",
    "Als Aufgabe mit diesen Dateien ausführen?",
  ],
  "A task reads the chosen files in full and computes the result from them. Nothing runs until you start it.":
    [
      "A feladat teljes egészében beolvassa a kiválasztott fájlokat, és ezekből számítja ki az eredményt. Amíg el nem indítja, semmi sem fut.",
      "En opgave læser de valgte filer helt og beregner resultatet ud fra dem. Intet kører, før du starter den.",
      "Eine Aufgabe liest die gewählten Dateien vollständig und berechnet daraus das Ergebnis. Nichts läuft, bevor Sie sie starten.",
    ],
  "No file matched the request (searched for: {words}). Choose the files yourself.": [
    "Egy fájl sem illett a kéréshez (keresett szavak: {words}). Válassza ki a fájlokat maga.",
    "Ingen fil matchede anmodningen (søgt efter: {words}). Vælg selv filerne.",
    "Keine Datei passte zur Anfrage (gesucht nach: {words}). Wählen Sie die Dateien selbst.",
  ],
  "the whole folder, {n} files": [
    "az egész mappa, {n} fájl",
    "hele mappen, {n} filer",
    "der ganze Ordner, {n} Dateien",
  ],
  "{n} more matching files were left out (at most {max} are proposed).": [
    "További {n} illeszkedő fájl kimaradt (legfeljebb {max} kerül a javaslatba).",
    "{n} flere matchende filer blev udeladt (der foreslås højst {max}).",
    "{n} weitere passende Dateien wurden weggelassen (höchstens {max} werden vorgeschlagen).",
  ],
  // W1: files just below the proposed ones, shown unselected.
  "Maybe related, not selected (add them if the task needs them)": [
    "Talán ide tartozik, nincs kijelölve (adja hozzá, ha a feladathoz kell)",
    "Måske relevant, ikke valgt (tilføj dem, hvis opgaven skal bruge dem)",
    "Vielleicht zugehörig, nicht ausgewählt (fügen Sie sie hinzu, wenn die Aufgabe sie braucht)",
  ],
  // R-K3: a selection over the file limit of one task run.
  "This selection has {n} files; one run of a task reads at most {max}.": [
    "Ez a kijelölés {n} fájl; egy feladatfutás legfeljebb {max} fájlt olvas.",
    "Udvalget har {n} filer; en kørsel af en opgave læser højst {max}.",
    "Diese Auswahl hat {n} Dateien; ein Aufgabenlauf liest höchstens {max}.",
  ],
  "This request is a free-text analysis: its results cannot be combined over batches.": [
    "Ez a kérés szabad szöveges elemzés: az eredményei kötegenként nem vonhatók össze.",
    "Anmodningen er en fritekstanalyse: dens resultater kan ikke lægges sammen over portioner.",
    "Diese Anfrage ist eine Freitextanalyse: ihre Ergebnisse lassen sich nicht über Stapel zusammenführen.",
  ],
  "Run it in {n} batches: the counts, totals and lists of the batches are combined.": [
    "Futtatás {n} kötegben: a kötegek darabszámait, összegeit és listáit a doboz összevonja.",
    "Kør den i {n} portioner: portionernes antal, summer og lister lægges sammen.",
    "In {n} Stapeln ausführen: Anzahlen, Summen und Listen der Stapel werden zusammengeführt.",
  ],
  "Too many files even in batches (at most {n} batches of {max} files).": [
    "Kötegekben is túl sok fájl (legfeljebb {n} köteg, egyenként {max} fájl).",
    "For mange filer selv i portioner (højst {n} portioner à {max} filer).",
    "Auch in Stapeln zu viele Dateien (höchstens {n} Stapel zu je {max} Dateien).",
  ],
  "Read only the first {max} files (in folder order); the rest is left out.": [
    "Csak az első {max} fájl olvasása (mappasorrendben); a többi kimarad.",
    "Læs kun de første {max} filer (i mapperækkefølge); resten udelades.",
    "Nur die ersten {max} Dateien lesen (in Ordnerreihenfolge); der Rest bleibt weg.",
  ],
  "Or narrow the selection:": [
    "Vagy szűkítse a kijelölést:",
    "Eller afgræns udvalget:",
    "Oder grenzen Sie die Auswahl ein:",
  ],
  "only {type} ({n})": ["csak {type} ({n})", "kun {type} ({n})", "nur {type} ({n})"],
  "only {folder} ({n})": ["csak {folder} ({n})", "kun {folder} ({n})", "nur {folder} ({n})"],
  "{n} files: one run of a task reads them all.": [
    "{n} fájl: egy feladatfutás mindet elolvassa.",
    "{n} filer: en kørsel af en opgave læser dem alle.",
    "{n} Dateien: ein Aufgabenlauf liest sie alle.",
  ],
  "Every file type": ["Minden fájltípus", "Alle filtyper", "Alle Dateitypen"],
  "Only these file types are read: {types}.": [
    "Csak ezek a fájltípusok kerülnek beolvasásra: {types}.",
    "Kun disse filtyper læses: {types}.",
    "Nur diese Dateitypen werden gelesen: {types}.",
  ],
  "This selection has {n} files; one run of a task reads at most {max}. Show the files to choose how it runs.":
    [
      "Ez a kijelölés {n} fájl; egy feladatfutás legfeljebb {max} fájlt olvas. A futás módját a fájlok megjelenítése után választhatja ki.",
      "Udvalget har {n} filer; en kørsel af en opgave læser højst {max}. Vis filerne for at vælge, hvordan den kører.",
      "Diese Auswahl hat {n} Dateien; ein Aufgabenlauf liest höchstens {max}. Zeigen Sie die Dateien an, um die Ausführung zu wählen.",
    ],
  "The selection is too large even in batches. Narrow it to a subfolder or a file type.": [
    "A kijelölés kötegekben is túl nagy. Szűkítse egy almappára vagy egy fájltípusra.",
    "Udvalget er for stort selv i portioner. Afgræns det til en undermappe eller en filtype.",
    "Die Auswahl ist auch in Stapeln zu groß. Grenzen Sie sie auf einen Unterordner oder einen Dateityp ein.",
  ],
  "The results of this request cannot be combined over batches: read only the first files or narrow the selection.":
    [
      "Ennek a kérésnek az eredményei kötegenként nem vonhatók össze: olvassa csak az első fájlokat, vagy szűkítse a kijelölést.",
      "Resultaterne af denne anmodning kan ikke lægges sammen over portioner: læs kun de første filer, eller afgræns udvalget.",
      "Die Ergebnisse dieser Anfrage lassen sich nicht über Stapel zusammenführen: Lesen Sie nur die ersten Dateien oder grenzen Sie die Auswahl ein.",
    ],
  "The way the task should read the files is not valid.": [
    "A fájlok beolvasásának megadott módja érvénytelen.",
    "Den måde, opgaven skal læse filerne på, er ikke gyldig.",
    "Die Art, wie die Aufgabe die Dateien lesen soll, ist ungültig.",
  ],
  "Batch {k} of {n}.": ["{k}/{n}. köteg.", "Portion {k} af {n}.", "Stapel {k} von {n}."],
  "From the request:": ["A kérésből:", "Fra anmodningen:", "Aus der Anfrage:"],
  "Started as a task.": [
    "Feladatként elindítva.",
    "Startet som en opgave.",
    "Als Aufgabe gestartet.",
  ],
  "Dismissed.": ["Elvetve.", "Afvist.", "Verworfen."],
  "This proposal has expired.": [
    "Ez a javaslat lejárt.",
    "Dette forslag er udløbet.",
    "Dieser Vorschlag ist abgelaufen.",
  ],
  "Start the task": ["Feladat indítása", "Start opgaven", "Aufgabe starten"],
  "Open the task": ["Feladat megnyitása", "Åbn opgaven", "Aufgabe öffnen"],
  "Open on the drive": ["Megnyitás a meghajtón", "Åbn på drevet", "Auf dem Laufwerk öffnen"],
  Dismiss: ["Elvetés", "Afvis", "Verwerfen"],
  "The box did not make a proposal for this request.": [
    "A doboz nem tett javaslatot erre a kérésre.",
    "Boksen kom ikke med et forslag til denne anmodning.",
    "Die Box hat für diese Anfrage keinen Vorschlag gemacht.",
  ],
  "Shall I run this as a task over whole files?": [
    "Futtassam feladatként, teljes fájlokon?",
    "Skal jeg køre dette som en opgave på hele filer?",
    "Soll ich das als Aufgabe über ganze Dateien ausführen?",
  ],
  "Run as a task": ["Futtatás feladatként", "Kør som opgave", "Als Aufgabe ausführen"],
  "not a valid path": ["érvénytelen elérési út", "ikke en gyldig sti", "kein gültiger Pfad"],
  "outside your rooms": ["kívül esik az Ön szobáin", "uden for dine rum", "außerhalb Ihrer Räume"],
  "hidden or temporary file": [
    "rejtett vagy ideiglenes fájl",
    "skjult eller midlertidig fil",
    "versteckte oder temporäre Datei",
  ],
  "in the result folder": ["az eredménymappában van", "i resultatmappen", "im Ergebnisordner"],
  "left out of search by its name": [
    "a neve miatt kimarad a keresésből",
    "udeladt af søgningen på grund af navnet",
    "wegen des Namens von der Suche ausgeschlossen",
  ],
  "Not searched": ["Keresésen kívül", "Uden for søgning", "Nicht in der Suche"],
  "Left out of search because of its name or its folder's name. Select it to use it anyway.": [
    "A saját vagy a mappája neve miatt kimarad a keresésből. Jelöld ki, ha mégis használni szeretnéd.",
    "Udeladt af søgningen på grund af sit eget navn eller mappens navn. Vælg den for alligevel at bruge den.",
    "Wegen des eigenen Namens oder des Ordnernamens von der Suche ausgeschlossen. Wählen Sie es aus, um es trotzdem zu verwenden.",
  ],
  "Left out of search: folders and files whose name starts with": [
    "Kimarad a keresésből minden mappa és fájl, amelynek neve így kezdődik:",
    "Udeladt af søgningen: mapper og filer, hvis navn begynder med",
    "Von der Suche ausgeschlossen: Ordner und Dateien, deren Name beginnt mit",
  ],
  "too many files": ["túl sok fájl", "for mange filer", "zu viele Dateien"],
  "too large": ["túl nagy", "for stor", "zu groß"],
  "the text recognition (OCR) of this scan is still running; run the task again later": [
    "a szkennelt fájl szövegfelismerése (OCR) még fut; futtasd újra a feladatot később",
    "tekstgenkendelsen (OCR) af denne scanning kører stadig; kør opgaven igen senere",
    "die Texterkennung (OCR) dieses Scans läuft noch; führen Sie die Aufgabe später erneut aus",
  ],
  "scanned PDF without a text layer": [
    "szkennelt PDF szövegréteg nélkül",
    "scannet PDF uden tekstlag",
    "gescanntes PDF ohne Textebene",
  ],
  "image without recognised text": [
    "kép felismert szöveg nélkül",
    "billede uden genkendt tekst",
    "Bild ohne erkannten Text",
  ],
  "Starting the task": ["A feladat indítása", "Opgaven startes", "Aufgabe wird gestartet"],
  "Reading the files": ["A fájlok beolvasása", "Filerne læses", "Dateien werden gelesen"],
  "Reading the figures from the documents": [
    "A számok kiolvasása a dokumentumokból",
    "Tallene læses fra dokumenterne",
    "Zahlen werden aus den Dokumenten gelesen",
  ],
  "Choosing the methods": [
    "A módszerek kiválasztása",
    "Metoderne vælges",
    "Methoden werden gewählt",
  ],
  "Matching a method to the files": [
    "Módszer illesztése a fájlokhoz",
    "En metode matches med filerne",
    "Eine Methode wird den Dateien zugeordnet",
  ],
  "Planning the steps": [
    "A lépések megtervezése",
    "Trinnene planlægges",
    "Schritte werden geplant",
  ],
  "Computing a step": ["Egy lépés kiszámítása", "Et trin beregnes", "Ein Schritt wird berechnet"],
  "Checking the result": [
    "Az eredmény ellenőrzése",
    "Resultatet kontrolleres",
    "Ergebnis wird geprüft",
  ],
  "Correcting a step": ["Egy lépés javítása", "Et trin rettes", "Ein Schritt wird korrigiert"],
  "Writing the report": ["A jelentés megírása", "Rapporten skrives", "Bericht wird geschrieben"],
  "from the request": ["a kérésből", "fra anmodningen", "aus der Anfrage"],
  "from a document": ["egy dokumentumból", "fra et dokument", "aus einem Dokument"],
  "from the method": ["a módszerből", "fra metoden", "aus der Methode"],
  "from your answer": ["az Ön válaszából", "fra dit svar", "aus Ihrer Antwort"],
  "given by you": ["Ön adta meg", "angivet af dig", "von Ihnen angegeben"],
  default: ["alapértelmezett", "standard", "Standardwert"],
  assumed: ["feltételezett", "antaget", "angenommen"],
  "not verified": ["nem ellenőrzött", "ikke verificeret", "nicht überprüft"],
  "the box's date": ["a box dátuma", "boksens dato", "Datum der Box"],
  "Working on the task": ["A feladat fut", "Opgaven er i gang", "Die Aufgabe läuft"],
  "method check": ["módszerkontroll", "metodekontrol", "Methodenprüfung"],
  "task control": ["feladatkontroll", "opgavekontrol", "Aufgabenkontrolle"],
  "{n} checks of the result, all passed.": [
    "Az eredmény {n} ellenőrzése, mind rendben.",
    "{n} kontroller af resultatet, alle bestået.",
    "{n} Prüfungen des Ergebnisses, alle bestanden.",
  ],
  "{n} checks of the result: {passed} passed, {failed} not met, {other} not checked.": [
    "Az eredmény {n} ellenőrzése: {passed} rendben, {failed} eltérést jelzett, {other} nem ellenőrzött.",
    "{n} kontroller af resultatet: {passed} bestået, {failed} ikke opfyldt, {other} ikke kontrolleret.",
    "{n} Prüfungen des Ergebnisses: {passed} bestanden, {failed} nicht erfüllt, {other} nicht geprüft.",
  ],
  "Show the checks": ["Az ellenőrzések részletei", "Vis kontrollerne", "Prüfungen anzeigen"],
  "Choose at least one folder or file for the task.": [
    "Válasszon legalább egy mappát vagy fájlt a feladathoz.",
    "Vælg mindst én mappe eller fil til opgaven.",
    "Wählen Sie mindestens einen Ordner oder eine Datei für die Aufgabe.",
  ],
  "Write what the task should do with the chosen files…": [
    "Írja meg, mit tegyen a feladat a kiválasztott fájlokkal…",
    "Skriv, hvad opgaven skal gøre med de valgte filer…",
    "Schreiben Sie, was die Aufgabe mit den gewählten Dateien tun soll…",
  ],
  Chat: ["Chat", "Chat", "Chat"],
  Task: ["Feladat", "Opgave", "Aufgabe"],
  "Chat: the box answers, and offers to run a request as a task when it looks like one.": [
    "Chat: a doboz válaszol, és ha a kérés feladatnak tűnik, felajánlja, hogy feladatként futtatja.",
    "Chat: boksen svarer og tilbyder at køre en anmodning som en opgave, når den ligner en.",
    "Chat: Die Box antwortet und bietet an, eine Anfrage als Aufgabe auszuführen, wenn sie wie eine aussieht.",
  ],
  "Task: the request runs as a task on whole files. The box proposes the files, or you choose them.":
    [
      "Feladat: a kérés feladatként fut, teljes fájlokon. A fájlokat a doboz javasolja, vagy Ön választja ki.",
      "Opgave: anmodningen køres som en opgave på hele filer. Boksen foreslår filerne, eller du vælger dem.",
      "Aufgabe: Die Anfrage läuft als Aufgabe über ganze Dateien. Die Box schlägt die Dateien vor, oder Sie wählen sie.",
    ],
  "Describe the task. The box proposes the files, or choose them yourself.": [
    "Írja le a feladatot. A fájlokat a doboz javasolja, vagy válassza ki őket.",
    "Beskriv opgaven. Boksen foreslår filerne, eller vælg dem selv.",
    "Beschreiben Sie die Aufgabe. Die Box schlägt die Dateien vor, oder wählen Sie sie selbst.",
  ],
  "Show the files": ["Fájlok megtekintése", "Vis filerne", "Dateien anzeigen"],
  "{n} files": ["{n} fájl", "{n} filer", "{n} Dateien"],
  "ViVeSecBox File Explorer": [
    "ViVeSecBox fájlkezelő",
    "ViVeSecBox filstifinder",
    "ViVeSecBox Datei-Explorer",
  ],
  "Air-gapped": ["Hálózattól elzárt", "Isoleret fra nettet", "Vom Netz getrennt"],
  "Select all": ["Összes kijelölése", "Markér alle", "Alle auswählen"],
  "Used in the permission rules as group:<name>.": [
    "A jogosultsági szabályokban group:<név> formában használható.",
    "Bruges i rettighedsreglerne som group:<navn>.",
    "In den Berechtigungsregeln als group:<Name> verwendet.",
  ],
  "Clear selection": ["Kijelölés törlése", "Ryd markering", "Auswahl aufheben"],
  View: ["Nézet", "Visning", "Ansicht"],
  "Details pane": ["Részletek panel", "Detaljepanel", "Detailbereich"],
  Type: ["Típus", "Type", "Typ"],
  Location: ["Hely", "Placering", "Ort"],
  Modified: ["Módosítva", "Ændret", "Geändert"],
  "Select a file to view its details.": [
    "Jelöljön ki egy fájlt a részletekhez.",
    "Vælg en fil for at se detaljerne.",
    "Wählen Sie eine Datei, um ihre Details zu sehen.",
  ],
  Compact: ["Kompakt", "Kompakt", "Kompakt"],
  Grid: ["Rács", "Gitter", "Raster"],
  Locations: ["Helyek", "Placeringer", "Orte"],
  "items selected": ["elem kijelölve", "elementer markeret", "Elemente ausgewählt"],
  folders: ["mappa", "mapper", "Ordner"],
  "Close explorer": ["Fájlkezelő bezárása", "Luk filstifinder", "Explorer schließen"],
  "Toggle navigation pane": [
    "Navigációs panel ki- és bekapcsolása",
    "Skift navigationsrude",
    "Navigationsbereich umschalten",
  ],
  "Up one level": ["Egy szinttel feljebb", "Et niveau op", "Eine Ebene nach oben"],
  Forward: ["Előre", "Frem", "Vorwärts"],
  "Clear search": ["Keresés törlése", "Ryd søgning", "Suche löschen"],
  "Search this drive": [
    "Keresés ezen a meghajtón",
    "Søg på dette drev",
    "Dieses Laufwerk durchsuchen",
  ],
  "Searched locally on ViVeSecBox": [
    "Helyben keresve a ViVeSecBoxon",
    "Søgt lokalt på ViVeSecBox",
    "Lokal auf der ViVeSecBox gesucht",
  ],
  // E32 S8a: the template library on the administration page.
  "Template library": ["Sablontár", "Skabelonbibliotek", "Vorlagenbibliothek"],
  "Upload a template": ["Sablon feltöltése", "Upload en skabelon", "Vorlage hochladen"],
  "Word, Excel and PowerPoint templates (.docx, .dotx, .xlsx, .xltx, .pptx, .potx) that tasks fill and that give PowerPoint files their look. Every file is scanned and checked: files with macros, embedded objects or external links are refused.":
    [
      "Word-, Excel- és PowerPoint-sablonok (.docx, .dotx, .xlsx, .xltx, .pptx, .potx), amelyeket a feladatok kitöltenek, és amelyek a PowerPoint-fájlok megjelenését adják. Minden fájlt a rendszer átvizsgál és ellenőriz: a makrós, beágyazott objektumot vagy külső hivatkozást tartalmazó fájlokat elutasítja.",
      "Word-, Excel- og PowerPoint-skabeloner (.docx, .dotx, .xlsx, .xltx, .pptx, .potx), som opgaverne udfylder, og som giver PowerPoint-filer deres udseende. Hver fil scannes og kontrolleres: filer med makroer, indlejrede objekter eller eksterne links afvises.",
      "Word-, Excel- und PowerPoint-Vorlagen (.docx, .dotx, .xlsx, .xltx, .pptx, .potx), die Aufgaben ausfüllen und die PowerPoint-Dateien ihr Aussehen geben. Jede Datei wird geprüft und gescannt: Dateien mit Makros, eingebetteten Objekten oder externen Verknüpfungen werden abgelehnt.",
    ],
  "A new template is not visible in any room until you assign it to all rooms or to chosen rooms.":
    [
      "Az új sablon addig egyetlen szobában sem látszik, amíg hozzá nem rendeli az összes szobához vagy a kijelölt szobákhoz.",
      "En ny skabelon er ikke synlig i noget rum, før du tildeler den til alle rum eller til udvalgte rum.",
      "Eine neue Vorlage ist in keinem Raum sichtbar, bis Sie sie allen Räumen oder ausgewählten Räumen zuweisen.",
    ],
  "Every template is available to every signed-in user of this AI Box.": [
    "Minden sablon elérhető az AI Box minden bejelentkezett felhasználójának.",
    "Alle skabeloner er tilgængelige for alle loggede brugere af denne AI Box.",
    "Jede Vorlage steht jedem angemeldeten Benutzer dieser AI Box zur Verfügung.",
  ],
  "Uploaded. It is not visible in any room until you assign it.": [
    "Feltöltve. Addig egyetlen szobában sem látszik, amíg hozzá nem rendeli.",
    "Uploadet. Den er ikke synlig i noget rum, før du tildeler den.",
    "Hochgeladen. Sie ist in keinem Raum sichtbar, bis Sie sie zuweisen.",
  ],
  "Uploaded. It is available to every user of this AI Box.": [
    "Feltöltve. Az AI Box minden felhasználója eléri.",
    "Uploadet. Den er tilgængelig for alle brugere af denne AI Box.",
    "Hochgeladen. Sie steht allen Benutzern dieser AI Box zur Verfügung.",
  ],
  "The file pointed to an external Word template (a file, network or web address). The AI Box never follows such a link, so the reference was removed from the stored copy.":
    [
      "A fájl külső Word-sablonra mutatott (fájl-, hálózati vagy webcím). Az AI Box az ilyen hivatkozást soha nem követi, ezért a hivatkozást eltávolítottuk a tárolt példányból.",
      "Filen pegede på en ekstern Word-skabelon (en fil-, netværks- eller webadresse). AI Box følger aldrig et sådant link, så henvisningen er fjernet fra den gemte kopi.",
      "Die Datei verwies auf eine externe Word-Vorlage (Datei-, Netzwerk- oder Webadresse). Die AI Box folgt einem solchen Verweis nie, daher wurde er aus der gespeicherten Kopie entfernt.",
    ],
  "The default slide master is the presentation that the Office chat's PowerPoint save and a task's own PowerPoint file use. Without one, the built-in look is used.":
    [
      "Az alapértelmezett dia-mester az a prezentáció, amelyet az Office chat PowerPoint-mentése és a feladat saját PowerPoint-fájlja használ. Nélküle a beépített megjelenés érvényes.",
      "Standarddiasmasteren er den præsentation, som Office-chattens PowerPoint-gemning og en opgaves egen PowerPoint-fil bruger. Uden en bruges det indbyggede udseende.",
      "Der Standard-Folienmaster ist die Präsentation, die das PowerPoint-Speichern des Office-Chats und die eigene PowerPoint-Datei einer Aufgabe verwenden. Ohne ihn gilt das integrierte Aussehen.",
    ],
  "No templates uploaded yet.": [
    "Még nincs feltöltött sablon.",
    "Der er endnu ingen uploadede skabeloner.",
    "Noch keine Vorlagen hochgeladen.",
  ],
  "{n} slide(s)": ["{n} dia", "{n} dias", "{n} Folie(n)"],
  "{n} sheet(s)": ["{n} munkalap", "{n} regneark", "{n} Tabellenblatt/-blätter"],
  "{n} picture(s)": ["{n} kép", "{n} billede(r)", "{n} Bild(er)"],
  "Passed the safety check (no macros, embedded objects or external links).": [
    "Átment a biztonsági ellenőrzésen (nincs makró, beágyazott objektum vagy külső hivatkozás).",
    "Bestod sikkerhedskontrollen (ingen makroer, indlejrede objekter eller eksterne links).",
    "Sicherheitsprüfung bestanden (keine Makros, eingebetteten Objekte oder externen Verknüpfungen).",
  ],
  "Contains: {details}": ["Tartalma: {details}", "Indeholder: {details}", "Enthält: {details}"],
  "All rooms": ["Minden szoba", "Alle rum", "Alle Räume"],
  "Not assigned": ["Nincs hozzárendelve", "Ikke tildelt", "Nicht zugewiesen"],
  "Default slide master": [
    "Alapértelmezett dia-mester",
    "Standarddiasmaster",
    "Standard-Folienmaster",
  ],
  "Use as default master": [
    "Legyen az alapértelmezett mester",
    "Brug som standardmaster",
    "Als Standardmaster verwenden",
  ],
  "Stop using as default master": [
    "Ne legyen az alapértelmezett mester",
    "Brug ikke længere som standardmaster",
    "Nicht mehr als Standardmaster verwenden",
  ],
  "The built-in slide look is used again.": [
    "Újra a beépített diamegjelenés érvényes.",
    "Det indbyggede diasudseende bruges igen.",
    "Es gilt wieder das integrierte Folienaussehen.",
  ],
  "This presentation is the default slide master now.": [
    "Ez a prezentáció lett az alapértelmezett dia-mester.",
    "Denne præsentation er nu standarddiasmaster.",
    "Diese Präsentation ist jetzt der Standard-Folienmaster.",
  ],
  Assign: ["Hozzárendelés", "Tildel", "Zuweisen"],
  Rename: ["Átnevezés", "Omdøb", "Umbenennen"],
  "Rename the template": ["Sablon átnevezése", "Omdøb skabelonen", "Vorlage umbenennen"],
  "Rooms of {name}": ["{name} szobái", "Rum for {name}", "Räume von {name}"],
  "Users see the template when the files they work with are in one of its rooms. With no room chosen, nobody sees it.":
    [
      "A felhasználók akkor látják a sablont, ha a fájljaik a szobái egyikében vannak. Ha nincs szoba kijelölve, senki sem látja.",
      "Brugerne ser skabelonen, når de filer, de arbejder med, ligger i et af dens rum. Er der ikke valgt noget rum, er den ikke synlig for nogen.",
      "Benutzer sehen die Vorlage, wenn die Dateien, mit denen sie arbeiten, in einem ihrer Räume liegen. Ist kein Raum gewählt, sieht sie niemand.",
    ],
  "Delete the template?": ["Törlöd a sablont?", "Slet skabelonen?", "Vorlage löschen?"],
  "Delete the template “{name}”? Tasks that name it can no longer use it.": [
    "Törlöd a(z) „{name}” sablont? Az azt megnevező feladatok többé nem használhatják.",
    "Slet skabelonen “{name}”? Opgaver, der nævner den, kan ikke længere bruge den.",
    "Die Vorlage „{name}“ löschen? Aufgaben, die sie nennen, können sie nicht mehr verwenden.",
  ],
  // Error codes of the library and the closed file check.
  "The template library is full. Delete a template first.": [
    "A sablontár megtelt. Előbb töröljön egy sablont.",
    "Skabelonbiblioteket er fuldt. Slet først en skabelon.",
    "Die Vorlagenbibliothek ist voll. Löschen Sie zuerst eine Vorlage.",
  ],
  "A template with this name already exists.": [
    "Már van ilyen nevű sablon.",
    "Der findes allerede en skabelon med dette navn.",
    "Eine Vorlage mit diesem Namen existiert bereits.",
  ],
  "This AI Box has no room assignment: every template is available to every user.": [
    "Ezen az AI Boxon nincs szobákhoz rendelés: minden sablon minden felhasználónak elérhető.",
    "Denne AI Box har ingen rumtildeling: alle skabeloner er tilgængelige for alle brugere.",
    "Diese AI Box kennt keine Raumzuweisung: Jede Vorlage steht allen Benutzern zur Verfügung.",
  ],
  "The template library cannot be read.": [
    "A sablontár nem olvasható.",
    "Skabelonbiblioteket kan ikke læses.",
    "Die Vorlagenbibliothek kann nicht gelesen werden.",
  ],
  "The template no longer exists. Refresh the list.": [
    "A sablon már nem létezik. Frissítse a listát.",
    "Skabelonen findes ikke længere. Opdater listen.",
    "Die Vorlage existiert nicht mehr. Aktualisieren Sie die Liste.",
  ],
  "This name is not allowed (empty, too long or with control characters).": [
    "Ez a név nem engedélyezett (üres, túl hosszú vagy vezérlőkaraktert tartalmaz).",
    "Dette navn er ikke tilladt (tomt, for langt eller med kontroltegn).",
    "Dieser Name ist nicht erlaubt (leer, zu lang oder mit Steuerzeichen).",
  ],
  "A room is not valid. Choose the rooms from the list.": [
    "Egy szoba érvénytelen. Válassza ki a szobákat a listából.",
    "Et rum er ugyldigt. Vælg rummene fra listen.",
    "Ein Raum ist ungültig. Wählen Sie die Räume aus der Liste.",
  ],
  "The file is empty or did not arrive correctly.": [
    "A fájl üres, vagy nem érkezett meg rendesen.",
    "Filen er tom eller ankom ikke korrekt.",
    "Die Datei ist leer oder nicht korrekt angekommen.",
  ],
  "The template is not valid. Refresh the list.": [
    "A sablon érvénytelen. Frissítse a listát.",
    "Skabelonen er ugyldig. Opdater listen.",
    "Die Vorlage ist ungültig. Aktualisieren Sie die Liste.",
  ],
  "The request could not be read. Try again.": [
    "A kérés nem olvasható. Próbálja újra.",
    "Anmodningen kunne ikke læses. Prøv igen.",
    "Die Anfrage konnte nicht gelesen werden. Versuchen Sie es erneut.",
  ],
  "Only a presentation (.pptx, .potx) can be the default slide master.": [
    "Csak prezentáció (.pptx, .potx) lehet az alapértelmezett dia-mester.",
    "Kun en præsentation (.pptx, .potx) kan være standarddiasmaster.",
    "Nur eine Präsentation (.pptx, .potx) kann der Standard-Folienmaster sein.",
  ],
  "This is not a PowerPoint presentation or template (.pptx, .potx).": [
    "Ez nem PowerPoint-prezentáció vagy -sablon (.pptx, .potx).",
    "Dette er ikke en PowerPoint-præsentation eller -skabelon (.pptx, .potx).",
    "Dies ist keine PowerPoint-Präsentation oder -Vorlage (.pptx, .potx).",
  ],
  "This is not a Word, Excel or PowerPoint file.": [
    "Ez nem Word-, Excel- vagy PowerPoint-fájl.",
    "Dette er ikke en Word-, Excel- eller PowerPoint-fil.",
    "Dies ist keine Word-, Excel- oder PowerPoint-Datei.",
  ],
  "The file contains an embedded object (an embedded file, a chart with its own workbook). Remove it.":
    [
      "A fájl beágyazott objektumot tartalmaz (beágyazott fájlt, saját munkafüzetes diagramot). Távolítsa el.",
      "Filen indeholder et indlejret objekt (en indlejret fil, et diagram med egen projektmappe). Fjern det.",
      "Die Datei enthält ein eingebettetes Objekt (eine eingebettete Datei, ein Diagramm mit eigener Arbeitsmappe). Entfernen Sie es.",
    ],
  "The file takes data from outside itself (an external workbook, a data connection or a mail merge source). Remove such links.":
    [
      "A fájl magán kívülről vesz át adatot (külső munkafüzet, adatkapcsolat vagy körlevél-forrás). Távolítsa el az ilyen hivatkozásokat.",
      "Filen henter data uden for sig selv (en ekstern projektmappe, en dataforbindelse eller en brevfletningskilde). Fjern sådanne links.",
      "Die Datei bezieht Daten von außerhalb (eine externe Arbeitsmappe, eine Datenverbindung oder eine Serienbriefquelle). Entfernen Sie solche Verknüpfungen.",
    ],
  "A formula can reach outside the file or run code (for example WEBSERVICE or DDE). Remove it.": [
    "Egy képlet kiléphet a fájlból vagy kódot futtathat (például WEBSERVICE vagy DDE). Távolítsa el.",
    "En formel kan nå uden for filen eller køre kode (for eksempel WEBSERVICE eller DDE). Fjern den.",
    "Eine Formel kann auf Inhalte außerhalb der Datei zugreifen oder Code ausführen (zum Beispiel WEBSERVICE oder DDE). Entfernen Sie sie.",
  ],
  "The file contains a pivot table, which is not supported yet.": [
    "A fájl kimutatást (PivotTable) tartalmaz, amit még nem támogatunk.",
    "Filen indeholder en pivottabel, som endnu ikke understøttes.",
    "Die Datei enthält eine PivotTable, die noch nicht unterstützt wird.",
  ],
  "The file has tracked changes. Accept or reject them and save it again.": [
    "A fájlban követett módosítások vannak. Fogadja el vagy utasítsa el őket, és mentse újra.",
    "Filen har sporede ændringer. Accepter eller afvis dem, og gem filen igen.",
    "Die Datei enthält nachverfolgte Änderungen. Nehmen Sie sie an oder lehnen Sie sie ab und speichern Sie die Datei erneut.",
  ],
  "The file has comments. Delete them and save it again.": [
    "A fájlban megjegyzések vannak. Törölje őket, és mentse újra.",
    "Filen har kommentarer. Slet dem, og gem filen igen.",
    "Die Datei enthält Kommentare. Löschen Sie sie und speichern Sie die Datei erneut.",
  ],
  "The file contains macros. Save it in a format without macros.": [
    "A fájl makrókat tartalmaz. Mentse makrómentes formátumban.",
    "Filen indeholder makroer. Gem den i et format uden makroer.",
    "Die Datei enthält Makros. Speichern Sie sie in einem Format ohne Makros.",
  ],
  "The file contains something the AI Box does not take over (an unknown part or a DTD).": [
    "A fájl olyat tartalmaz, amit az AI Box nem vesz át (ismeretlen rész vagy DTD).",
    "Filen indeholder noget, som AI Box ikke overtager (en ukendt del eller en DTD).",
    "Die Datei enthält etwas, das die AI Box nicht übernimmt (ein unbekannter Teil oder eine DTD).",
  ],
  "A Word field can fetch content or run something (for example INCLUDETEXT or DDE). Only simple fields such as page numbers and dates are allowed.":
    [
      "Egy Word-mező tartalmat tölthet le vagy futtathat valamit (például INCLUDETEXT vagy DDE). Csak egyszerű mezők (például oldalszám, dátum) engedélyezettek.",
      "Et Word-felt kan hente indhold eller køre noget (for eksempel INCLUDETEXT eller DDE). Kun enkle felter som sidetal og datoer er tilladt.",
      "Ein Word-Feld kann Inhalte abrufen oder etwas ausführen (zum Beispiel INCLUDETEXT oder DDE). Erlaubt sind nur einfache Felder wie Seitenzahlen und Datumsangaben.",
    ],
  // R-M5: the Office chat's full review, file by file.
  "Full review: {done}/{n} files": [
    "Teljes átnézés: {done}/{n} fájl",
    "Fuld gennemgang: {done}/{n} filer",
    "Vollständige Durchsicht: {done}/{n} Dateien",
  ],
  // R-K6: a task control that tested no row of the result, or failed without rows.
  "not checked: its query tested no row of the result": [
    "nem ellenőrzött: a lekérdezése az eredmény egyetlen sorát sem vizsgálta",
    "ikke kontrolleret: forespørgslen testede ingen række i resultatet",
    "nicht geprüft: ihre Abfrage hat keine Zeile des Ergebnisses geprüft",
  ],
  "not met": ["nem teljesült", "ikke opfyldt", "nicht erfüllt"],
  // R-M4 (3rd part), R-A5: plain step names, the Drive Explorer's counters.
  "Step {n}": ["{n}. lépés", "Trin {n}", "Schritt {n}"],
  "{n} folders": ["{n} mappa", "{n} mapper", "{n} Ordner"],
  "{n} selected": ["{n} kijelölve", "{n} valgt", "{n} ausgewählt"],
  // R-A2: the "Search in" choice kept on the box, the company details, the logo.
  "The search choice could not be saved on the box.": [
    "A keresési hatókör választását nem sikerült a boxon menteni.",
    "Valget af søgeområde kunne ikke gemmes på boksen.",
    "Die Auswahl des Suchbereichs konnte auf der Box nicht gespeichert werden.",
  ],
  "Company details": ["Cégadatok", "Virksomhedsoplysninger", "Unternehmensdaten"],
  "What the administrator recorded about your organisation and you may see. The assistant uses it as background, and the files it writes carry the logo.":
    [
      "Amit az adminisztrátor a szervezetről rögzített, és Ön láthat. Az asszisztens háttérként használja, az általa készített fájlokon pedig a logó szerepel.",
      "Det, administratoren har registreret om organisationen, og som du må se. Assistenten bruger det som baggrund, og de filer, den laver, bærer logoet.",
      "Was der Administrator über Ihre Organisation erfasst hat und Sie sehen dürfen. Der Assistent nutzt es als Hintergrund, und die Dateien, die er erstellt, tragen das Logo.",
    ],
  "The company details could not be loaded.": [
    "A cégadatokat nem sikerült betölteni.",
    "Virksomhedsoplysningerne kunne ikke indlæses.",
    "Die Unternehmensdaten konnten nicht geladen werden.",
  ],
  "No company details have been recorded yet.": [
    "Még nincsenek rögzített cégadatok.",
    "Der er endnu ikke registreret virksomhedsoplysninger.",
    "Es sind noch keine Unternehmensdaten erfasst.",
  ],
  "You can change the company details and the logo in the administration, under Company profile.": [
    "A cégadatokat és a logót az adminisztrációban, a Cégprofil fülön módosíthatja.",
    "Du kan ændre virksomhedsoplysningerne og logoet i administrationen under Virksomhedsprofil.",
    "Unternehmensdaten und Logo ändern Sie in der Administration unter Unternehmensprofil.",
  ],
  Logo: ["Logó", "Logo", "Logo"],
  "The logo was saved.": ["A logó elmentve.", "Logoet er gemt.", "Das Logo wurde gespeichert."],
  "The logo was removed.": [
    "A logó eltávolítva.",
    "Logoet er fjernet.",
    "Das Logo wurde entfernt.",
  ],
  "Replace the logo": ["Logó cseréje", "Udskift logoet", "Logo ersetzen"],
  "Upload a logo": ["Logó feltöltése", "Upload et logo", "Logo hochladen"],
  "No logo yet.": ["Még nincs logó.", "Endnu intet logo.", "Noch kein Logo."],
  "The logo appears in the page header of the Word and PDF files and on the slides the AI Box makes in its built-in look. A Word frame or a default slide master set under Templates replaces the built-in look, with its own logo.":
    [
      "A logó az AI Box beépített megjelenésével készített Word- és PDF-fájlok fejlécében és a diákon jelenik meg. A Sablonok fülön beállított Word-keret vagy alapértelmezett diaminta a beépített megjelenés helyébe lép, a saját logójával.",
      "Logoet vises i sidehovedet i Word- og PDF-filer og på dias, som AI Boxen laver i sit indbyggede udseende. En Word-ramme eller en standard-diasmaster, der er sat under Skabeloner, erstatter det indbyggede udseende med sit eget logo.",
      "Das Logo erscheint in der Kopfzeile der Word- und PDF-Dateien und auf den Folien, die die AI Box in ihrem eingebauten Erscheinungsbild erstellt. Ein Word-Rahmen oder ein Standard-Folienmaster unter Vorlagen ersetzt das eingebaute Erscheinungsbild samt eigenem Logo.",
    ],
  "PNG or JPEG, at most {kb} KB and {px} pixels.": [
    "PNG vagy JPEG, legfeljebb {kb} KB és {px} képpont.",
    "PNG eller JPEG, højst {kb} KB og {px} pixel.",
    "PNG oder JPEG, höchstens {kb} KB und {px} Pixel.",
  ],
  "{format}, {w} × {h} pixels, {kb} KB": [
    "{format}, {w} × {h} képpont, {kb} KB",
    "{format}, {w} × {h} pixel, {kb} KB",
    "{format}, {w} × {h} Pixel, {kb} KB",
  ],
  "This is not a PNG or JPEG picture.": [
    "Ez nem PNG- vagy JPEG-kép.",
    "Dette er ikke et PNG- eller JPEG-billede.",
    "Das ist kein PNG- oder JPEG-Bild.",
  ],
  "The picture is too small for a logo.": [
    "A kép túl kicsi a logóhoz.",
    "Billedet er for lille til et logo.",
    "Das Bild ist für ein Logo zu klein.",
  ],
  "The picture has too many pixels. Make it smaller (at most 1000 × 1000).": [
    "A kép túl sok képpontból áll. Kicsinyítse le (legfeljebb 1000 × 1000).",
    "Billedet har for mange pixel. Gør det mindre (højst 1000 × 1000).",
    "Das Bild hat zu viele Pixel. Verkleinern Sie es (höchstens 1000 × 1000).",
  ],
  "This kind of picture is not supported. Save it as an 8-bit PNG (not interlaced) or an RGB JPEG.":
    [
      "Ez a képtípus nem támogatott. Mentse 8 bites (nem váltottsoros) PNG-ként vagy RGB JPEG-ként.",
      "Denne billedtype understøttes ikke. Gem det som 8-bit PNG (ikke interlaced) eller RGB-JPEG.",
      "Diese Bildart wird nicht unterstützt. Speichern Sie es als 8-Bit-PNG (ohne Interlacing) oder als RGB-JPEG.",
    ],
  // E33: the domain profile editor (ProfileEditor.tsx, profile-editor-model.ts).
  "Industry template": ["Iparági sablon", "Branche-skabelon", "Branchenvorlage"],
  "A template replaces the whole profile with the kinds, relations and questions of an industry. Switching makes every document be read again.":
    [
      "A sablon a teljes profilt lecseréli egy iparág entitásfajtáira, kapcsolataira és kérdéseire. Váltás után minden dokumentumot újra kell olvasni.",
      "En skabelon erstatter hele profilen med en branches typer, relationer og spørgsmål. Et skift betyder, at alle dokumenter skal læses igen.",
      "Eine Vorlage ersetzt das ganze Profil durch die Arten, Beziehungen und Fragen einer Branche. Nach einem Wechsel müssen alle Dokumente neu gelesen werden.",
    ],
  "{name} (current)": ["{name} (jelenlegi)", "{name} (nuværende)", "{name} (aktuell)"],
  "Start again from the template": [
    "Újrakezdés a sablonból",
    "Start forfra fra skabelonen",
    "Neu von der Vorlage beginnen",
  ],
  "Switch to this template": [
    "Váltás erre a sablonra",
    "Skift til denne skabelon",
    "Zu dieser Vorlage wechseln",
  ],
  "Basic data": ["Alapadatok", "Grunddata", "Grunddaten"],
  Description: ["Leírás", "Beskrivelse", "Beschreibung"],
  "Next version: {v}": ["Következő verzió: {v}", "Næste version: {v}", "Nächste Version: {v}"],
  "(no name yet)": ["(még nincs neve)", "(intet navn endnu)", "(noch kein Name)"],
  "Still used by: {ids}": [
    "Még használja: {ids}",
    "Bruges stadig af: {ids}",
    "Noch verwendet von: {ids}",
  ],
  "Base type": ["Alaptípus", "Grundtype", "Grundtyp"],
  "Only inside (optional): known only within one of these": [
    "Csak ezen belül (nem kötelező): csak ezek valamelyikén belül azonosítható",
    "Kun inden i (valgfrit): kendes kun inden for en af disse",
    "Nur innerhalb (optional): nur innerhalb einer dieser Arten bekannt",
  ],
  "Only structured imports produce it; kept as it is.": [
    "Csak strukturált importból keletkezik; változatlanul marad.",
    "Kun strukturerede importer danner den; den bevares uændret.",
    "Nur strukturierte Importe erzeugen sie; sie bleibt unverändert.",
  ],
  "Add an entity kind": [
    "Entitásfajta hozzáadása",
    "Tilføj en enhedstype",
    "Entitätsart hinzufügen",
  ],
  "Holding (who has what)": [
    "Birtoklás (kinél mi van)",
    "Besiddelse (hvem har hvad)",
    "Besitz (wer hat was)",
  ],
  Protected: ["Védett", "Beskyttet", "Geschützt"],
  "Structured imports only": [
    "Csak strukturált importból",
    "Kun strukturerede importer",
    "Nur strukturierte Importe",
  ],
  "Kinds at each end": ["Fajták a két végén", "Typer i hver ende", "Arten an beiden Enden"],
  "Words the documents use for it (Enter adds one)": [
    "A dokumentumokban használt szavak (Enter: új szó)",
    "Ord, dokumenterne bruger om den (Enter tilføjer et)",
    "Wörter, die die Dokumente dafür verwenden (Enter fügt eines hinzu)",
  ],
  "e.g. visited, supplies": [
    "pl. meglátogatta, szállítja",
    "f.eks. besøgte, leverer",
    "z. B. besuchte, liefert",
  ],
  "Both ways (A–B is the same as B–A)": [
    "Kölcsönös (A–B ugyanaz, mint B–A)",
    "Begge veje (A–B er det samme som B–A)",
    "Beidseitig (A–B ist dasselbe wie B–A)",
  ],
  "Being somewhere for a time (from–to dates)": [
    "Valahol tartózkodás egy ideig (-tól–-ig dátumok)",
    "Ophold et sted i en periode (fra–til-datoer)",
    "Aufenthalt für eine Zeit (Von–bis-Daten)",
  ],
  "Kept as it is (Advanced): {settings}": [
    "Változatlanul marad (Haladó): {settings}",
    "Bevares uændret (Avanceret): {settings}",
    "Bleibt unverändert (Erweitert): {settings}",
  ],
  "Add a relation type": [
    "Kapcsolattípus hozzáadása",
    "Tilføj en relationstype",
    "Beziehungstyp hinzufügen",
  ],
  "Identifier patterns": ["Azonosító-minták", "Identifikatormønstre", "Kennungsmuster"],
  "Add an entity kind with the base type Identifier first.": [
    "Előbb vegyél fel egy Azonosító alaptípusú entitásfajtát.",
    "Tilføj først en enhedstype med grundtypen Identifikator.",
    "Fügen Sie zuerst eine Entitätsart mit dem Grundtyp Kennung hinzu.",
  ],
  "Add a pattern": ["Minta hozzáadása", "Tilføj et mønster", "Muster hinzufügen"],
  "Written form stored": ["Tárolt írásmód", "Gemt skrivemåde", "Gespeicherte Schreibweise"],
  "As written": ["Ahogy le van írva", "Som skrevet", "Wie geschrieben"],
  "Digits only": ["Csak számjegyek", "Kun cifre", "Nur Ziffern"],
  "Capital letters": ["Nagybetűk", "Store bogstaver", "Großbuchstaben"],
  "Small letters": ["Kisbetűk", "Små bogstaver", "Kleinbuchstaben"],
  "Capitals without spaces": [
    "Nagybetűk szóközök nélkül",
    "Store bogstaver uden mellemrum",
    "Großbuchstaben ohne Leerzeichen",
  ],
  "Hungarian phone number (+36…)": [
    "Magyar telefonszám (+36…)",
    "Ungarsk telefonnummer (+36…)",
    "Ungarische Telefonnummer (+36…)",
  ],
  "Hungarian bank account (domestic or HU IBAN)": [
    "Magyar bankszámlaszám (belföldi vagy HU IBAN)",
    "Ungarsk bankkonto (indenlandsk eller HU-IBAN)",
    "Ungarisches Bankkonto (inländisch oder HU-IBAN)",
  ],
  "Try it: type an example text": [
    "Próba: írj be egy példaszöveget",
    "Prøv: skriv en eksempeltekst",
    "Ausprobieren: Beispieltext eingeben",
  ],
  "e.g. a sentence from a document": [
    "pl. egy mondat egy dokumentumból",
    "f.eks. en sætning fra et dokument",
    "z. B. ein Satz aus einem Dokument",
  ],
  "The browser cannot read this pattern; the box checks it when you save.": [
    "A böngésző nem tudja értelmezni ezt a mintát; a doboz mentéskor ellenőrzi.",
    "Browseren kan ikke læse dette mønster; boksen kontrollerer det, når du gemmer.",
    "Der Browser kann dieses Muster nicht lesen; die Box prüft es beim Speichern.",
  ],
  "No match in the example.": [
    "A példában nincs találat.",
    "Intet match i eksemplet.",
    "Kein Treffer im Beispiel.",
  ],
  "Interface and questions": [
    "Felület és kérdések",
    "Brugerflade og spørgsmål",
    "Oberfläche und Fragen",
  ],
  "Name of the relationship view (empty: Connections)": [
    "Az összefüggés-nézet neve (üresen: Összefüggések)",
    "Navnet på relationsvisningen (tomt: Sammenhænge)",
    "Name der Beziehungsansicht (leer: Zusammenhänge)",
  ],
  "Typical questions of a fresh chat": [
    "Egy új beszélgetés tipikus kérdései",
    "Typiske spørgsmål i en ny chat",
    "Typische Fragen eines neuen Chats",
  ],
  "A question is offered only where every relation type it needs has data the user may see. Its text goes into the input box; the user adds the name.":
    [
      "Egy kérdés csak ott jelenik meg, ahol minden szükséges kapcsolattípushoz van a felhasználó által látható adat. A szövege a beviteli mezőbe kerül, a nevet a felhasználó írja hozzá.",
      "Et spørgsmål vises kun, hvor hver relationstype, det kræver, har data, brugeren må se. Teksten sættes i indtastningsfeltet; brugeren tilføjer navnet.",
      "Eine Frage wird nur angeboten, wo jeder benötigte Beziehungstyp Daten hat, die der Benutzer sehen darf. Ihr Text kommt ins Eingabefeld; der Benutzer ergänzt den Namen.",
    ],
  "Move up": ["Feljebb", "Flyt op", "Nach oben"],
  "Move down": ["Lejjebb", "Flyt ned", "Nach unten"],
  "Button text": ["Gomb szövege", "Knaptekst", "Schaltflächentext"],
  "Question put into the input box": [
    "A beviteli mezőbe kerülő kérdés",
    "Spørgsmål, der sættes i indtastningsfeltet",
    "Frage, die ins Eingabefeld kommt",
  ],
  "Needs data of these relation types": [
    "Ezekhez a kapcsolattípusokhoz kell adat",
    "Kræver data for disse relationstyper",
    "Braucht Daten dieser Beziehungstypen",
  ],
  "Add a question": ["Kérdés hozzáadása", "Tilføj et spørgsmål", "Frage hinzufügen"],
  "Example of a shared place in suggestions (e.g. cell)": [
    "Példa közös helyre a javaslatokban (pl. zárkában)",
    "Eksempel på et fælles sted i forslag (f.eks. celle)",
    "Beispiel für einen gemeinsamen Ort in Vorschlägen (z. B. Haftraum)",
  ],
  "Kind of protected data in notes (e.g. informant)": [
    "A védett adat fajtája a megjegyzésekben (pl. informátori)",
    "Typen af beskyttede data i noter (f.eks. informant)",
    "Art der geschützten Daten in Hinweisen (z. B. Informanten-)",
  ],
  Advanced: ["Haladó", "Avanceret", "Erweitert"],
  "Mentioned together": ["Együtt említve", "Nævnt sammen", "Gemeinsam erwähnt"],
  "Entities named close to each other get a weak link; very crowded passages (lists) are skipped.":
    [
      "Az egymáshoz közel említett entitások gyenge kapcsolatot kapnak; a nagyon zsúfolt részek (listák) kimaradnak.",
      "Entiteter, der nævnes tæt på hinanden, får en svag forbindelse; meget tætte passager (lister) springes over.",
      "Nah beieinander genannte Entitäten erhalten eine schwache Verbindung; sehr volle Passagen (Listen) werden übersprungen.",
    ],
  "How close": ["Milyen közel", "Hvor tæt", "Wie nah"],
  "Same sentence": ["Ugyanabban a mondatban", "Samme sætning", "Gleicher Satz"],
  "Same paragraph": ["Ugyanabban a bekezdésben", "Samme afsnit", "Gleicher Absatz"],
  "Same document": ["Ugyanabban a dokumentumban", "Samme dokument", "Gleiches Dokument"],
  "At most this many entities in one passage": [
    "Legfeljebb ennyi entitás egy szövegrészben",
    "Højst så mange entiteter i én passage",
    "Höchstens so viele Entitäten in einer Passage",
  ],
  "Rules for merging the same entity": [
    "Azonos entitások összevonásának szabályai",
    "Regler for sammenlægning af samme entitet",
    "Regeln zum Zusammenführen derselben Entität",
  ],
  "Structured sources": ["Strukturált források", "Strukturerede kilder", "Strukturierte Quellen"],
  "Learning a new source from a sample file is on the Processing tab.": [
    "Új forrás betanítása mintafájlból a Feldolgozás fülön érhető el.",
    "En ny kilde læres fra en eksempelfil på fanen Behandling.",
    "Eine neue Quelle aus einer Beispieldatei lernen Sie auf dem Tab Verarbeitung.",
  ],
  "The whole profile (JSON)": [
    "A teljes profil (JSON)",
    "Hele profilen (JSON)",
    "Das ganze Profil (JSON)",
  ],
  "Edit as JSON": ["Szerkesztés JSON-ként", "Rediger som JSON", "Als JSON bearbeiten"],
  "Use this": ["Ezt használd", "Brug dette", "Dies verwenden"],
  "Review and save…": ["Áttekintés és mentés…", "Gennemse og gem…", "Prüfen und speichern…"],
  "Discard changes": ["Változások elvetése", "Kassér ændringer", "Änderungen verwerfen"],
  "Unsaved changes": [
    "Nem mentett változások",
    "Ikke-gemte ændringer",
    "Ungespeicherte Änderungen",
  ],
  "No changes": ["Nincs változás", "Ingen ændringer", "Keine Änderungen"],
  "Save as a new version?": [
    "Mentés új verzióként?",
    "Gem som en ny version?",
    "Als neue Version speichern?",
  ],
  "Nothing changed.": ["Semmi sem változott.", "Intet er ændret.", "Nichts hat sich geändert."],
  "The extraction rules change: the documents must be read again (Processing tab). Until then the graph shows what the old rules found.":
    [
      "A kinyerési szabályok változnak: a dokumentumokat újra kell olvasni (Feldolgozás fül). Addig a gráf a régi szabályok szerinti eredményt mutatja.",
      "Udtrækningsreglerne ændres: dokumenterne skal læses igen (fanen Behandling). Indtil da viser grafen, hvad de gamle regler fandt.",
      "Die Extraktionsregeln ändern sich: Die Dokumente müssen neu gelesen werden (Tab Verarbeitung). Bis dahin zeigt der Graph, was die alten Regeln fanden.",
    ],
  "The extraction rules stay the same: no document has to be read again.": [
    "A kinyerési szabályok nem változnak: egyetlen dokumentumot sem kell újra olvasni.",
    "Udtrækningsreglerne forbliver de samme: intet dokument skal læses igen.",
    "Die Extraktionsregeln bleiben gleich: kein Dokument muss neu gelesen werden.",
  ],
  "Save as version {v}": [
    "Mentés {v}. verzióként",
    "Gem som version {v}",
    "Als Version {v} speichern",
  ],
  "Saved as version {v}. The documents must be read again with it.": [
    "Mentve {v}. verzióként. A dokumentumokat újra kell olvasni vele.",
    "Gemt som version {v}. Dokumenterne skal læses igen med den.",
    "Als Version {v} gespeichert. Die Dokumente müssen damit neu gelesen werden.",
  ],
  "Saved as version {v}. No reprocessing is needed.": [
    "Mentve {v}. verzióként. Újrafeldolgozásra nincs szükség.",
    "Gemt som version {v}. Ingen genbehandling er nødvendig.",
    "Als Version {v} gespeichert. Keine Neuverarbeitung nötig.",
  ],
  "Open the Processing tab": [
    "A Feldolgozás fül megnyitása",
    "Åbn fanen Behandling",
    "Tab Verarbeitung öffnen",
  ],
  "Switch to the template “{name}”?": [
    "Váltás a(z) „{name}” sablonra?",
    "Skift til skabelonen “{name}”?",
    "Zur Vorlage „{name}“ wechseln?",
  ],
  "The whole profile is replaced by the template. Nothing is saved yet: you can still change it and then save it as a new version.":
    [
      "A teljes profilt a sablon váltja fel. Még semmi sincs mentve: módosíthatod, majd új verzióként mentheted.",
      "Hele profilen erstattes af skabelonen. Intet er gemt endnu: du kan stadig ændre den og derefter gemme den som en ny version.",
      "Das ganze Profil wird durch die Vorlage ersetzt. Noch ist nichts gespeichert: Sie können es noch ändern und dann als neue Version speichern.",
    ],
  "Entity kinds that disappear": [
    "Megszűnő entitásfajták",
    "Enhedstyper, der forsvinder",
    "Entitätsarten, die wegfallen",
  ],
  "Relation types that disappear": [
    "Megszűnő kapcsolattípusok",
    "Relationstyper, der forsvinder",
    "Beziehungstypen, die wegfallen",
  ],
  "Structured sources that disappear": [
    "Megszűnő strukturált források",
    "Strukturerede kilder, der forsvinder",
    "Strukturierte Quellen, die wegfallen",
  ],
  "After saving, every document must be read again with the new profile (Processing tab). Until then the graph shows what the old profile found.":
    [
      "Mentés után minden dokumentumot újra kell olvasni az új profillal (Feldolgozás fül). Addig a gráf a régi profil szerinti eredményt mutatja.",
      "Efter at have gemt skal alle dokumenter læses igen med den nye profil (fanen Behandling). Indtil da viser grafen, hvad den gamle profil fandt.",
      "Nach dem Speichern müssen alle Dokumente mit dem neuen Profil neu gelesen werden (Tab Verarbeitung). Bis dahin zeigt der Graph, was das alte Profil fand.",
    ],
  "Use the template": ["A sablon használata", "Brug skabelonen", "Vorlage verwenden"],
  Refused: ["Elutasítva", "Afvist", "Abgelehnt"],
  "Missing translation: {langs}": [
    "Hiányzó fordítás: {langs}",
    "Manglende oversættelse: {langs}",
    "Fehlende Übersetzung: {langs}",
  ],
  "English is required.": [
    "Az angol szöveg kötelező.",
    "Engelsk er påkrævet.",
    "Englisch ist erforderlich.",
  ],
  "A saved id is kept: the graph data refers to it.": [
    "A mentett azonosító nem változik: a gráf adatai hivatkoznak rá.",
    "Et gemt id bevares: grafens data henviser til det.",
    "Eine gespeicherte ID bleibt: die Graphdaten verweisen darauf.",
  ],
  "This id is already taken.": [
    "Ez az azonosító már foglalt.",
    "Dette id er allerede i brug.",
    "Diese ID ist bereits vergeben.",
  ],
  "Capital letters, digits and _ only, starting with a letter.": [
    "Csak nagybetű, számjegy és _, betűvel kezdve.",
    "Kun store bogstaver, cifre og _, begyndende med et bogstav.",
    "Nur Großbuchstaben, Ziffern und _, beginnend mit einem Buchstaben.",
  ],
  "Small letters, digits and _ only, starting with a letter.": [
    "Csak kisbetű, számjegy és _, betűvel kezdve.",
    "Kun små bogstaver, cifre og _, begyndende med et bogstav.",
    "Nur Kleinbuchstaben, Ziffern und _, beginnend mit einem Buchstaben.",
  ],
  "Nothing to choose from.": [
    "Nincs miből választani.",
    "Intet at vælge imellem.",
    "Keine Auswahl vorhanden.",
  ],
  "The box did not accept the profile. The field at fault is marked below.": [
    "A doboz nem fogadta el a profilt. A hibás mezőt lent jelöltük.",
    "Boksen accepterede ikke profilen. Det fejlbehæftede felt er markeret nedenfor.",
    "Die Box hat das Profil nicht angenommen. Das fehlerhafte Feld ist unten markiert.",
  ],
  // What the box refused, by the kind of field (profile-editor-model fieldMessage).
  "Someone saved the profile meanwhile. Reload it and make your changes again.": [
    "Közben valaki mentette a profilt. Töltsd be újra, és végezd el ismét a módosításokat.",
    "Nogen har gemt profilen imens. Genindlæs den, og foretag dine ændringer igen.",
    "Inzwischen hat jemand das Profil gespeichert. Laden Sie es neu und nehmen Sie Ihre Änderungen erneut vor.",
  ],
  "An English text is required (at most 300 characters in the questions).": [
    "Angol szöveg kötelező (a kérdéseknél legfeljebb 300 karakter).",
    "En engelsk tekst er påkrævet (højst 300 tegn i spørgsmålene).",
    "Ein englischer Text ist erforderlich (höchstens 300 Zeichen in den Fragen).",
  ],
  "The id must be unique: small letters, digits and _ only.": [
    "Az azonosítónak egyedinek kell lennie: csak kisbetű, számjegy és _.",
    "Id'et skal være entydigt: kun små bogstaver, cifre og _.",
    "Die ID muss eindeutig sein: nur Kleinbuchstaben, Ziffern und _.",
  ],
  "Choose at least one kind.": [
    "Válassz legalább egy fajtát.",
    "Vælg mindst én type.",
    "Wählen Sie mindestens eine Art.",
  ],
  "Only relation types of this profile (at most 5).": [
    "Csak ennek a profilnak a kapcsolattípusai (legfeljebb 5).",
    "Kun relationstyper fra denne profil (højst 5).",
    "Nur Beziehungstypen dieses Profils (höchstens 5).",
  ],
  "The pattern is not a valid regular expression.": [
    "A minta nem érvényes reguláris kifejezés.",
    "Mønstret er ikke et gyldigt regulært udtryk.",
    "Das Muster ist kein gültiger regulärer Ausdruck.",
  ],
  "Choose an identifier kind of this profile.": [
    "Válassz ennek a profilnak egy azonosítófajtáját.",
    "Vælg en identifikatortype fra denne profil.",
    "Wählen Sie eine Kennungsart dieses Profils.",
  ],
  "Only other place or organisation kinds.": [
    "Csak más hely- vagy szervezetfajták.",
    "Kun andre steds- eller organisationstyper.",
    "Nur andere Orts- oder Organisationsarten.",
  ],
  "Choose a base type.": [
    "Válassz alaptípust.",
    "Vælg en grundtype.",
    "Wählen Sie einen Grundtyp.",
  ],
  "A kind this relation names is missing from the profile.": [
    "A kapcsolat által megnevezett egyik fajta hiányzik a profilból.",
    "En type, som relationen nævner, mangler i profilen.",
    "Eine Art, die diese Beziehung nennt, fehlt im Profil.",
  ],
  "The box did not accept this value.": [
    "A doboz nem fogadta el ezt az értéket.",
    "Boksen accepterede ikke denne værdi.",
    "Die Box hat diesen Wert nicht angenommen.",
  ],
  // The summary before saving (profile-editor-model changes).
  "Industry template: {from} → {to}": [
    "Iparági sablon: {from} → {to}",
    "Branche-skabelon: {from} → {to}",
    "Branchenvorlage: {from} → {to}",
  ],
  "Name of the profile": ["A profil neve", "Profilens navn", "Name des Profils"],
  "Description of the profile": [
    "A profil leírása",
    "Profilens beskrivelse",
    "Beschreibung des Profils",
  ],
  "New entity kind: {name}": [
    "Új entitásfajta: {name}",
    "Ny enhedstype: {name}",
    "Neue Entitätsart: {name}",
  ],
  "Entity kind removed: {name}": [
    "Törölt entitásfajta: {name}",
    "Enhedstype fjernet: {name}",
    "Entitätsart entfernt: {name}",
  ],
  "Entity kind changed: {name}": [
    "Módosított entitásfajta: {name}",
    "Enhedstype ændret: {name}",
    "Entitätsart geändert: {name}",
  ],
  "New relation type: {name}": [
    "Új kapcsolattípus: {name}",
    "Ny relationstype: {name}",
    "Neuer Beziehungstyp: {name}",
  ],
  "Relation type removed: {name}": [
    "Törölt kapcsolattípus: {name}",
    "Relationstype fjernet: {name}",
    "Beziehungstyp entfernt: {name}",
  ],
  "Relation type changed: {name}": [
    "Módosított kapcsolattípus: {name}",
    "Relationstype ændret: {name}",
    "Beziehungstyp geändert: {name}",
  ],
  "New identifier pattern: {name}": [
    "Új azonosító-minta: {name}",
    "Nyt identifikatormønster: {name}",
    "Neues Kennungsmuster: {name}",
  ],
  "Identifier pattern removed: {name}": [
    "Törölt azonosító-minta: {name}",
    "Identifikatormønster fjernet: {name}",
    "Kennungsmuster entfernt: {name}",
  ],
  "Identifier pattern changed: {name}": [
    "Módosított azonosító-minta: {name}",
    "Identifikatormønster ændret: {name}",
    "Kennungsmuster geändert: {name}",
  ],
  "Name of the relationship view": [
    "Az összefüggés-nézet neve",
    "Navnet på relationsvisningen",
    "Name der Beziehungsansicht",
  ],
  "New typical question: {name}": [
    "Új tipikus kérdés: {name}",
    "Nyt typisk spørgsmål: {name}",
    "Neue typische Frage: {name}",
  ],
  "Typical question removed: {name}": [
    "Törölt tipikus kérdés: {name}",
    "Typisk spørgsmål fjernet: {name}",
    "Typische Frage entfernt: {name}",
  ],
  "Typical question changed: {name}": [
    "Módosított tipikus kérdés: {name}",
    "Typisk spørgsmål ændret: {name}",
    "Typische Frage geändert: {name}",
  ],
  "Order of the typical questions": [
    "A tipikus kérdések sorrendje",
    "Rækkefølgen af de typiske spørgsmål",
    "Reihenfolge der typischen Fragen",
  ],
  "Hints of the suggested questions": [
    "A javasolt kérdések kiegészítései",
    "Tilføjelser i de foreslåede spørgsmål",
    "Hinweise in den vorgeschlagenen Fragen",
  ],
  "Mentioned together: window and limit": [
    "Együttes említés: távolság és korlát",
    "Nævnt sammen: afstand og grænse",
    "Gemeinsam erwähnt: Abstand und Grenze",
  ],
  "Table layouts": ["Táblázat-elrendezések", "Tabellayouts", "Tabellenlayouts"],
  "Who sees protected data": [
    "Ki látja a védett adatokat",
    "Hvem ser beskyttede data",
    "Wer geschützte Daten sieht",
  ],
  // E34 F3a: ranked typical questions and their starting entity
  "Typical questions ordered by the data behind them": [
    "A tipikus kérdések sorrendje a mögöttük lévő adatok szerint",
    "Typiske spørgsmål ordnet efter dataene bag dem",
    "Typische Fragen nach den Daten dahinter geordnet",
  ],
  "Suggest a starting entity of this kind": [
    "Kiinduló szereplő javaslata ebből a fajtából",
    "Foreslå en udgangsentitet af denne art",
    "Eine Ausgangsentität dieser Art vorschlagen",
  ],
  None: ["Nincs", "Ingen", "Keine"],
  "Order the questions by the data behind them in the user's scope (otherwise in this order)": [
    "A kérdések sorrendje a felhasználó hatókörében mögöttük lévő adatok szerint (különben ebben a sorrendben)",
    "Ordn spørgsmålene efter dataene bag dem i brugerens omfang (ellers i denne rækkefølge)",
    "Fragen nach den Daten dahinter im Bereich des Benutzers ordnen (sonst in dieser Reihenfolge)",
  ],
  "e.g. {name}": ["pl. {name}", "f.eks. {name}", "z. B. {name}"],
  // E34 F3b: questions generated from the documents
  "Based on your documents": [
    "A dokumentumaid alapján",
    "Ud fra dine dokumenter",
    "Auf Grundlage Ihrer Dokumente",
  ],
  "Generated by the AI from the documents of this room": [
    "Az MI készítette a szoba dokumentumai alapján",
    "Genereret af AI ud fra dokumenterne i dette rum",
    "Von der KI aus den Dokumenten dieses Raums erstellt",
  ],
  // E34 F4: the planner's examples and the same-place question from the profile
  "Kinds offered the same-place question": [
    "Fajták, amelyeknél felajánljuk az egy helyen tartózkodás kérdését",
    "Arter, der får spørgsmålet om samme sted",
    "Arten, denen die Frage nach demselben Ort angeboten wird",
  ],
  "Examples of the question planner": [
    "A kérdéstervező példái",
    "Eksempler til spørgsmålsplanlæggeren",
    "Beispiele des Fragenplaners",
  ],
  "Offer “who was in the same place at the same time” for these kinds": [
    "„Ki volt vele egy helyen ugyanabban az időben” kérdés felajánlása ezeknél a fajtáknál",
    "Tilbyd „hvem var samme sted på samme tid” for disse arter",
    "„Wer war zur gleichen Zeit am selben Ort“ für diese Arten anbieten",
  ],
  "English examples the model gets when it plans how to answer a question about the graph, in this industry's words. Empty: a neutral example. A change alters how questions are planned: try the typical questions after saving.":
    [
      "Angol nyelvű példák, amelyeket a modell akkor kap, amikor megtervezi, hogyan válaszoljon egy gráfra vonatkozó kérdésre, az iparág szavaival. Üresen: semleges példa. A módosítás megváltoztatja a kérdések tervezését: mentés után próbáld ki a tipikus kérdéseket.",
      "Engelske eksempler, som modellen får, når den planlægger, hvordan et spørgsmål om grafen besvares, med branchens ord. Tom: et neutralt eksempel. En ændring påvirker, hvordan spørgsmål planlægges: prøv de typiske spørgsmål efter at have gemt.",
      "Englische Beispiele, die das Modell erhält, wenn es plant, wie eine Frage zum Graphen beantwortet wird, in den Worten dieser Branche. Leer: ein neutrales Beispiel. Eine Änderung verändert die Planung der Fragen: Probieren Sie nach dem Speichern die typischen Fragen aus.",
    ],
  "A chain of links": ["Kapcsolatlánc", "En kæde af forbindelser", "Eine Kette von Verbindungen"],
  "A chain through a person's contacts": [
    "Lánc egy személy kapcsolattartóin át",
    "En kæde gennem en persons kontakter",
    "Eine Kette über die Kontakte einer Person",
  ],
  "A ranking of the most linked": [
    "Rangsor a legtöbb kapcsolattal rendelkezőkről",
    "En rangliste over de mest forbundne",
    "Eine Rangliste der am meisten Verbundenen",
  ],
  "What is linked to one entity most often": [
    "Mi kapcsolódik leggyakrabban egy szereplőhöz",
    "Hvad der oftest er knyttet til én entitet",
    "Was am häufigsten mit einer Entität verbunden ist",
  ],
  "A count over time": ["Számlálás időben", "En optælling over tid", "Eine Zählung über die Zeit"],
  "One event after another": [
    "Egyik esemény a másik után",
    "Én hændelse efter en anden",
    "Ein Ereignis nach dem anderen",
  ],
  "Words for kinds of links": [
    "Szavak a kapcsolatfajtákra",
    "Ord for typer af forbindelser",
    "Wörter für Arten von Verbindungen",
  ],
  "A chain that starts from an identifier": [
    "Azonosítóból induló lánc",
    "En kæde, der starter fra en identifikator",
    "Eine Kette, die bei einer Kennung beginnt",
  ],
  "Role or category words (never names)": [
    "Szerep- vagy kategóriaszavak (sosem nevek)",
    "Rolle- eller kategoriord (aldrig navne)",
    "Rollen- oder Kategoriewörter (nie Namen)",
  ],
  "A question whose second part needs the first answer": [
    "Kérdés, amelynek második része az első válaszra épül",
    "Et spørgsmål, hvis anden del kræver det første svar",
    "Eine Frage, deren zweiter Teil die erste Antwort braucht",
  ],
  "The chain an investigation follows": [
    "A vizsgálat által követett lánc",
    "Kæden, som en undersøgelse følger",
    "Die Kette, der eine Untersuchung folgt",
  ],
  "The further people an investigation reaches": [
    "A vizsgálat által elért további személyek",
    "De yderligere personer, en undersøgelse når",
    "Die weiteren Personen, die eine Untersuchung erreicht",
  ],
  "The levels of an investigation": [
    "A vizsgálat szintjei",
    "En undersøgelses niveauer",
    "Die Ebenen einer Untersuchung",
  ],
  "One line of at most 600 characters.": [
    "Egy sor, legfeljebb 600 karakter.",
    "Én linje på højst 600 tegn.",
    "Eine Zeile mit höchstens 600 Zeichen.",
  ],
  "Only entity types or kinds of this profile.": [
    "Csak ennek a profilnak az alaptípusai vagy fajtái.",
    "Kun entitetstyper eller arter fra denne profil.",
    "Nur Entitätstypen oder Arten dieses Profils.",
  ],
  // E34 F5: suggested typical questions, administration of the document questions
  "Typical question for: {relation}": [
    "Tipikus kérdés ehhez: {relation}",
    "Typisk spørgsmål til: {relation}",
    "Typische Frage zu: {relation}",
  ],
  "Relation types with data but no typical question yet get a suggested question, without names or numbers.":
    [
      "Azok a kapcsolattípusok, amelyekhez van adat, de még nincs tipikus kérdés, kérdésjavaslatot kapnak, nevek és számok nélkül.",
      "Relationstyper med data, men endnu uden typisk spørgsmål, får et foreslået spørgsmål uden navne eller tal.",
      "Beziehungstypen mit Daten, aber noch ohne typische Frage, erhalten eine vorgeschlagene Frage, ohne Namen oder Zahlen.",
    ],
  "Questions from the documents": [
    "Kérdések a dokumentumokból",
    "Spørgsmål fra dokumenterne",
    "Fragen aus den Dokumenten",
  ],
  "After documents are added, the AI writes a few typical questions for each room, only from the documents every user of the room may see. Users see them under “Based on your documents”, without approval.":
    [
      "Dokumentumok hozzáadása után az MI szobánként néhány tipikus kérdést ír, kizárólag azokból a dokumentumokból, amelyeket a szoba minden felhasználója láthat. A felhasználók jóváhagyás nélkül, „A dokumentumaid alapján” alatt látják őket.",
      "Når der er tilføjet dokumenter, skriver AI nogle typiske spørgsmål for hvert rum, kun ud fra de dokumenter, som alle rummets brugere må se. Brugerne ser dem under „Ud fra dine dokumenter“ uden godkendelse.",
      "Nach dem Hinzufügen von Dokumenten schreibt die KI für jeden Raum einige typische Fragen, nur aus den Dokumenten, die alle Benutzer des Raums sehen dürfen. Die Benutzer sehen sie ohne Freigabe unter „Auf Grundlage Ihrer Dokumente“.",
    ],
  "Questions from the documents are turned off on this box.": [
    "A dokumentumokból készülő kérdések ezen a dobozon ki vannak kapcsolva.",
    "Spørgsmål fra dokumenterne er slået fra på denne boks.",
    "Fragen aus den Dokumenten sind auf dieser Box ausgeschaltet.",
  ],
  "There are no rooms with documents yet.": [
    "Még nincs dokumentumot tartalmazó szoba.",
    "Der er endnu ingen rum med dokumenter.",
    "Es gibt noch keine Räume mit Dokumenten.",
  ],
  Generated: ["Elkészült", "Genereret", "Erstellt"],
  "No questions": ["Nincs kérdés", "Ingen spørgsmål", "Keine Fragen"],
  "Generation failed": [
    "A készítés nem sikerült",
    "Genereringen mislykkedes",
    "Erstellung fehlgeschlagen",
  ],
  "Not generated yet": ["Még nem készült", "Endnu ikke genereret", "Noch nicht erstellt"],
  "The questions of the room are being made again.": [
    "A szoba kérdései újra elkészülnek.",
    "Rummets spørgsmål laves igen.",
    "Die Fragen des Raums werden neu erstellt.",
  ],
  "Generate again": ["Újrakészítés", "Generér igen", "Neu erstellen"],
  "Drawn from a document you may not see": [
    "Olyan dokumentumból készült, amelyet nem láthatsz",
    "Lavet ud fra et dokument, du ikke må se",
    "Aus einem Dokument erstellt, das Sie nicht sehen dürfen",
  ],
  "{n} documents": ["{n} dokumentum", "{n} dokumenter", "{n} Dokumente"],
  Hidden: ["Elrejtve", "Skjult", "Ausgeblendet"],
  "Show to users": ["Megjelenítés a felhasználóknak", "Vis for brugerne", "Den Benutzern anzeigen"],
  "Hide from users": [
    "Elrejtés a felhasználók elől",
    "Skjul for brugerne",
    "Vor den Benutzern ausblenden",
  ],
  Show: ["Megjelenítés", "Vis", "Anzeigen"],
  Hide: ["Elrejtés", "Skjul", "Ausblenden"],
  "Generated question hidden": [
    "Generált kérdés elrejtve",
    "Genereret spørgsmål skjult",
    "Erstellte Frage ausgeblendet",
  ],
  "Generated question shown again": [
    "Generált kérdés ismét látható",
    "Genereret spørgsmål vist igen",
    "Erstellte Frage wieder angezeigt",
  ],
  "Questions of a room made again": [
    "Egy szoba kérdései újrakészítve",
    "Et rums spørgsmål lavet igen",
    "Fragen eines Raums neu erstellt",
  ],
  "Reindexing of a drive started": [
    "Egy meghajtó újraindexelése elindítva",
    "Genindeksering af et drev startet",
    "Neuindizierung eines Laufwerks gestartet",
  ],
  "Reindexing of a drive finished": [
    "Egy meghajtó újraindexelése befejeződött",
    "Genindeksering af et drev afsluttet",
    "Neuindizierung eines Laufwerks abgeschlossen",
  ],
  "Reindexing of a drive failed": [
    "Egy meghajtó újraindexelése sikertelen",
    "Genindeksering af et drev mislykkedes",
    "Neuindizierung eines Laufwerks fehlgeschlagen",
  ],
  "Reindexing of a drive cancelled": [
    "Egy meghajtó újraindexelése megszakítva",
    "Genindeksering af et drev annulleret",
    "Neuindizierung eines Laufwerks abgebrochen",
  ],
  "Reindex drives": ["Meghajtók újraindexelése", "Genindeksér drev", "Laufwerke neu indizieren"],
  "Sends the files of a drive through the index again: new and changed files are read, files that are gone are removed. Use it when a document does not seem to be up to date. It runs in the background and questions are answered first.":
    [
      "A meghajtó fájljait újra átfuttatja az indexen: az új és módosult fájlokat beolvassa, az már nem létezőket eltávolítja. Akkor használja, ha egy dokumentum nem tűnik naprakésznek. A háttérben fut, a kérdéseket előbb válaszolja meg.",
      "Sender et drevs filer gennem indekset igen: nye og ændrede filer læses, filer der er væk fjernes. Brug det, når et dokument ikke ser ud til at være opdateret. Det kører i baggrunden, og spørgsmål besvares først.",
      "Schickt die Dateien eines Laufwerks erneut durch den Index: neue und geänderte Dateien werden gelesen, nicht mehr vorhandene entfernt. Nutzen Sie es, wenn ein Dokument nicht aktuell wirkt. Es läuft im Hintergrund, Fragen werden zuerst beantwortet.",
    ],
  "There are no drives to reindex yet.": [
    "Még nincs újraindexelhető meghajtó.",
    "Der er endnu ingen drev at genindeksere.",
    "Es gibt noch keine Laufwerke zum Neuindizieren.",
  ],
  "Reindex the drive {name}?": [
    "Újraindexeli a(z) {name} meghajtót?",
    "Vil du genindeksere drevet {name}?",
    "Laufwerk {name} neu indizieren?",
  ],
  "Every file of the drive is read and indexed again, in the background. For a large drive this can take a long time; the drive stays searchable meanwhile.":
    [
      "A meghajtó minden fájlját újra beolvassa és indexeli a háttérben. Nagy meghajtónál ez sokáig tarthat; közben a meghajtó kereshető marad.",
      "Alle drevets filer læses og indekseres igen i baggrunden. For et stort drev kan det tage lang tid; drevet kan stadig søges i imens.",
      "Jede Datei des Laufwerks wird im Hintergrund erneut gelesen und indiziert. Bei einem großen Laufwerk kann das lange dauern; das Laufwerk bleibt dabei durchsuchbar.",
    ],
  "Start reindexing": ["Újraindexelés indítása", "Start genindeksering", "Neuindizierung starten"],
  Reindex: ["Újraindexelés", "Genindeksér", "Neu indizieren"],
  "ViVeSecBox drive": ["ViVeSecBox meghajtó", "ViVeSecBox-drev", "ViVeSecBox-Laufwerk"],
  "Room on this box": ["Szoba ezen a boxon", "Rum på denne boks", "Raum auf dieser Box"],
  "These are the rooms of this app on this box; every app has its own. ViVeSecBox drives are not rooms: they appear under Reindex drives while the ViVeSecBox is connected.":
    [
      "Ez az alkalmazás szobái ezen a boxon; minden alkalmazásnak saját szobái vannak. A ViVeSecBox meghajtói nem szobák: az Meghajtók újraindexelése kártyán jelennek meg, amíg a ViVeSecBox kapcsolódik.",
      "Dette er denne apps rum på denne boks; hver app har sine egne. ViVeSecBox-drev er ikke rum: de vises under Genindeksér drev, mens ViVeSecBox er forbundet.",
      "Das sind die Räume dieser App auf dieser Box; jede App hat eigene. ViVeSecBox-Laufwerke sind keine Räume: Sie erscheinen unter Laufwerke neu indizieren, solange die ViVeSecBox verbunden ist.",
    ],
  "Waiting for its turn": ["Sorára vár", "Venter på tur", "Wartet auf die Reihe"],
  Reindexing: ["Újraindexelés folyik", "Genindekserer", "Wird neu indiziert"],
  Reindexed: ["Újraindexelve", "Genindekseret", "Neu indiziert"],
  "Reindexing failed": [
    "Az újraindexelés sikertelen",
    "Genindeksering mislykkedes",
    "Neuindizierung fehlgeschlagen",
  ],
  "Reindexing cancelled": [
    "Az újraindexelés megszakítva",
    "Genindeksering annulleret",
    "Neuindizierung abgebrochen",
  ],
  "{done} of {total} files": [
    "{done} / {total} fájl",
    "{done} af {total} filer",
    "{done} von {total} Dateien",
  ],
  "{indexed} indexed, {skipped} skipped, {removed} removed, {failed} failed": [
    "{indexed} indexelve, {skipped} kihagyva, {removed} eltávolítva, {failed} sikertelen",
    "{indexed} indekseret, {skipped} sprunget over, {removed} fjernet, {failed} mislykkedes",
    "{indexed} indiziert, {skipped} übersprungen, {removed} entfernt, {failed} fehlgeschlagen",
  ],
  "Total reindex time: {seconds} s": [
    "?jraindexel?s teljes ideje: {seconds} s",
    "Samlet genindekseringstid: {seconds} s",
    "Gesamte Neuindizierungszeit: {seconds} s",
  ],
  "ViVeSecBox fetch: {total} s total, {max} s max": [
    "ViVeSecBox lek?r?s: ?sszesen {total} s, maximum {max} s",
    "ViVeSecBox-hentning: {total} s i alt, {max} s maks.",
    "ViVeSecBox-Abruf: insgesamt {total} s, maximal {max} s",
  ],
  "RAG ingest: {total} s total, {max} s max; extraction {extract} s, embedding {embed} s": [
    "RAG indexel?s: ?sszesen {total} s, maximum {max} s; kivonatol?s {extract} s, be?gyaz?s {embed} s",
    "RAG-indl?sning: {total} s i alt, {max} s maks.; udtr?kning {extract} s, indlejring {embed} s",
    "RAG-Aufnahme: insgesamt {total} s, maximal {max} s; Extraktion {extract} s, Einbettung {embed} s",
  ],
  "{chunks} chunks, {calls} embedding calls": [
    "{chunks} chunk, {calls} be?gyaz?si h?v?s",
    "{chunks} chunks, {calls} indlejringskald",
    "{chunks} Chunks, {calls} Einbettungsaufrufe",
  ],
  "Slowest ViVeSecBox fetches: {files}": [
    "Leglassabb ViVeSecBox-lek?r?sek: {files}",
    "Langsomste ViVeSecBox-hentninger: {files}",
    "Langsamste ViVeSecBox-Abrufe: {files}",
  ],
  "This drive is already being reindexed.": [
    "Ezt a meghajtót már újraindexelik.",
    "Dette drev genindekseres allerede.",
    "Dieses Laufwerk wird bereits neu indiziert.",
  ],
  "The ViVeSecBox is not connected, so its files cannot be read.": [
    "A ViVeSecBox nincs csatlakoztatva, ezért a fájljai nem olvashatók.",
    "ViVeSecBox er ikke forbundet, så dens filer kan ikke læses.",
    "Die ViVeSecBox ist nicht verbunden, daher können ihre Dateien nicht gelesen werden.",
  ],
  "This account is not linked to a ViVeSecBox user, so the files of the drive cannot be read.": [
    "Ez a fiók nincs ViVeSecBox-felhasználóhoz kötve, ezért a meghajtó fájljai nem olvashatók.",
    "Denne konto er ikke knyttet til en ViVeSecBox-bruger, så drevets filer kan ikke læses.",
    "Dieses Konto ist keinem ViVeSecBox-Benutzer zugeordnet, daher können die Dateien des Laufwerks nicht gelesen werden.",
  ],
  "The AI Box is busy with other background work. Try again in a moment.": [
    "Az AI Box más háttérmunkával van elfoglalva. Próbálja újra egy pillanat múlva.",
    "AI Box er optaget af andet baggrundsarbejde. Prøv igen om lidt.",
    "Die AI Box ist mit anderer Hintergrundarbeit beschäftigt. Versuchen Sie es gleich noch einmal.",
  ],
  "The storage is locked, so nothing can be indexed now.": [
    "A tároló zárolva van, ezért most semmi sem indexelhető.",
    "Lageret er låst, så intet kan indekseres nu.",
    "Der Speicher ist gesperrt, daher kann jetzt nichts indiziert werden.",
  ],
  "The drive was not found.": [
    "A meghajtó nem található.",
    "Drevet blev ikke fundet.",
    "Das Laufwerk wurde nicht gefunden.",
  ],
  "The reindexing failed. The event log has the details.": [
    "Az újraindexelés sikertelen volt. A részletek az eseménynaplóban vannak.",
    "Genindekseringen mislykkedes. Hændelsesloggen har detaljerne.",
    "Die Neuindizierung ist fehlgeschlagen. Details stehen im Ereignisprotokoll.",
  ],
  "An update of the AI Box was being installed. Try again when it is finished.": [
    "Éppen az AI Box frissítése települt. Próbálja újra, ha befejeződött.",
    "En opdatering af AI Box blev installeret. Prøv igen, når den er færdig.",
    "Gerade wurde ein Update der AI Box installiert. Versuchen Sie es erneut, wenn es abgeschlossen ist.",
  ],
  "Downloading definitions is switched off on this AI Box (MATRIX_CLAMAV_ONLINE).": [
    "Ezen az AI Boxon a definíciók letöltése ki van kapcsolva (MATRIX_CLAMAV_ONLINE).",
    "Download af definitioner er slået fra på denne AI Box (MATRIX_CLAMAV_ONLINE).",
    "Das Herunterladen von Definitionen ist auf dieser AI Box ausgeschaltet (MATRIX_CLAMAV_ONLINE).",
  ],
  "The definitions were downloaded less than an hour ago. Try again later.": [
    "A definíciók letöltése egy óránál nem régebben történt. Próbálja újra később.",
    "Definitionerne blev hentet for mindre end en time siden. Prøv igen senere.",
    "Die Definitionen wurden vor weniger als einer Stunde heruntergeladen. Versuchen Sie es später erneut.",
  ],
  "The download failed.": [
    "A letöltés nem sikerült.",
    "Downloadet mislykkedes.",
    "Der Download ist fehlgeschlagen.",
  ],
  "An uploaded file was refused: it is not a plain file or it is too large.": [
    "Egy feltöltött fájl el lett utasítva: nem közönséges fájl, vagy túl nagy.",
    "En uploadet fil blev afvist: den er ikke en almindelig fil, eller den er for stor.",
    "Eine hochgeladene Datei wurde abgelehnt: Sie ist keine normale Datei oder zu groß.",
  ],
  "There is no uploaded file to install.": [
    "Nincs telepíthető feltöltött fájl.",
    "Der er ingen uploadet fil at installere.",
    "Es gibt keine hochgeladene Datei zum Installieren.",
  ],
  "The files were refused: the ClamAV signature is not valid, a file is not the database its name says, or none is newer than the installed one.":
    [
      "A fájlok el lettek utasítva: a ClamAV-aláírás érvénytelen, egy fájl nem az az adatbázis, amit a neve mond, vagy egyik sem újabb a telepítettnél.",
      "Filerne blev afvist: ClamAV-signaturen er ugyldig, en fil er ikke den database, dens navn angiver, eller ingen er nyere end den installerede.",
      "Die Dateien wurden abgelehnt: Die ClamAV-Signatur ist ungültig, eine Datei ist nicht die Datenbank, die ihr Name angibt, oder keine ist neuer als die installierte.",
    ],
  "The installation failed. The previous definitions stay in use.": [
    "A telepítés nem sikerült. A korábbi definíciók maradnak használatban.",
    "Installationen mislykkedes. De tidligere definitioner forbliver i brug.",
    "Die Installation ist fehlgeschlagen. Die bisherigen Definitionen bleiben in Gebrauch.",
  ],
  "Choose the files main.cvd, daily.cvd or bytecode.cvd (under these names).": [
    "A main.cvd, daily.cvd vagy bytecode.cvd fájlokat válassza (ezeken a neveken).",
    "Vælg filerne main.cvd, daily.cvd eller bytecode.cvd (under disse navne).",
    "Wählen Sie die Dateien main.cvd, daily.cvd oder bytecode.cvd (unter diesen Namen).",
  ],
  "Uploaded. Install them to put them in use.": [
    "Feltöltve. A használatba vételhez telepítse őket.",
    "Uploadet. Installer dem for at tage dem i brug.",
    "Hochgeladen. Installieren Sie sie, um sie zu verwenden.",
  ],
  "in progress…": ["folyamatban…", "i gang…", "läuft…"],
  installed: ["telepítve", "installeret", "installiert"],
  "nothing newer: the installed definitions stay": [
    "nincs újabb: a telepített definíciók maradnak",
    "intet nyere: de installerede definitioner bevares",
    "nichts Neueres: die installierten Definitionen bleiben",
  ],
  "Uploaded files": ["Feltöltött fájlok", "Uploadede filer", "Hochgeladene Dateien"],
  "The virus definitions are old. Update them here.": [
    "A vírusdefiníciók elavultak. Itt frissítheti őket.",
    "Virusdefinitionerne er gamle. Opdater dem her.",
    "Die Virendefinitionen sind veraltet. Aktualisieren Sie sie hier.",
  ],
  "Update the virus definitions": [
    "A vírusdefiníciók frissítése",
    "Opdater virusdefinitionerne",
    "Virendefinitionen aktualisieren",
  ],
  // AI26: the time zone of the AI Box on the administration page.
  "The AI Box does not know this time zone.": [
    "Az AI Box nem ismeri ezt az időzónát.",
    "AI Box kender ikke denne tidszone.",
    "Die AI Box kennt diese Zeitzone nicht.",
  ],
  "The time zone could not be applied. The previous zone stays in use.": [
    "Az időzónát nem sikerült beállítani. Az előző zóna marad érvényben.",
    "Tidszonen kunne ikke anvendes. Den tidligere zone bevares.",
    "Die Zeitzone konnte nicht übernommen werden. Die bisherige Zone bleibt in Gebrauch.",
  ],
  "The time zone cannot be set from here on this AI Box.": [
    "Ezen az AI Boxon az időzóna innen nem állítható.",
    "Tidszonen kan ikke indstilles herfra på denne AI Box.",
    "Die Zeitzone kann auf dieser AI Box nicht von hier aus eingestellt werden.",
  ],
  "A time zone change is already waiting.": [
    "Már vár egy időzóna-módosítás.",
    "En ændring af tidszonen venter allerede.",
    "Eine Änderung der Zeitzone wartet bereits.",
  ],
  "Time zone of the AI Box: {zone}. It is set at installation on this AI Box (MATRIX_TIMEZONE).": [
    "Az AI Box időzónája: {zone}. Ezen az AI Boxon a telepítéskor állítják be (MATRIX_TIMEZONE).",
    "AI Box' tidszone: {zone}. Den indstilles ved installationen på denne AI Box (MATRIX_TIMEZONE).",
    "Zeitzone der AI Box: {zone}. Sie wird auf dieser AI Box bei der Installation eingestellt (MATRIX_TIMEZONE).",
  ],
  "Time zone of the AI Box: {zone}": [
    "Az AI Box időzónája: {zone}",
    "AI Box' tidszone: {zone}",
    "Zeitzone der AI Box: {zone}",
  ],
  "Confirmed by {user} ({time}).": [
    "Jóváhagyta: {user} ({time}).",
    "Bekræftet af {user} ({time}).",
    "Bestätigt von {user} ({time}).",
  ],
  "No administrator has set the time zone yet. The AI Box runs in {zone}, the zone of its installation; schedules, case numbers and document time stamps follow it. Confirm it or choose the zone of the customer's site.":
    [
      "Még egy adminisztrátor sem állította be az időzónát. Az AI Box a telepítés helyének zónájában ({zone}) fut; az ütemezések, az ügyszámok és a dokumentumok időbélyegei ezt követik. Hagyja jóvá, vagy válassza a megrendelő telephelyének zónáját.",
      "Ingen administrator har indstillet tidszonen endnu. AI Box kører i {zone}, installationens zone; planlægninger, sagsnumre og dokumenters tidsstempler følger den. Bekræft den, eller vælg zonen for kundens lokation.",
      "Noch kein Administrator hat die Zeitzone eingestellt. Die AI Box läuft in {zone}, der Zone ihrer Installation; Zeitpläne, Aktenzeichen und Zeitstempel von Dokumenten folgen ihr. Bestätigen Sie sie oder wählen Sie die Zone des Kundenstandorts.",
    ],
  "This app still runs in {zone}; it takes the new zone when it restarts.": [
    "Ez az alkalmazás még {zone} zónában fut; az új zónát az újraindításkor veszi át.",
    "Denne app kører stadig i {zone}; den overtager den nye zone, når den genstarter.",
    "Diese App läuft noch in {zone}; sie übernimmt die neue Zone beim Neustart.",
  ],
  "The request has waited {n} s. The time zone service of the AI Box may not run (vivesec-matrix-timezone).":
    [
      "A kérés {n} mp óta vár. Lehet, hogy az AI Box időzóna-szolgáltatása nem fut (vivesec-matrix-timezone).",
      "Anmodningen har ventet i {n} s. AI Box' tidszonetjeneste kører muligvis ikke (vivesec-matrix-timezone).",
      "Die Anfrage wartet seit {n} s. Der Zeitzonendienst der AI Box läuft möglicherweise nicht (vivesec-matrix-timezone).",
    ],
  "The AI Box is setting the time zone. Its apps restart, which takes about a minute; this page follows by itself.":
    [
      "Az AI Box beállítja az időzónát. Az alkalmazásai újraindulnak, ez kb. egy percig tart; ez az oldal magától követi.",
      "AI Box indstiller tidszonen. Dens apps genstarter, hvilket tager omkring et minut; denne side følger med af sig selv.",
      "Die AI Box stellt die Zeitzone ein. Ihre Apps starten neu, was etwa eine Minute dauert; diese Seite folgt von selbst.",
    ],
  "Time zone": ["Időzóna", "Tidszone", "Zeitzone"],
  "This computer is in {zone}.": [
    "Ez a számítógép {zone} zónában van.",
    "Denne computer er i {zone}.",
    "Dieser Computer ist in {zone}.",
  ],
  "Changing the zone sets it for the whole AI Box (every app) and restarts the apps for about a minute: running tasks may be interrupted.":
    [
      "A zóna módosítása az egész AI Boxra (minden alkalmazásra) érvényes, és kb. egy percre újraindítja az alkalmazásokat: a futó feladatok megszakadhatnak.",
      "Ændring af zonen gælder for hele AI Box (alle apps) og genstarter apps i omkring et minut: kørende opgaver kan blive afbrudt.",
      "Die Änderung der Zone gilt für die ganze AI Box (jede App) und startet die Apps für etwa eine Minute neu: laufende Aufgaben können unterbrochen werden.",
    ],
  "Set {zone}": ["{zone} beállítása", "Indstil {zone}", "{zone} einstellen"],
  "Confirm {zone}": ["{zone} jóváhagyása", "Bekræft {zone}", "{zone} bestätigen"],
  "Set the time zone of the AI Box": [
    "Állítsa be az AI Box időzónáját",
    "Indstil AI Box' tidszone",
    "Stellen Sie die Zeitzone der AI Box ein",
  ],
  "The AI Box is setting {zone}. Its apps restart, which takes about a minute.": [
    "Az AI Box beállítja ezt: {zone}. Az alkalmazásai újraindulnak, ez kb. egy percig tart.",
    "AI Box indstiller {zone}. Dens apps genstarter, hvilket tager omkring et minut.",
    "Die AI Box stellt {zone} ein. Ihre Apps starten neu, was etwa eine Minute dauert.",
  ],
  "It runs in {zone}, the zone of its installation. This computer is in {browser}. Schedules, case numbers and document time stamps follow the zone of the AI Box.":
    [
      "A telepítés helyének zónájában ({zone}) fut. Ez a számítógép {browser} zónában van. Az ütemezések, az ügyszámok és a dokumentumok időbélyegei az AI Box zónáját követik.",
      "Den kører i {zone}, installationens zone. Denne computer er i {browser}. Planlægninger, sagsnumre og dokumenters tidsstempler følger AI Box' zone.",
      "Sie läuft in {zone}, der Zone ihrer Installation. Dieser Computer ist in {browser}. Zeitpläne, Aktenzeichen und Zeitstempel von Dokumenten folgen der Zone der AI Box.",
    ],
  "It runs in {zone}, the zone of its installation. Schedules, case numbers and document time stamps follow the zone of the AI Box.":
    [
      "A telepítés helyének zónájában ({zone}) fut. Az ütemezések, az ügyszámok és a dokumentumok időbélyegei az AI Box zónáját követik.",
      "Den kører i {zone}, installationens zone. Planlægninger, sagsnumre og dokumenters tidsstempler følger AI Box' zone.",
      "Sie läuft in {zone}, der Zone ihrer Installation. Zeitpläne, Aktenzeichen und Zeitstempel von Dokumenten folgen der Zone der AI Box.",
    ],
  "Use {zone}": ["{zone} használata", "Brug {zone}", "{zone} verwenden"],
  "Choose another zone": ["Másik zóna választása", "Vælg en anden zone", "Andere Zone wählen"],
  "Last: {action}, {status} ({time}, {user})": [
    "Utoljára: {action}, {status} ({time}, {user})",
    "Senest: {action}, {status} ({time}, {user})",
    "Zuletzt: {action}, {status} ({time}, {user})",
  ],
  "The request has waited {n} s. The definitions service of the AI Box may not run (vivesec-matrix-clamav-defs).":
    [
      "A kérés {n} mp óta vár. Lehet, hogy az AI Box definíciós szolgáltatása nem fut (vivesec-matrix-clamav-defs).",
      "Anmodningen har ventet i {n} s. AI Box' definitionstjeneste kører muligvis ikke (vivesec-matrix-clamav-defs).",
      "Die Anfrage wartet seit {n} s. Der Definitionsdienst der AI Box läuft möglicherweise nicht (vivesec-matrix-clamav-defs).",
    ],
  "The AI Box is working on the request…": [
    "Az AI Box dolgozik a kérésen…",
    "AI Box arbejder på anmodningen…",
    "Die AI Box bearbeitet die Anfrage…",
  ],
  "Download now": ["Letöltés most", "Hent nu", "Jetzt herunterladen"],
  "Upload .cvd files": [".cvd fájlok feltöltése", "Upload .cvd-filer", ".cvd-Dateien hochladen"],
  "Download fetches the signed files from database.clamav.net, at most once an hour. Without internet access, upload main.cvd, daily.cvd and bytecode.cvd (e.g. from another machine's freshclam).":
    [
      "A letöltés a database.clamav.net-ről hozza az aláírt fájlokat, legfeljebb óránként egyszer. Internet nélkül töltse fel a main.cvd, daily.cvd és bytecode.cvd fájlt (pl. egy másik gép freshclam-jából).",
      "Download henter de signerede filer fra database.clamav.net, højst én gang i timen. Uden internetadgang skal du uploade main.cvd, daily.cvd og bytecode.cvd (f.eks. fra en anden maskines freshclam).",
      "Der Download holt die signierten Dateien von database.clamav.net, höchstens einmal pro Stunde. Ohne Internetzugang laden Sie main.cvd, daily.cvd und bytecode.cvd hoch (z. B. aus dem freshclam eines anderen Rechners).",
    ],
  "This AI Box does not download definitions. Upload main.cvd, daily.cvd and bytecode.cvd (e.g. from another machine's freshclam).":
    [
      "Ez az AI Box nem tölt le definíciókat. Töltse fel a main.cvd, daily.cvd és bytecode.cvd fájlt (pl. egy másik gép freshclam-jából).",
      "Denne AI Box henter ikke definitioner. Upload main.cvd, daily.cvd og bytecode.cvd (f.eks. fra en anden maskines freshclam).",
      "Diese AI Box lädt keine Definitionen herunter. Laden Sie main.cvd, daily.cvd und bytecode.cvd hoch (z. B. aus dem freshclam eines anderen Rechners).",
    ],
  "Uploading {name}: {p}%": [
    "{name} feltöltése: {p}%",
    "Uploader {name}: {p}%",
    "{name} wird hochgeladen: {p}%",
  ],
  "{name}: version {v}, built {b} (checked when installed)": [
    "{name}: {v}. verzió, készült: {b} (telepítéskor ellenőrizzük)",
    "{name}: version {v}, bygget {b} (kontrolleres ved installation)",
    "{name}: Version {v}, erstellt {b} (wird bei der Installation geprüft)",
  ],
  "{name}: incomplete ({mb} MB)": [
    "{name}: hiányos ({mb} MB)",
    "{name}: ufuldstændig ({mb} MB)",
    "{name}: unvollständig ({mb} MB)",
  ],
  "Install the uploaded files": [
    "A feltöltött fájlok telepítése",
    "Installer de uploadede filer",
    "Hochgeladene Dateien installieren",
  ],
  "Virus definitions cannot be updated from here on this AI Box.": [
    "Ezen az AI Boxon a vírusdefiníciók innen nem frissíthetők.",
    "Virusdefinitioner kan ikke opdateres herfra på denne AI Box.",
    "Virendefinitionen können auf dieser AI Box nicht von hier aus aktualisiert werden.",
  ],
  "The AI Box is still working on the previous request.": [
    "Az AI Box még az előző kérésen dolgozik.",
    "AI Box arbejder stadig på den forrige anmodning.",
    "Die AI Box bearbeitet noch die vorherige Anfrage.",
  ],
  "Only main.cvd, daily.cvd and bytecode.cvd can be uploaded.": [
    "Csak main.cvd, daily.cvd és bytecode.cvd tölthető fel.",
    "Kun main.cvd, daily.cvd og bytecode.cvd kan uploades.",
    "Nur main.cvd, daily.cvd und bytecode.cvd können hochgeladen werden.",
  ],
  "The upload was interrupted. Remove the files and upload them again.": [
    "A feltöltés megszakadt. Távolítsa el a fájlokat, és töltse fel őket újra.",
    "Uploadet blev afbrudt. Fjern filerne, og upload dem igen.",
    "Der Upload wurde unterbrochen. Entfernen Sie die Dateien und laden Sie sie erneut hoch.",
  ],
  "The file is not a ClamAV database (.cvd).": [
    "A fájl nem ClamAV-adatbázis (.cvd).",
    "Filen er ikke en ClamAV-database (.cvd).",
    "Die Datei ist keine ClamAV-Datenbank (.cvd).",
  ],
  complete: ["kész", "færdig", "fertig"],
  "partial result": ["részeredmény", "delresultat", "Teilergebnis"],
  "error or skipped run": [
    "hiba vagy kimaradt futás",
    "fejl eller sprunget kørsel over",
    "Fehler oder ausgelassener Lauf",
  ],
  "e.g. Reports/Monthly": [
    "pl. Riportok/Havi",
    "fx Rapporter/Månedlige",
    "z. B. Berichte/Monatlich",
  ],
  "A folder under the target, in the box's own rooms; empty: the result folder. Its access is checked at each run.":
    [
      "Mappa a cél alatt, a box saját szobáiban; üresen: az eredménymappa. A jogosultságot minden futás ellenőrzi.",
      "En mappe under målet, i boksens egne rum; tom: resultatmappen. Adgangen kontrolleres ved hver kørsel.",
      "Ein Ordner unter dem Ziel, in den eigenen Räumen der Box; leer: der Ergebnisordner. Der Zugriff wird bei jedem Lauf geprüft.",
    ],
  "Tokens: {tokens}. Empty: the box's own name.": [
    "Helyettesítők: {tokens}. Üresen: a box saját neve.",
    "Pladsholdere: {tokens}. Tom: boksens eget navn.",
    "Platzhalter: {tokens}. Leer: der eigene Name der Box.",
  ],
  "First file: {name}": ["Első fájl: {name}", "Første fil: {name}", "Erste Datei: {name}"],
  "as in the task": ["ahogy a feladatban", "som i opgaven", "wie in der Aufgabe"],
  "every run on the same case number": [
    "minden futás ugyanazon az ügyszámon",
    "hver kørsel på samme sagsnummer",
    "jeder Lauf unter demselben Aktenzeichen",
  ],
  "a new case number for each run": [
    "minden futás új ügyszámot kap",
    "et nyt sagsnummer for hver kørsel",
    "für jeden Lauf ein neues Aktenzeichen",
  ],
  "Notify me": ["Értesítés", "Giv mig besked", "Benachrichtigen"],
  Paused: ["Szünetel", "Sat på pause", "Pausiert"],
  Ended: ["Befejeződött", "Afsluttet", "Beendet"],
  "Every scheduled task of this app. A schedule you pause here stays paused until an administrator resumes it; each run checks its owner's access again.":
    [
      "Az alkalmazás összes ütemezett feladata. Az itt szüneteltetett ütemezés addig szünetel, amíg egy adminisztrátor nem folytatja; minden futás újra ellenőrzi a tulajdonos jogosultságát.",
      "Alle planlagte opgaver i denne app. En plan, du sætter på pause her, forbliver på pause, indtil en administrator genoptager den; hver kørsel kontrollerer ejerens adgang igen.",
      "Alle geplanten Aufgaben dieser App. Ein hier pausierter Zeitplan bleibt pausiert, bis ein Administrator ihn fortsetzt; jeder Lauf prüft den Zugriff des Eigentümers erneut.",
    ],
  "Times of the box ({zone}).": [
    "A box ideje ({zone}).",
    "Boksens tid ({zone}).",
    "Zeit der Box ({zone}).",
  ],
  "No schedules yet.": ["Még nincs ütemezés.", "Ingen planer endnu.", "Noch keine Zeitpläne."],
  "Schedule owner": ["Tulajdonos", "Ejer", "Eigentümer"],
  "Next run": ["Következő futás", "Næste kørsel", "Nächster Lauf"],
  "Last result": ["Utolsó eredmény", "Seneste resultat", "Letztes Ergebnis"],
  "paused by an administrator": [
    "egy adminisztrátor szüneteltette",
    "sat på pause af en administrator",
    "von einem Administrator pausiert",
  ],
  "no case number could be issued": [
    "nem sikerült ügyszámot kiadni",
    "der kunne ikke udstedes et sagsnummer",
    "es konnte kein Aktenzeichen vergeben werden",
  ],
  "Only a finished task of the task list can be scheduled.": [
    "Csak a feladatlista egy befejezett feladata ütemezhető.",
    "Kun en færdig opgave i opgavelisten kan planlægges.",
    "Nur eine abgeschlossene Aufgabe der Aufgabenliste kann geplant werden.",
  ],
  "An administrator paused this schedule: only an administrator can resume it.": [
    "Ezt az ütemezést egy adminisztrátor szüneteltette: csak adminisztrátor folytathatja.",
    "En administrator har sat denne plan på pause: kun en administrator kan genoptage den.",
    "Ein Administrator hat diesen Zeitplan pausiert: Nur ein Administrator kann ihn fortsetzen.",
  ],
  "A target folder can be set only in the box's own rooms.": [
    "Célmappa csak a box saját szobáiban adható meg.",
    "En målmappe kan kun angives i boksens egne rum.",
    "Ein Zielordner kann nur in den eigenen Räumen der Box angegeben werden.",
  ],
  "The target folder is not valid: use folder names separated by '/', without '..'.": [
    "A célmappa érvénytelen: '/' jellel elválasztott mappaneveket adjon meg, '..' nélkül.",
    "Målmappen er ugyldig: brug mappenavne adskilt af '/', uden '..'.",
    "Der Zielordner ist ungültig: Verwenden Sie durch '/' getrennte Ordnernamen, ohne '..'.",
  ],
  "The file name template is not valid: check the tokens and the characters.": [
    "A fájlnév-sablon érvénytelen: ellenőrizze a helyettesítőket és a karaktereket.",
    "Filnavnsskabelonen er ugyldig: kontroller pladsholderne og tegnene.",
    "Die Dateinamenvorlage ist ungültig: Prüfen Sie die Platzhalter und die Zeichen.",
  ],
  "Case numbers are not asked in this app.": [
    "Ebben az alkalmazásban nincs ügyszám.",
    "Denne app beder ikke om sagsnumre.",
    "Diese App fragt keine Aktenzeichen ab.",
  ],
  "This app issues no case numbers: a new number for each run cannot be set.": [
    "Ez az alkalmazás nem ad ki ügyszámot: futásonként új szám nem állítható be.",
    "Denne app udsteder ingen sagsnumre: et nyt nummer for hver kørsel kan ikke vælges.",
    "Diese App vergibt keine Aktenzeichen: Ein neues Aktenzeichen je Lauf ist nicht möglich.",
  ],
  "The result can be saved only into a room of the box.": [
    "Az eredmény csak a box egy szobájába menthető.",
    "Resultatet kan kun gemmes i et rum i boksen.",
    "Das Ergebnis kann nur in einem Raum der Box gespeichert werden.",
  ],
  "This format cannot be made for the task: choose another one.": [
    "Ez a formátum nem készíthető el a feladathoz: válasszon másikat.",
    "Dette format kan ikke laves for opgaven: vælg et andet.",
    "Dieses Format kann für die Aufgabe nicht erstellt werden: Wählen Sie ein anderes.",
  ],
  // ---- Case numbers: administration card ----
  "Off: no case number is asked for": [
    "Ki: nem kér ügyszámot",
    "Fra: der bedes ikke om et sagsnummer",
    "Aus: es wird kein Aktenzeichen verlangt",
  ],
  "Optional: a case number may be given": [
    "Opcionális: ügyszám megadható",
    "Valgfrit: et sagsnummer kan angives",
    "Optional: ein Aktenzeichen kann angegeben werden",
  ],
  "Required: a case number is asked for before every question and task": [
    "Kötelező: minden kérdés és feladat előtt ügyszámot kér",
    "Påkrævet: der bedes om et sagsnummer før hvert spørgsmål og hver opgave",
    "Erforderlich: vor jeder Frage und Aufgabe wird ein Aktenzeichen verlangt",
  ],
  Never: ["Soha", "Aldrig", "Nie"],
  "Every year": ["Évente", "Hvert år", "Jedes Jahr"],
  "Every month": ["Havonta", "Hver måned", "Jeden Monat"],
  "Year, 4 digits": ["Év, 4 számjegy", "År, 4 cifre", "Jahr, 4 Ziffern"],
  "Year, 2 digits": ["Év, 2 számjegy", "År, 2 cifre", "Jahr, 2 Ziffern"],
  "Month, 2 digits": ["Hónap, 2 számjegy", "Måned, 2 cifre", "Monat, 2 Ziffern"],
  "Sequence number": ["Sorszám", "Løbenummer", "Laufende Nummer"],
  "Sequence number, padded with zeros to n digits (1 to 12)": [
    "Sorszám, n számjegyre nullákkal kiegészítve (1–12)",
    "Løbenummer, udfyldt med nuller til n cifre (1 til 12)",
    "Laufende Nummer, mit Nullen auf n Ziffern aufgefüllt (1 bis 12)",
  ],
  "The prefix set here": [
    "Az itt megadott előtag",
    "Præfikset, der er angivet her",
    "Das hier festgelegte Präfix",
  ],
  "The template must be text.": [
    "A sablon csak szöveg lehet.",
    "Skabelonen skal være tekst.",
    "Die Vorlage muss Text sein.",
  ],
  "The template is empty.": ["A sablon üres.", "Skabelonen er tom.", "Die Vorlage ist leer."],
  "The template, or a number made from it, is too long (at most {max} characters).": [
    "A sablon vagy a belőle készült szám túl hosszú (legfeljebb {max} karakter).",
    "Skabelonen eller et nummer lavet efter den er for langt (højst {max} tegn).",
    "Die Vorlage oder eine daraus gebildete Nummer ist zu lang (höchstens {max} Zeichen).",
  ],
  "The template has control characters.": [
    "A sablon vezérlőkaraktereket tartalmaz.",
    "Skabelonen indeholder kontroltegn.",
    "Die Vorlage enthält Steuerzeichen.",
  ],
  "A curly bracket in the template is not part of a token or is not closed.": [
    "A sablonban egy kapcsos zárójel nem tartozik tokenhez, vagy nincs lezárva.",
    "En tuborgparentes i skabelonen hører ikke til et token eller er ikke lukket.",
    "Eine geschweifte Klammer in der Vorlage gehört zu keinem Token oder ist nicht geschlossen.",
  ],
  "The template has an unknown token, or a width on a token that takes none. See the tokens below.":
    [
      "A sablonban ismeretlen token van, vagy olyan tokenen van szélesség, amely nem fogad el ilyet. Lásd lent a tokeneket.",
      "Skabelonen har et ukendt token, eller en bredde på et token, der ikke tager en. Se tokens nedenfor.",
      "Die Vorlage enthält ein unbekanntes Token oder eine Breite an einem Token, das keine hat. Siehe die Token unten.",
    ],
  "The width of the sequence number is 1 to {max} digits.": [
    "A sorszám szélessége 1–{max} számjegy.",
    "Løbenummerets bredde er 1 til {max} cifre.",
    "Die Breite der laufenden Nummer beträgt 1 bis {max} Ziffern.",
  ],
  "The template needs exactly one sequence token, for example {SORSZÁM:4}.": [
    "A sablonban pontosan egy sorszám-token kell, például {SORSZÁM:4}.",
    "Skabelonen skal have præcis ét løbenummer-token, for eksempel {SORSZÁM:4}.",
    "Die Vorlage braucht genau ein Token für die laufende Nummer, zum Beispiel {SORSZÁM:4}.",
  ],
  "The prefix must be text.": [
    "Az előtag csak szöveg lehet.",
    "Præfikset skal være tekst.",
    "Das Präfix muss Text sein.",
  ],
  "The prefix is too long (at most {max} characters).": [
    "Az előtag túl hosszú (legfeljebb {max} karakter).",
    "Præfikset er for langt (højst {max} tegn).",
    "Das Präfix ist zu lang (höchstens {max} Zeichen).",
  ],
  "The prefix takes no spaces, curly brackets or control characters.": [
    "Az előtagban nem lehet szóköz, kapcsos zárójel vagy vezérlőkarakter.",
    "Præfikset må ikke indeholde mellemrum, tuborgparenteser eller kontroltegn.",
    "Das Präfix darf keine Leerzeichen, geschweiften Klammern oder Steuerzeichen enthalten.",
  ],
  "The template uses the prefix token, so a prefix is needed.": [
    "A sablon az előtag-tokent használja, ezért előtag megadása kötelező.",
    "Skabelonen bruger præfiks-tokenet, så et præfiks er påkrævet.",
    "Die Vorlage verwendet das Präfix-Token, daher ist ein Präfix nötig.",
  ],
  "The first number must be a whole number.": [
    "A kezdőérték egész szám kell legyen.",
    "Det første nummer skal være et heltal.",
    "Die erste Nummer muss eine ganze Zahl sein.",
  ],
  "The first number is out of range (0 to {max}).": [
    "A kezdőérték kívül esik a megengedett tartományon (0–{max}).",
    "Det første nummer er uden for intervallet (0 til {max}).",
    "Die erste Nummer liegt außerhalb des Bereichs (0 bis {max}).",
  ],
  "Choose when the count starts again.": [
    "Válassza ki, mikor induljon újra a számozás.",
    "Vælg, hvornår nummereringen starter forfra.",
    "Wählen Sie, wann die Zählung neu beginnt.",
  ],
  "Starting again every year needs the year in the template.": [
    "Az éves nullázáshoz az évnek szerepelnie kell a sablonban.",
    "Genstart hvert år kræver året i skabelonen.",
    "Ein jährlicher Neubeginn braucht das Jahr in der Vorlage.",
  ],
  "Starting again every month needs the year and the month in the template.": [
    "A havi nullázáshoz az évnek és a hónapnak is szerepelnie kell a sablonban.",
    "Genstart hver måned kræver året og måneden i skabelonen.",
    "Ein monatlicher Neubeginn braucht das Jahr und den Monat in der Vorlage.",
  ],
  "The box does not accept this value.": [
    "A box nem fogadja el ezt az értéket.",
    "Boksen accepterer ikke denne værdi.",
    "Die Box akzeptiert diesen Wert nicht.",
  ],
  "Case numbers of the {app}: whether users give one before a question or task, and how the box numbers new cases. The settings apply to this app only.":
    [
      "{app} ügyszámai: kell-e ügyszámot megadni kérdés vagy feladat előtt, és hogyan számozza a box az új ügyeket. A beállítások csak erre az alkalmazásra vonatkoznak.",
      "Sagsnumre i {app}: om brugerne angiver et før et spørgsmål eller en opgave, og hvordan boksen nummererer nye sager. Indstillingerne gælder kun for denne app.",
      "Aktenzeichen der {app}: ob Benutzer vor einer Frage oder Aufgabe eines angeben und wie die Box neue Fälle nummeriert. Die Einstellungen gelten nur für diese App.",
    ],
  "Case number mode": ["Ügyszám-mód", "Sagsnummertilstand", "Aktenzeichen-Modus"],
  "No mode was chosen here yet: the box configuration decides. Saving fixes the mode shown.": [
    "Itt még nem választottak módot: a box beállítása dönt. A mentés rögzíti a mutatott módot.",
    "Der er endnu ikke valgt en tilstand her: boksens konfiguration afgør. Når du gemmer, fastlægges den viste tilstand.",
    "Hier wurde noch kein Modus gewählt: die Konfiguration der Box entscheidet. Beim Speichern wird der angezeigte Modus festgelegt.",
  ],
  Template: ["Sablon", "Skabelon", "Vorlage"],
  "Text and tokens, with any separator between them. Leave it empty for free-form case numbers.": [
    "Szöveg és tokenek, tetszőleges elválasztóval. Hagyja üresen, ha az ügyszám szabad szöveg legyen.",
    "Tekst og tokens med vilkårlige skilletegn imellem. Lad den være tom for frie sagsnumre.",
    "Text und Token mit beliebigen Trennzeichen. Leer lassen für frei eingegebene Aktenzeichen.",
  ],
  Prefix: ["Előtag", "Præfiks", "Präfix"],
  "Used for the prefix token of the template.": [
    "A sablon előtag-tokenjéhez használatos.",
    "Bruges til skabelonens præfiks-token.",
    "Wird für das Präfix-Token der Vorlage verwendet.",
  ],
  "First number": ["Kezdőérték", "Første nummer", "Erste Nummer"],
  "The first sequence number of a period. Raising it moves the count forward.": [
    "Egy időszak első sorszáma. Növelése előreugrasztja a számozást.",
    "Det første løbenummer i en periode. Hvis det hæves, rykker nummereringen frem.",
    "Die erste laufende Nummer eines Zeitraums. Eine Erhöhung setzt die Zählung vor.",
  ],
  "The count starts again": [
    "A számozás újraindul",
    "Nummereringen starter forfra",
    "Die Zählung beginnt neu",
  ],
  "Starting again needs the year (and for every month, the month) in the template.": [
    "Az újraindításhoz az évnek (havi nullázásnál a hónapnak is) szerepelnie kell a sablonban.",
    "Genstart kræver året (og ved hver måned også måneden) i skabelonen.",
    "Ein Neubeginn braucht das Jahr (bei monatlichem Neubeginn auch den Monat) in der Vorlage.",
  ],
  "Next case number": ["Következő ügyszám", "Næste sagsnummer", "Nächstes Aktenzeichen"],
  "The next number cannot be worked out now.": [
    "A következő szám most nem állapítható meg.",
    "Det næste nummer kan ikke beregnes nu.",
    "Die nächste Nummer kann jetzt nicht ermittelt werden.",
  ],
  "Without a template, case numbers must have the form the box configuration sets.": [
    "Sablon nélkül az ügyszámnak a box beállításában megadott formájúnak kell lennie.",
    "Uden skabelon skal sagsnumre have den form, som boksens konfiguration angiver.",
    "Ohne Vorlage müssen Aktenzeichen die in der Konfiguration der Box festgelegte Form haben.",
  ],
  "Without a template, a case number is free text and the box issues none.": [
    "Sablon nélkül az ügyszám szabad szöveg, és a box nem ad ki számot.",
    "Uden skabelon er et sagsnummer frit tekst, og boksen udsteder ingen.",
    "Ohne Vorlage ist ein Aktenzeichen freier Text, und die Box vergibt keine.",
  ],
  "The saved numbering is not valid any more, so the box issues no numbers.": [
    "A mentett számozás már nem érvényes, ezért a box nem ad ki számokat.",
    "Den gemte nummerering er ikke længere gyldig, så boksen udsteder ingen numre.",
    "Die gespeicherte Nummerierung ist nicht mehr gültig, daher vergibt die Box keine Nummern.",
  ],
  "Tokens for the template": [
    "A sablon tokenjei",
    "Tokens til skabelonen",
    "Token für die Vorlage",
  ],
  "Changing the settings never rewrites a number already issued. A new template or prefix starts a new count.":
    [
      "A beállítások módosítása a már kiadott számokat nem írja át. Új sablon vagy előtag új számlálót indít.",
      "Ændring af indstillingerne omskriver aldrig et nummer, der allerede er udstedt. En ny skabelon eller et nyt præfiks starter en ny tæller.",
      "Eine Änderung der Einstellungen schreibt bereits vergebene Nummern nie um. Eine neue Vorlage oder ein neues Präfix beginnt eine neue Zählung.",
    ],
  "The case number settings were saved.": [
    "Az ügyszám-beállítások mentve.",
    "Sagsnummerindstillingerne er gemt.",
    "Die Aktenzeichen-Einstellungen wurden gespeichert.",
  ],
  // ---- Case numbers: choosing the case of a conversation or task ----
  "Case number": ["Ügyszám", "Sagsnummer", "Aktenzeichen"],
  "Choose the case this conversation or task belongs to. It is logged with every question.": [
    "Válassza ki az ügyet, amelyhez ez a beszélgetés vagy feladat tartozik. Minden kérdésnél naplózzuk.",
    "Vælg den sag, som denne samtale eller opgave hører til. Det logges ved hvert spørgsmål.",
    "Wählen Sie den Fall, zu dem diese Unterhaltung oder Aufgabe gehört. Er wird bei jeder Frage protokolliert.",
  ],
  "You may choose the case this conversation or task belongs to. It is logged with every question.":
    [
      "Megadhatja az ügyet, amelyhez ez a beszélgetés vagy feladat tartozik. Minden kérdésnél naplózzuk.",
      "Du kan vælge den sag, som denne samtale eller opgave hører til. Det logges ved hvert spørgsmål.",
      "Sie können den Fall wählen, zu dem diese Unterhaltung oder Aufgabe gehört. Er wird bei jeder Frage protokolliert.",
    ],
  "New case": ["Új ügy", "Ny sag", "Neuer Fall"],
  "The box gives the next case number.": [
    "A box a következő ügyszámot adja.",
    "Boksen giver det næste sagsnummer.",
    "Die Box vergibt das nächste Aktenzeichen.",
  ],
  "Continue an existing case": [
    "Meglévő ügy folytatása",
    "Fortsæt en eksisterende sag",
    "Bestehenden Fall fortsetzen",
  ],
  "Pick an earlier case number or type one.": [
    "Válasszon egy korábbi ügyszámot, vagy írjon be egyet.",
    "Vælg et tidligere sagsnummer, eller skriv et.",
    "Wählen Sie ein früheres Aktenzeichen oder geben Sie eines ein.",
  ],
  "Next case number: {number}": [
    "Következő ügyszám: {number}",
    "Næste sagsnummer: {number}",
    "Nächstes Aktenzeichen: {number}",
  ],
  "The next case number cannot be shown now. The box issues it when you send.": [
    "A következő ügyszám most nem mutatható. A box az elküldéskor adja ki.",
    "Det næste sagsnummer kan ikke vises nu. Boksen udsteder det, når du sender.",
    "Das nächste Aktenzeichen kann jetzt nicht angezeigt werden. Die Box vergibt es beim Senden.",
  ],
  "The number is taken when you send the first question or task, not now.": [
    "A számot az első kérdés vagy feladat elküldésekor foglalja le a rendszer, nem most.",
    "Nummeret tages, når du sender det første spørgsmål eller den første opgave, ikke nu.",
    "Die Nummer wird beim Senden der ersten Frage oder Aufgabe vergeben, nicht jetzt.",
  ],
  "Search or type a case number": [
    "Keresés vagy ügyszám beírása",
    "Søg eller skriv et sagsnummer",
    "Aktenzeichen suchen oder eingeben",
  ],
  "The case number could not be checked.": [
    "Az ügyszám nem ellenőrizhető.",
    "Sagsnummeret kunne ikke kontrolleres.",
    "Das Aktenzeichen konnte nicht geprüft werden.",
  ],
  "Enter or choose a case number.": [
    "Írjon be vagy válasszon egy ügyszámot.",
    "Skriv eller vælg et sagsnummer.",
    "Geben Sie ein Aktenzeichen ein oder wählen Sie eines.",
  ],
  "The case number is too long.": [
    "Az ügyszám túl hosszú.",
    "Sagsnummeret er for langt.",
    "Das Aktenzeichen ist zu lang.",
  ],
  "The case number has characters that are not allowed.": [
    "Az ügyszám nem megengedett karaktereket tartalmaz.",
    "Sagsnummeret indeholder ikke-tilladte tegn.",
    "Das Aktenzeichen enthält nicht erlaubte Zeichen.",
  ],
  "This number is not in the list yet. It is added when you use it.": [
    "Ez a szám még nincs a listában. Használatkor bekerül.",
    "Dette nummer er ikke på listen endnu. Det tilføjes, når du bruger det.",
    "Diese Nummer steht noch nicht in der Liste. Sie wird beim Verwenden aufgenommen.",
  ],
  "The earlier case numbers could not be loaded.": [
    "A korábbi ügyszámok nem tölthetők be.",
    "De tidligere sagsnumre kunne ikke indlæses.",
    "Die früheren Aktenzeichen konnten nicht geladen werden.",
  ],
  "No earlier case number matches.": [
    "Nincs találat a korábbi ügyszámok között.",
    "Intet tidligere sagsnummer matcher.",
    "Kein früheres Aktenzeichen passt.",
  ],
  "Continue without a case number": [
    "Folytatás ügyszám nélkül",
    "Fortsæt uden sagsnummer",
    "Ohne Aktenzeichen fortfahren",
  ],
  "Filter by case number": [
    "Szűrés ügyszámra",
    "Filtrer efter sagsnummer",
    "Nach Aktenzeichen filtern",
  ],
  "All case numbers": ["Minden ügyszám", "Alle sagsnumre", "Alle Aktenzeichen"],
  // AK23: event log, details and the last English aria-labels/titles.
  "User added to the app": [
    "Felhasználó hozzáadva az alkalmazáshoz",
    "Bruger tilføjet til appen",
    "Benutzer zur App hinzugefügt",
  ],
  "User removed from the app": [
    "Felhasználó eltávolítva az alkalmazásból",
    "Bruger fjernet fra appen",
    "Benutzer aus der App entfernt",
  ],
  "ViVeSecBox user linked": [
    "ViVeSecBox-felhasználó összekapcsolva",
    "ViVeSecBox-bruger forbundet",
    "ViVeSecBox-Benutzer verknüpft",
  ],
  "ViVeSecBox user unlinked": [
    "ViVeSecBox-felhasználó leválasztva",
    "ViVeSecBox-bruger afkoblet",
    "ViVeSecBox-Benutzer getrennt",
  ],
  "Link code created": ["Összekapcsolási kód létrehozva", "Koblingskode oprettet", "Verknüpfungscode erstellt"],
  "Too many link attempts": [
    "Túl sok összekapcsolási kísérlet",
    "For mange koblingsforsøg",
    "Zu viele Verknüpfungsversuche",
  ],
  "Link code wrong or expired": [
    "Az összekapcsolási kód hibás vagy lejárt",
    "Koblingskoden er forkert eller udløbet",
    "Verknüpfungscode falsch oder abgelaufen",
  ],
  Administrator: ["Adminisztrátor", "Administrator", "Administrator"],
  Analyst: ["Elemző", "Analytiker", "Analyst"],
  Leader: ["Vezető", "Leder", "Leiter"],
  Drives: ["Meghajtók", "Drev", "Laufwerke"],
  Status: ["Állapot", "Status", "Status"],
  "Unknown user": ["Ismeretlen felhasználó", "Ukendt bruger", "Unbekannter Benutzer"],
  "Directory sign-in is off": [
    "A címtáras bejelentkezés ki van kapcsolva",
    "Katalogindlogning er slået fra",
    "Die Verzeichnisanmeldung ist ausgeschaltet",
  ],
  "Directory name already taken": [
    "A címtári név már foglalt",
    "Katalognavnet er allerede i brug",
    "Der Verzeichnisname ist bereits vergeben",
  ],
  "Authenticator code": ["Hitelesítőkód", "Godkendelseskode", "Authentifizierungscode"],
  "Authenticator enrolment": [
    "Hitelesítő alkalmazás regisztrálása",
    "Registrering af godkendelsesapp",
    "Registrierung der Authenticator-App",
  ],
  "ViVeSecBox user": ["ViVeSecBox-felhasználó", "ViVeSecBox-bruger", "ViVeSecBox-Benutzer"],
  "Changed fields": ["Módosított mezők", "Ændrede felter", "Geänderte Felder"],
  "Sessions ended": ["Megszüntetett munkamenetek", "Afsluttede sessioner", "Beendete Sitzungen"],
  Session: ["Munkamenet", "Session", "Sitzung"],
  "Automatic user limit reached": [
    "Az automatikus felhasználók korlátja elérve",
    "Grænsen for automatiske brugere er nået",
    "Limit für automatische Benutzer erreicht",
  ],
  "ViVeSecBox owner": ["ViVeSecBox tulajdonosa", "ViVeSecBox-ejer", "ViVeSecBox-Eigentümer"],
  "Wrong or expired code": ["Hibás vagy lejárt kód", "Forkert eller udløbet kode", "Falscher oder abgelaufener Code"],
  "AI agents": ["MI-ügynökök", "AI-agenter", "KI-Agenten"],
  "Close document viewer": ["Dokumentumnézet bezárása", "Luk dokumentvisning", "Dokumentansicht schließen"],
  "Previous match": ["Előző találat", "Forrige match", "Vorheriger Treffer"],
  "Next match": ["Következő találat", "Næste match", "Nächster Treffer"],
  "Close viewer": ["Nézet bezárása", "Luk visning", "Ansicht schließen"],
  Toggle: ["Be/ki", "Skift", "Umschalten"],
  "Open source in Drive": [
    "Forrás megnyitása a meghajtón",
    "Åbn kilden i drevet",
    "Quelle im Laufwerk öffnen",
  ],
  "File actions": ["Fájlműveletek", "Filhandlinger", "Dateiaktionen"],
  "VAT rates": ["ÁFA-kulcsok", "Momssatser", "Mehrwertsteuersätze"],
  "The VAT rate table was not saved: an entry is not valid.": [
    "Az ÁFA-kulcstábla nem lett mentve: egy bejegyzés érvénytelen.",
    "Momssatstabellen blev ikke gemt: en post er ugyldig.",
    "Die Mehrwertsteuertabelle wurde nicht gespeichert: ein Eintrag ist ungültig.",
  ],
  "One table for every app of this machine. The AI Box uses these rates only to check the rate a document shows and to fill in a missing net or gross amount. What the document itself says always wins.":
    [
      "Egy tábla a gép minden alkalmazásának. Az AI Box ezeket a kulcsokat csak arra használja, hogy ellenőrizze a dokumentumon szereplő kulcsot, és pótolja a hiányzó nettó vagy bruttó összeget. A dokumentum saját adata mindig elsőbbséget élvez.",
      "Én tabel for alle apps på denne maskine. AI Box bruger kun satserne til at kontrollere den sats, et dokument viser, og til at udfylde et manglende netto- eller bruttobeløb. Det, dokumentet selv angiver, har altid forrang.",
      "Eine Tabelle für alle Apps dieses Geräts. Die AI Box nutzt diese Sätze nur, um den Satz in einem Dokument zu prüfen und einen fehlenden Netto- oder Bruttobetrag zu ergänzen. Was im Dokument selbst steht, hat immer Vorrang.",
    ],
  "No VAT rates are set: the AI Box reads VAT from the documents alone and does not check the rates.":
    [
      "Nincs megadva ÁFA-kulcs: az AI Box az ÁFÁ-t csak a dokumentumokból olvassa, a kulcsokat nem ellenőrzi.",
      "Der er ikke angivet momssatser: AI Box læser kun moms fra dokumenterne og kontrollerer ikke satserne.",
      "Es sind keine Mehrwertsteuersätze festgelegt: Die AI Box liest die Mehrwertsteuer nur aus den Dokumenten und prüft die Sätze nicht.",
    ],
  "Home country": ["Saját ország", "Hjemland", "Heimatland"],
  "Used when a document names no country.": [
    "Akkor érvényes, ha a dokumentumból nem derül ki az ország.",
    "Bruges, når et dokument ikke angiver et land.",
    "Gilt, wenn ein Dokument kein Land nennt.",
  ],
  "Rate (%)": ["Kulcs (%)", "Sats (%)", "Satz (%)"],
  Category: ["Kategória", "Kategori", "Kategorie"],
  "Standard rate": ["Általános kulcs", "Normalsats", "Regelsatz"],
  "Reduced rate": ["Kedvezményes kulcs", "Nedsat sats", "Ermäßigter Satz"],
  "Zero rate": ["Nulla kulcs", "Nulsats", "Nullsatz"],
  Exempt: ["Mentes", "Fritaget", "Steuerbefreit"],
  "Reverse charge": ["Fordított adózás", "Omvendt betalingspligt", "Reverse Charge"],
  "Add rate": ["Kulcs hozzáadása", "Tilføj sats", "Satz hinzufügen"],
  "Add the suggested rates": [
    "Javasolt kulcsok hozzáadása",
    "Tilføj de foreslåede satser",
    "Vorgeschlagene Sätze hinzufügen",
  ],
  "The suggested standard rates are as of {date}. Check them against the current law before saving.":
    [
      "A javasolt általános kulcsok {date} szerinti állapotot tükröznek. Mentés előtt vesse össze őket a hatályos jogszabályokkal.",
      "De foreslåede normalsatser er pr. {date}. Kontrollér dem mod gældende lov, før du gemmer.",
      "Die vorgeschlagenen Regelsätze haben den Stand {date}. Prüfen Sie sie vor dem Speichern anhand der geltenden Rechtslage.",
    ],
  "Row {n}: {problem}": ["{n}. sor: {problem}", "Række {n}: {problem}", "Zeile {n}: {problem}"],
  "The entry is not valid.": [
    "A bejegyzés érvénytelen.",
    "Posten er ugyldig.",
    "Der Eintrag ist ungültig.",
  ],
  "The country is a two-letter ISO code (for example HU, DE, GB).": [
    "Az ország kétbetűs ISO-kód (például HU, DE, GB).",
    "Landet er en ISO-kode på to bogstaver (for eksempel HU, DE, GB).",
    "Das Land ist ein zweistelliger ISO-Code (zum Beispiel HU, DE, GB).",
  ],
  "A date is not valid.": [
    "Egy dátum érvénytelen.",
    "En dato er ugyldig.",
    "Ein Datum ist ungültig.",
  ],
  "The rate is between 0 and 100 % with at most two decimals. Only the zero rate, exempt and reverse charge categories are 0 %.":
    [
      "A kulcs 0 és 100 % közötti, legfeljebb két tizedesjeggyel. 0 % csak a nulla kulcs, a mentes és a fordított adózás kategóriában lehet, és ezekben mindig 0 %.",
      "Satsen ligger mellem 0 og 100 % med højst to decimaler. Kun kategorierne nulsats, fritaget og omvendt betalingspligt er 0 %.",
      "Der Satz liegt zwischen 0 und 100 % mit höchstens zwei Dezimalstellen. Nur die Kategorien Nullsatz, steuerbefreit und Reverse Charge haben 0 %.",
    ],
  "The period ends before it starts.": [
    "Az időszak vége a kezdete előtt van.",
    "Perioden slutter, før den begynder.",
    "Der Zeitraum endet vor seinem Beginn.",
  ],
  "The note is one line of at most 200 characters.": [
    "A megjegyzés egyetlen sor, legfeljebb 200 karakter.",
    "Noten er én linje på højst 200 tegn.",
    "Die Notiz ist eine Zeile mit höchstens 200 Zeichen.",
  ],
  "This rate overlaps another rate of the same country and category in the same period.": [
    "Ez a kulcs átfedésben van ugyanazon ország és kategória egy másik kulcsával ugyanabban az időszakban.",
    "Denne sats overlapper en anden sats for samme land og kategori i samme periode.",
    "Dieser Satz überschneidet sich mit einem anderen Satz desselben Landes und derselben Kategorie im selben Zeitraum.",
  ],
  "The home country has no rate in the table.": [
    "A saját országnak nincs kulcsa a táblában.",
    "Hjemlandet har ingen sats i tabellen.",
    "Für das Heimatland steht kein Satz in der Tabelle.",
  ],
  "The table has too many rates.": [
    "A táblában túl sok kulcs van.",
    "Tabellen har for mange satser.",
    "Die Tabelle enthält zu viele Sätze.",
  ],
};

export function translateExact(text: string, lang: Lang): string | null {
  const hit = M[text] ?? SCHEDULE_TEXT[text];
  if (!hit) return null;
  if (lang === "HU") return hit[0];
  if (lang === "DA") return hit[1];
  if (lang === "DE") return hit[2];
  return text;
}
