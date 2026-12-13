import type { Tri } from "./i18n-data";

/* F2: the words of the schedule dialog, of a rule read as a sentence
   (schedule-text.ts) and of the work calendar in the administration. Keyed by the
   English source string like the table in i18n-data.ts, which falls back to this
   one. A sentence is one key, never put together from pieces. */
export const SCHEDULE_TEXT: Record<string, Tri> = {
  // ---- a rule as a sentence ----
  "Once on {date}, ready by {time}": [
    "Egyszeri futás: {date}, kész: {time}",
    "Én gang den {date}, klar kl. {time}",
    "Einmalig am {date}, fertig um {time}",
  ],
  "On the first {weekday} of each month, ready by {time}": [
    "Minden hónap első {weekday}, kész: {time}",
    "Den første {weekday} i hver måned, klar kl. {time}",
    "Jeden ersten {weekday} im Monat, fertig um {time}",
  ],
  "On the second {weekday} of each month, ready by {time}": [
    "Minden hónap második {weekday}, kész: {time}",
    "Den anden {weekday} i hver måned, klar kl. {time}",
    "Jeden zweiten {weekday} im Monat, fertig um {time}",
  ],
  "On the third {weekday} of each month, ready by {time}": [
    "Minden hónap harmadik {weekday}, kész: {time}",
    "Den tredje {weekday} i hver måned, klar kl. {time}",
    "Jeden dritten {weekday} im Monat, fertig um {time}",
  ],
  "On the fourth {weekday} of each month, ready by {time}": [
    "Minden hónap negyedik {weekday}, kész: {time}",
    "Den fjerde {weekday} i hver måned, klar kl. {time}",
    "Jeden vierten {weekday} im Monat, fertig um {time}",
  ],
  "On the last {weekday} of each month, ready by {time}": [
    "Minden hónap utolsó {weekday}, kész: {time}",
    "Den sidste {weekday} i hver måned, klar kl. {time}",
    "Jeden letzten {weekday} im Monat, fertig um {time}",
  ],
  "On the first working day of each month, ready by {time}": [
    "Minden hónap első munkanapján, kész: {time}",
    "Den første arbejdsdag i hver måned, klar kl. {time}",
    "Am ersten Arbeitstag jedes Monats, fertig um {time}",
  ],
  "On the last working day of each month, ready by {time}": [
    "Minden hónap utolsó munkanapján, kész: {time}",
    "Den sidste arbejdsdag i hver måned, klar kl. {time}",
    "Am letzten Arbeitstag jedes Monats, fertig um {time}",
  ],
  "On the first working day of each quarter, ready by {time}": [
    "Negyedévente, a negyedév első munkanapján, kész: {time}",
    "Hvert kvartal på kvartalets første arbejdsdag, klar kl. {time}",
    "Vierteljährlich am ersten Arbeitstag des Quartals, fertig um {time}",
  ],
  "On the last working day of each quarter, ready by {time}": [
    "Negyedévente, a negyedév utolsó munkanapján, kész: {time}",
    "Hvert kvartal på kvartalets sidste arbejdsdag, klar kl. {time}",
    "Vierteljährlich am letzten Arbeitstag des Quartals, fertig um {time}",
  ],
  "On day {n} of each quarter, ready by {time}": [
    "Negyedévente, a negyedév {n}. napján, kész: {time}",
    "Hvert kvartal på kvartalets {n}. dag, klar kl. {time}",
    "Vierteljährlich am {n}. Tag des Quartals, fertig um {time}",
  ],
  "On the last day of each quarter, ready by {time}": [
    "Negyedévente, a negyedév utolsó napján, kész: {time}",
    "Hvert kvartal på kvartalets sidste dag, klar kl. {time}",
    "Vierteljährlich am letzten Tag des Quartals, fertig um {time}",
  ],
  "On day {day} of the first month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév első hónapjának {day}. napján, kész: {time}",
    "Hvert kvartal den {day}. i kvartalets første måned, klar kl. {time}",
    "Vierteljährlich am {day}. des ersten Monats im Quartal, fertig um {time}",
  ],
  "On day {day} of the second month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév második hónapjának {day}. napján, kész: {time}",
    "Hvert kvartal den {day}. i kvartalets anden måned, klar kl. {time}",
    "Vierteljährlich am {day}. des zweiten Monats im Quartal, fertig um {time}",
  ],
  "On day {day} of the third month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév harmadik hónapjának {day}. napján, kész: {time}",
    "Hvert kvartal den {day}. i kvartalets tredje måned, klar kl. {time}",
    "Vierteljährlich am {day}. des dritten Monats im Quartal, fertig um {time}",
  ],
  "On the last day of the first month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév első hónapjának utolsó napján, kész: {time}",
    "Hvert kvartal på sidste dag i kvartalets første måned, klar kl. {time}",
    "Vierteljährlich am letzten Tag des ersten Monats im Quartal, fertig um {time}",
  ],
  "On the last day of the second month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév második hónapjának utolsó napján, kész: {time}",
    "Hvert kvartal på sidste dag i kvartalets anden måned, klar kl. {time}",
    "Vierteljährlich am letzten Tag des zweiten Monats im Quartal, fertig um {time}",
  ],
  "On the last day of the third month of each quarter, ready by {time}": [
    "Negyedévente, a negyedév harmadik hónapjának utolsó napján, kész: {time}",
    "Hvert kvartal på sidste dag i kvartalets tredje måned, klar kl. {time}",
    "Vierteljährlich am letzten Tag des dritten Monats im Quartal, fertig um {time}",
  ],
  "Every year on {month} {day}, ready by {time}": [
    "Évente, {month} {day}. napján, kész: {time}",
    "Hvert år den {day}. {month}, klar kl. {time}",
    "Jährlich am {day}. {month}, fertig um {time}",
  ],
  "Every year on the last day of {month}, ready by {time}": [
    "Évente, {month} utolsó napján, kész: {time}",
    "Hvert år på sidste dag i {month}, klar kl. {time}",
    "Jährlich am letzten Tag im {month}, fertig um {time}",
  ],
  "Every day from {start}, ready by {time}": [
    "Naponta, kezdőnap: {start}, kész: {time}",
    "Hver dag fra {start}, klar kl. {time}",
    "Jeden Tag ab {start}, fertig um {time}",
  ],
  "Every {n} days from {start}, ready by {time}": [
    "{n} naponta, kezdőnap: {start}, kész: {time}",
    "Hver {n}. dag fra {start}, klar kl. {time}",
    "Alle {n} Tage ab {start}, fertig um {time}",
  ],
  "Every week from {start}, ready by {time}": [
    "Hetente, kezdőnap: {start}, kész: {time}",
    "Hver uge fra {start}, klar kl. {time}",
    "Jede Woche ab {start}, fertig um {time}",
  ],
  "Every {n} weeks from {start}, ready by {time}": [
    "{n} hetente, kezdőnap: {start}, kész: {time}",
    "Hver {n}. uge fra {start}, klar kl. {time}",
    "Alle {n} Wochen ab {start}, fertig um {time}",
  ],
  "Every month from {start}, ready by {time}": [
    "Havonta, kezdőnap: {start}, kész: {time}",
    "Hver måned fra {start}, klar kl. {time}",
    "Jeden Monat ab {start}, fertig um {time}",
  ],
  "Every {n} months from {start}, ready by {time}": [
    "{n} havonta, kezdőnap: {start}, kész: {time}",
    "Hver {n}. måned fra {start}, klar kl. {time}",
    "Alle {n} Monate ab {start}, fertig um {time}",
  ],
  "Every quarter from {start}, ready by {time}": [
    "Negyedévente, kezdőnap: {start}, kész: {time}",
    "Hvert kvartal fra {start}, klar kl. {time}",
    "Jedes Quartal ab {start}, fertig um {time}",
  ],
  "Every {n} quarters from {start}, ready by {time}": [
    "{n} negyedévente, kezdőnap: {start}, kész: {time}",
    "Hvert {n}. kvartal fra {start}, klar kl. {time}",
    "Alle {n} Quartale ab {start}, fertig um {time}",
  ],
  "On these dates: {dates}, ready by {time}": [
    "Ezeken a napokon: {dates}, kész: {time}",
    "På disse datoer: {dates}, klar kl. {time}",
    "An diesen Terminen: {dates}, fertig um {time}",
  ],
  "On these dates: {dates} and {n} more, ready by {time}": [
    "Ezeken a napokon: {dates} és még {n}, kész: {time}",
    "På disse datoer: {dates} og {n} mere, klar kl. {time}",
    "An diesen Terminen: {dates} und {n} weitere, fertig um {time}",
  ],
  "On a rest day it runs on the previous working day.": [
    "Munkaszüneti napon az előző munkanapon fut.",
    "På en fridag kører den på den foregående arbejdsdag.",
    "An einem arbeitsfreien Tag läuft sie am vorherigen Arbeitstag.",
  ],
  "On a rest day it runs on the next working day.": [
    "Munkaszüneti napon a következő munkanapon fut.",
    "På en fridag kører den på den næste arbejdsdag.",
    "An einem arbeitsfreien Tag läuft sie am nächsten Arbeitstag.",
  ],
  "On a rest day it is skipped.": [
    "Munkaszüneti napon kimarad.",
    "På en fridag springes den over.",
    "An einem arbeitsfreien Tag entfällt sie.",
  ],
  "Ends on {date}.": ["Vége: {date}.", "Slutter den {date}.", "Endet am {date}."],
  "Ends after 1 run.": ["1 futás után véget ér.", "Slutter efter 1 kørsel.", "Endet nach 1 Lauf."],
  "Ends after {n} runs.": [
    "{n} futás után véget ér.",
    "Slutter efter {n} kørsler.",
    "Endet nach {n} Läufen.",
  ],

  // ---- the dialog ----
  Once: ["Egyszer", "Én gang", "Einmal"],
  "Weekdays (Monday to Friday)": [
    "Hétköznap (hétfőtől péntekig)",
    "Hverdage (mandag til fredag)",
    "Werktags (Montag bis Freitag)",
  ],
  Quarterly: ["Negyedévente", "Kvartalsvis", "Vierteljährlich"],
  Yearly: ["Évente", "Årligt", "Jährlich"],
  Custom: ["Egyéni", "Brugerdefineret", "Benutzerdefiniert"],
  Date: ["Dátum", "Dato", "Datum"],
  "Which day": ["Melyik nap", "Hvilken dag", "Welcher Tag"],
  "A day of the month": ["A hónap egy napja", "En dag i måneden", "Ein Tag des Monats"],
  "A weekday of the month (first Monday, last Friday)": [
    "A hét egy napja a hónapban (első hétfő, utolsó péntek)",
    "En ugedag i måneden (første mandag, sidste fredag)",
    "Ein Wochentag des Monats (erster Montag, letzter Freitag)",
  ],
  "A working day of the month": [
    "A hónap egy munkanapja",
    "En arbejdsdag i måneden",
    "Ein Arbeitstag des Monats",
  ],
  "Which one": ["Hányadik", "Hvilken", "Welcher"],
  "Day of the week": ["A hét napja", "Ugedag", "Wochentag"],
  First: ["Első", "Første", "Erster"],
  Second: ["Második", "Anden", "Zweiter"],
  Third: ["Harmadik", "Tredje", "Dritter"],
  Fourth: ["Negyedik", "Fjerde", "Vierter"],
  Last: ["Utolsó", "Sidste", "Letzter"],
  "Working day of the month": [
    "A hónap munkanapja",
    "Arbejdsdag i måneden",
    "Arbeitstag des Monats",
  ],
  "A working day of the quarter": [
    "A negyedév egy munkanapja",
    "En arbejdsdag i kvartalet",
    "Ein Arbeitstag des Quartals",
  ],
  "A day of the quarter": ["A negyedév egy napja", "En dag i kvartalet", "Ein Tag des Quartals"],
  "A day of a month of the quarter": [
    "A negyedév egyik hónapjának egy napja",
    "En dag i en af kvartalets måneder",
    "Ein Tag in einem Monat des Quartals",
  ],
  "Working day of the quarter": [
    "A negyedév munkanapja",
    "Arbejdsdag i kvartalet",
    "Arbeitstag des Quartals",
  ],
  "Day of the quarter": ["A negyedév napja", "Dag i kvartalet", "Tag des Quartals"],
  "Last day of the quarter": [
    "A negyedév utolsó napja",
    "Kvartalets sidste dag",
    "Letzter Tag des Quartals",
  ],
  "Month of the quarter": ["A negyedév hónapja", "Kvartalets måned", "Monat des Quartals"],
  "First month of the quarter": [
    "A negyedév első hónapja",
    "Kvartalets første måned",
    "Erster Monat des Quartals",
  ],
  "Second month of the quarter": [
    "A negyedév második hónapja",
    "Kvartalets anden måned",
    "Zweiter Monat des Quartals",
  ],
  "Third month of the quarter": [
    "A negyedév harmadik hónapja",
    "Kvartalets tredje måned",
    "Dritter Monat des Quartals",
  ],
  Month: ["Hónap", "Måned", "Monat"],
  "day(s)": ["nap", "dag(e)", "Tag(e)"],
  "week(s)": ["hét", "uge(r)", "Woche(n)"],
  "month(s)": ["hónap", "måned(er)", "Monat(e)"],
  "quarter(s)": ["negyedév", "kvartal(er)", "Quartal(e)"],
  "At a regular interval": ["Rendszeres időközönként", "Med et fast interval", "In festem Abstand"],
  "On chosen dates": ["Választott napokon", "På valgte datoer", "An gewählten Terminen"],
  Every: ["Minden", "Hver", "Alle"],
  Unit: ["Egység", "Enhed", "Einheit"],
  "Starting on": ["Kezdőnap", "Starter den", "Beginnt am"],
  "Add date": ["Dátum hozzáadása", "Tilføj dato", "Datum hinzufügen"],
  "Remove the date": ["Dátum eltávolítása", "Fjern datoen", "Datum entfernen"],
  "If the day is not a working day": [
    "Ha a nap munkaszüneti nap",
    "Hvis dagen ikke er en arbejdsdag",
    "Wenn der Tag arbeitsfrei ist",
  ],
  "Run anyway": ["Futtatás akkor is", "Kør alligevel", "Trotzdem ausführen"],
  "Run on the previous working day": [
    "Futtatás az előző munkanapon",
    "Kør på den foregående arbejdsdag",
    "Am vorherigen Arbeitstag ausführen",
  ],
  "Run on the next working day": [
    "Futtatás a következő munkanapon",
    "Kør på den næste arbejdsdag",
    "Am nächsten Arbeitstag ausführen",
  ],
  "Skip that run": ["A futás kimarad", "Spring kørslen over", "Lauf überspringen"],
  Ends: ["Vége", "Slutter", "Ende"],
  Never: ["Soha", "Aldrig", "Nie"],
  "On a date": ["Egy dátumon", "På en dato", "An einem Datum"],
  "After a number of runs": [
    "Adott számú futás után",
    "Efter et antal kørsler",
    "Nach einer Anzahl Läufen",
  ],
  "Last day": ["Utolsó nap", "Sidste dag", "Letzter Tag"],
  "Number of runs": ["Futások száma", "Antal kørsler", "Anzahl der Läufe"],
  "This rule has no run ahead or is not valid: check the dates and the end.": [
    "A szabálynak nincs több futása, vagy nem érvényes: ellenőrizze a dátumokat és a véget.",
    "Reglen har ingen kørsler tilbage eller er ugyldig: tjek datoerne og slutningen.",
    "Die Regel hat keinen weiteren Lauf oder ist ungültig: Prüfen Sie die Daten und das Ende.",
  ],
  "The preview could not be made.": [
    "Az előnézet nem készíthető el.",
    "Forhåndsvisningen kunne ikke laves.",
    "Die Vorschau konnte nicht erstellt werden.",
  ],
  "The next 5 runs": ["A következő 5 futás", "De næste 5 kørsler", "Die nächsten 5 Läufe"],
  "Fill in the fields to see the next runs.": [
    "Töltse ki a mezőket, hogy lássa a következő futásokat.",
    "Udfyld felterne for at se de næste kørsler.",
    "Füllen Sie die Felder aus, um die nächsten Läufe zu sehen.",
  ],
  "No run is left by this rule.": [
    "A szabály szerint nincs több futás.",
    "Reglen har ingen kørsler tilbage.",
    "Nach dieser Regel folgt kein Lauf mehr.",
  ],
  "moved from {date}": ["áthelyezve ebből: {date}", "flyttet fra {date}", "verschoben von {date}"],

  // ---- the work calendar (administration) ----
  "Work calendar": ["Munkaszüneti naptár", "Arbejdskalender", "Arbeitskalender"],
  "Scheduled tasks use this calendar to find working days: weekends, the statutory holidays and the days the yearly decree moves are built in. Add the rest days and working days a year still lacks; they apply at once.":
    [
      "Az ütemezett feladatok ebből a naptárból tudják, melyek a munkanapok: a hétvégék, az ünnepnapok és a minisztériumi rendelet által áthelyezett napok beépítettek. Itt adhatja meg az évek még hiányzó munkaszüneti napjait és munkanapjait; azonnal érvénybe lépnek.",
      "Planlagte opgaver bruger denne kalender til at finde arbejdsdage: weekender, helligdage og de dage, som den årlige bekendtgørelse flytter, er indbygget. Tilføj de fridage og arbejdsdage, et år endnu mangler; de gælder med det samme.",
      "Geplante Aufgaben finden mit diesem Kalender die Arbeitstage: Wochenenden, gesetzliche Feiertage und die durch die jährliche Verordnung verschobenen Tage sind eingebaut. Ergänzen Sie die arbeitsfreien Tage und Arbeitstage, die einem Jahr noch fehlen; sie gelten sofort.",
    ],
  "The work calendar is not set up on this box, so it cannot be changed here.": [
    "A munkaszüneti naptár nincs beállítva ezen a boxon, ezért itt nem módosítható.",
    "Arbejdskalenderen er ikke sat op på denne boks og kan derfor ikke ændres her.",
    "Der Arbeitskalender ist auf dieser Box nicht eingerichtet und kann hier nicht geändert werden.",
  ],
  "Decree checked": ["Rendelet ellenőrizve", "Bekendtgørelse kontrolleret", "Verordnung geprüft"],
  "version in force {range}": [
    "hatályos változat: {range}",
    "gældende version: {range}",
    "geltende Fassung: {range}",
  ],
  "Decree not published yet": [
    "A rendelet még nem jelent meg",
    "Bekendtgørelsen er ikke udgivet endnu",
    "Verordnung noch nicht veröffentlicht",
  ],
  "Statutory days only": ["Csak az ünnepnapok", "Kun helligdage", "Nur gesetzliche Feiertage"],
  "Rest days on weekdays (decree)": [
    "Hétköznapi pihenőnapok (rendelet)",
    "Fridage på hverdage (bekendtgørelse)",
    "Arbeitsfreie Wochentage (Verordnung)",
  ],
  "Working weekend days (decree)": [
    "Munkanapként dolgozott hétvégi napok (rendelet)",
    "Arbejdsdage i weekenden (bekendtgørelse)",
    "Arbeitstage am Wochenende (Verordnung)",
  ],
  "Further rest days": [
    "További munkaszüneti napok",
    "Yderligere fridage",
    "Weitere arbeitsfreie Tage",
  ],
  "Further working days": ["További munkanapok", "Yderligere arbejdsdage", "Weitere Arbeitstage"],
  "The date must be in {year}.": [
    "A dátumnak {year} évre kell esnie.",
    "Datoen skal ligge i {year}.",
    "Das Datum muss in {year} liegen.",
  ],
  Year: ["Év", "År", "Jahr"],
  "Add year": ["Év hozzáadása", "Tilføj år", "Jahr hinzufügen"],
  "Last saved by {user}, {time}": [
    "Utoljára mentette: {user}, {time}",
    "Sidst gemt af {user}, {time}",
    "Zuletzt gespeichert von {user}, {time}",
  ],
  "Saved. The next run of {n} waiting schedules was recalculated.": [
    "Mentve. {n} várakozó ütemezés következő futása újraszámolva.",
    "Gemt. Den næste kørsel af {n} ventende planer blev genberegnet.",
    "Gespeichert. Der nächste Lauf von {n} wartenden Zeitplänen wurde neu berechnet.",
  ],
  "The days were not saved: a date is not a date of its year, or it is both a rest day and a working day.":
    [
      "A napok nem lettek mentve: egy dátum nem az adott évre esik, vagy egyszerre munkaszüneti nap és munkanap.",
      "Dagene blev ikke gemt: en dato ligger ikke i sit år, eller den er både fridag og arbejdsdag.",
      "Die Tage wurden nicht gespeichert: Ein Datum liegt nicht in seinem Jahr oder ist zugleich arbeitsfrei und Arbeitstag.",
    ],
  "The work calendar is not set up on this box.": [
    "A munkaszüneti naptár nincs beállítva ezen a boxon.",
    "Arbejdskalenderen er ikke sat op på denne boks.",
    "Der Arbeitskalender ist auf dieser Box nicht eingerichtet.",
  ],
  "The work calendar could not be saved. Try again.": [
    "A munkaszüneti naptár nem menthető. Próbálja újra.",
    "Arbejdskalenderen kunne ikke gemmes. Prøv igen.",
    "Der Arbeitskalender konnte nicht gespeichert werden. Versuchen Sie es erneut.",
  ],
};
