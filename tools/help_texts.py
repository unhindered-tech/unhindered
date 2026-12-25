"""The help pages (English, Dutch), written as HTML to unhindered/help/<language>/<page>.html by `python -m
tools.help_texts`. Each page: an introduction, a small map of the page with its parts numbered, then each part with
its own picture, what it is for and its settings in a table (as the app shows them: tools/make_help_shots.py lists
them from the running app), tips, and links to related pages."""
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "unhindered" / "help"

# page file -> {language: (title, purpose, [points], [related page files])}
PAGES = {
"live": {
 "en": ("Live", "What the camera sees and what Unhindered does right now.", [
   "**Start / Stop** at the top switches the camera on and off.",
   "**On/Off (End)** switches what your gestures do on and off; the camera keeps running.",
   "The picture shows your face with its points. Next to it: your head's angles and **On now**: what is recognised.",
   "The **Setup** card lists what is still to do: calibrate, train your face, add bindings."], ["head", "bindings"]),
 "nl": ("Live", "Wat de camera ziet en wat Unhindered nu doet.", [
   "**Start / Stop** bovenaan zet de camera aan en uit.",
   "**Aan/Uit (End)** zet aan of uit wat je gebaren doen; de camera blijft lopen.",
   "Het beeld laat je gezicht met de punten zien. Ernaast: de hoeken van je hoofd en **Nu aan**: wat herkend wordt.",
   "De kaart **Instellen** laat zien wat er nog moet: kalibreren, je gezicht trainen, koppelingen toevoegen."],
   ["head", "bindings"])},
"bindings": {
 "en": ("Bindings", "What you do, and what happens then. This is where Unhindered becomes yours.", [
   "**Add a binding**: do the gesture (or say the word, press the key) while **Record** listens, then pick what it "
   "does under **Do**.",
   "A binding can count (*raise your eyebrows 3 times*), wait for a hold (*kiss for 1 second*) or combine steps "
   "(*smile, then open your mouth*).",
   "Tick the modes it works in. The switch in front turns one binding off without removing it.",
   "**Edit**, **Copy** and **✕** are at the end of each row. Search finds a binding by name, gesture or action."],
   ["test", "macros", "pads"]),
 "nl": ("Koppelingen", "Wat je doet, en wat er dan gebeurt. Hier maak je Unhindered van jou.", [
   "**Koppeling toevoegen**: doe het gebaar (of zeg het woord, druk de toets) terwijl **Opnemen** luistert, en kies "
   "onder **Doe** wat het doet.",
   "Een koppeling kan tellen (*3 keer je wenkbrauwen optrekken*), wachten op vasthouden (*1 seconde een kus*) of "
   "stappen combineren (*lachen, dan je mond open*).",
   "Vink de standen aan waarin hij werkt. Met de schakelaar ervoor zet je een koppeling uit zonder hem te wissen.",
   "**Bewerken**, **Kopiëren** en **✕** staan aan het eind van elke regel. Zoeken vindt een koppeling op naam, "
   "gebaar of actie."], ["test", "macros", "pads"])},
"head": {
 "en": ("Head & eyes", "How Unhindered reads your head: its range, its centre, and which movements count.", [
   "**Calibrate**: look at each mark with your head, as far as is comfortable. It confirms by itself when you "
   "hold still, or press End / Space.",
   "**Recenter** (top of the window) makes where you look now the middle of the screen.",
   "Tilts and nods can be gestures of their own; set how far they must go here.",
   "Calibrations are kept per camera."], ["mouse", "live"]),
 "nl": ("Hoofd & ogen", "Hoe Unhindered je hoofd leest: het bereik, het midden en welke bewegingen tellen.", [
   "**Kalibreren**: kijk met je hoofd naar elk teken, zo ver als prettig is. Het bevestigt vanzelf als je stilhoudt, "
   "of druk End / spatie.",
   "**Hercentreren** (bovenaan) maakt waar je nu naar kijkt het midden van het scherm.",
   "Kantelen en knikken kunnen eigen gebaren zijn; hier stel je in hoe ver ze moeten gaan.",
   "Kalibraties worden per camera bewaard."], ["mouse", "live"])},
"face-mouth": {
 "en": ("Face & mouth", "Your face gestures: when they count, and which one wins when two look alike.", [
   "Each gesture has a bar: the **red dot** is where it starts, the **orange dot** where it lets go. Drag them.",
   "Face gestures work much better **fitted to your face**: record them once (Maps or Training), then **Fit to my latest face recording**.",
   "**Rules** decide which gesture wins when two show at once, such as *a wink beats a frown*.",
   "**Counting in a row** sets how quick a second or third time must follow."], ["maps", "training", "bindings"]),
 "nl": ("Gezicht & mond", "Je gezichtsgebaren: wanneer ze tellen, en welke wint als twee op elkaar lijken.", [
   "Elk gebaar heeft een balk: de **rode stip** is waar het begint, de **oranje stip** waar het loslaat. Sleep ze.",
   "Gezichtsgebaren werken veel beter **afgestemd op jouw gezicht**: neem ze één keer op (Kaarten of Training) en "
   "kies **Afstemmen op mijn laatste gezichtsopname**.",
   "**Regels** bepalen welk gebaar wint als twee tegelijk te zien zijn, zoals *knipogen wint van fronsen*.",
   "**Tellen achter elkaar** stelt in hoe snel een tweede of derde keer moet volgen."],
   ["maps", "training", "bindings"])},
"camerapad": {
 "en": ("Camera mouse", "Move the pointer like on a touchpad, with your hand or your head.", [
   "A binding with **Move the pointer** switches it on: a pinch moves it with your hand; a held face gesture (a "
   "kiss) lets your head move it while you hold it.",
   "Several camera mice can have their own speed, such as *Normal* and *Precise* for small targets.",
   "**Scrolling**: add a scroll binding, then hold up an open hand and move it up or down; the page follows, like "
   "dragging a touchscreen.",
   "Set where in the picture hands count (the safe zone). How many hands to look for is on the Features page."],
   ["bindings", "mouse"]),
 "nl": ("Cameramuis", "Beweeg de aanwijzer zoals op een touchpad, met je hand of je hoofd.", [
   "Een koppeling met **Aanwijzer bewegen** zet hem aan: knijpen beweegt hem met je hand; een vastgehouden "
   "gezichtsgebaar (een kus) laat je hoofd hem bewegen zolang je het vasthoudt.",
   "Meerdere cameramuizen kunnen een eigen snelheid hebben, zoals *Normaal* en *Precies* voor kleine doelen.",
   "**Scrollen**: voeg een scrollkoppeling toe, houd dan een open hand omhoog en beweeg hem omhoog of omlaag; de "
   "pagina volgt, zoals slepen op een "
   "touchscreen.",
   "Stel in waar in het beeld handen tellen (de veilige zone). Naar hoeveel handen gekeken wordt staat op de pagina "
   "Functies."],
   ["bindings", "mouse"])},
"markers": {
 "en": ("Printed markers", "Paper tags you hold up to the camera: each one is an input of its own.", [
   "**Make the marker sheet…** gives a PDF with 10 markers. Print it and cut them out.",
   "Showing a marker, turning it, tilting it or bringing one edge nearer are all triggers for bindings.",
   "A marker can work as a dial: each step turned is a press.",
   "A marker can also move the pointer, apart from your face."], ["bindings"]),
 "nl": ("Geprinte markers", "Papieren labels die je voor de camera houdt: elk is een eigen invoer.", [
   "**Het markervel maken…** geeft een PDF met 10 markers. Print hem en knip ze uit.",
   "Een marker laten zien, draaien, kantelen of één kant dichterbij brengen: het zijn allemaal triggers voor "
   "koppelingen.",
   "Een marker kan als draaiknop werken: elke stap draaien is een druk.",
   "Een marker kan ook de aanwijzer bewegen, los van je gezicht."], ["bindings"])},
"voice": {
 "en": ("Voice", "Words and sounds as triggers, in any language. Nothing is recorded as audio; it stays on this "
        "computer.", [
   "Switch voice on and **choose your microphone**: the list shows a bar that moves when it hears you.",
   "**Add and record**: say it 5 times after the countdown. Or **Add words** to listen for, without recording.",
   "Two commands that sound alike can be confused: make them more different, or record words that should do "
   "nothing (**other words**).",
   "A sleep and a wake command pause listening, for a call for example."], ["bindings"]),
 "nl": ("Stem", "Woorden en geluiden als trigger, in elke taal. Er wordt geen geluid bewaard; alles blijft op deze "
        "computer.", [
   "Zet stem aan en **kies je microfoon**: de lijst toont een balk die beweegt als hij je hoort.",
   "**Toevoegen en opnemen**: zeg hem 5 keer na het aftellen. Of **Woorden toevoegen** om op te letten, zonder opnemen.",
   "Twee opdrachten die op elkaar lijken kunnen verward worden: maak ze meer verschillend, of neem woorden op die "
   "niets moeten doen (**andere woorden**).",
   "Een slaap- en een wekopdracht zetten het luisteren stil, bijvoorbeeld voor een gesprek."], ["bindings"])},
"macros": {
 "en": ("Macros", "Several things in a row: keys, text, clicks, waits, reading aloud, another macro.", [
   "**Add a step**: anything a binding can do, or a **Wait**. **Record keys** turns what you type into steps.",
   "**All steps** sets how often it runs, or *until you stop it*.",
   "**Try** runs it after 3 seconds. **Add a binding** gives it a gesture.",
   "Starting a macro again while it runs stops it."], ["bindings", "pads"]),
 "nl": ("Macro's", "Meerdere dingen achter elkaar: toetsen, tekst, klikken, wachten, voorlezen, een andere macro.", [
   "**Stap toevoegen**: alles wat een koppeling kan, of **Wachten**. **Toetsen opnemen** maakt stappen van wat je typt.",
   "**Alle stappen** stelt in hoe vaak hij loopt, of *tot je hem stopt*.",
   "**Proberen** start hem na 3 seconden. **Koppeling toevoegen** geeft hem een gebaar.",
   "Een macro opnieuw starten terwijl hij loopt, stopt hem."], ["bindings", "pads"])},
"pads": {
 "en": ("Keyboards & phrases", "A grid on the screen: your head picks a cell, a gesture picks what is in it.", [
   "Built in: a **Keyboard** with word suggestions, **Numbers**, and **Talk** boards with pictures that speak "
   "phrases (full screen).",
   "Open a pad with a binding (**Open/close a pad**). Hold a gesture longer for the second option, such as a capital.",
   "Change any cell: text, keys, a program, any action. Cells can span rows and columns.",
   "Give a cell a picture: a symbol from the built-in set or a picture file of your own.",
   "Pick cells without moving your head: **scanning** (rows light up in turn, one switch picks), or gestures, "
   "keys or words of your own for next / previous row and column.",
   "Set its size, full screen and how see-through it is; **Preview** shows it on the screen."], ["bindings", "reading"]),
 "nl": ("Toetsenborden & zinnen", "Een raster op het scherm: je hoofd kiest een vak, een gebaar kiest wat erin "
        "staat.", [
   "Ingebouwd: een **Toetsenbord** met woordvoorstellen, **Cijfers**, en **Praten**-borden met plaatjes die zinnen "
   "uitspreken (schermvullend).",
   "Open een bord met een koppeling (**Pad openen/sluiten**). Houd een gebaar langer vast voor de tweede keuze, zoals een "
   "hoofdletter.",
   "Verander elk vak: tekst, toetsen, een programma, elke actie. Vakken kunnen over rijen en kolommen lopen.",
   "Geef een vak een plaatje: een symbool uit de ingebouwde set of een eigen afbeelding.",
   "Kies vakken zonder je hoofd te bewegen: **scannen** (rijen lichten om de beurt op, één schakelaar kiest), of "
   "eigen gebaren, toetsen of woorden voor volgende / vorige rij en kolom.",
   "Stel de grootte in, schermvullend en hoe doorzichtig het is; **Voorbeeld** laat het op het scherm zien."],
    ["bindings", "reading"])},
"mouse": {
 "en": ("Mouse", "How the pointer moves, per mode.", [
   "**Gestures only** (new installs): your head moves nothing; gestures do what you bound.",
   "**Desktop**: the pointer goes where your head points. **Mouse-like**: your head pushes it, like a mouse.",
   "**Games**: your head is a joystick; set its dead zone and curve here.",
   "**Pause while typing** and **dwell click** (click by holding still) are here too."], ["head", "camerapad"]),
 "nl": ("Muis", "Hoe de aanwijzer beweegt, per stand.", [
   "**Alleen gebaren** (nieuwe installaties): je hoofd beweegt niets; gebaren doen wat je hebt gekoppeld.",
   "**Bureaublad**: de aanwijzer gaat waar je hoofd heen wijst. **Als een muis**: je hoofd duwt hem, zoals een muis.",
   "**Spelletjes**: je hoofd is een joystick; stel hier de dode zone en de curve in.",
   "**Pauze tijdens typen** en **klikken door stil te houden** staan hier ook."], ["head", "camerapad"])},
"controller": {
 "en": ("Game controller", "A virtual Xbox controller: games see a real one.", [
   "Click a part of the controller and do the gesture: that button is now yours.",
   "Each button can be held, pressed once, or switched on and off.",
   "In Games mode your head can move a stick.",
   "On Windows it needs the free usbip-win2 driver; the page has a button to get it."], ["bindings", "mouse"]),
 "nl": ("Gamecontroller", "Een virtuele Xbox-controller: spellen zien een echte.", [
   "Klik op een deel van de controller en doe het gebaar: die knop is nu van jou.",
   "Elke knop kan vastgehouden worden, één keer gedrukt, of aan- en uitgezet.",
   "In de stand Spelletjes kan je hoofd een stick bewegen.",
   "Op Windows is de gratis driver usbip-win2 nodig; de pagina heeft een knop om hem te halen."],
   ["bindings", "mouse"])},
"magnifier": {
 "en": ("Visual aids", "Help with seeing the screen.", [
   "The system's **magnifier**, on and off with a gesture.",
   "A **reading ruler**: a band, line or light that follows the pointer or where you type.",
   "A **colour filter** for colour blindness, for the whole screen.",
   "**Screen readers** (Orca, NVDA, Narrator): start them, and a pad with their commands.",
   "On Windows, NVDA's installer adds the shortcut **Ctrl+Alt+N**: it starts NVDA (or starts it again), but never "
   "stops it. Stop NVDA with **NVDA key+Q** (the NVDA key is Insert, or Caps Lock in its laptop layout), or with **Start / stop NVDA** on this page. Do not bind Ctrl+Alt+N "
   "yourself while NVDA is installed."],
   ["reading", "bindings"]),
 "nl": ("Visuele hulp", "Hulp bij het zien van het scherm.", [
   "Het **vergrootglas** van het systeem, aan en uit met een gebaar.",
   "Een **leesliniaal**: een band, lijn of licht dat de aanwijzer volgt of waar je typt.",
   "Een **kleurfilter** voor kleurenblindheid, voor het hele scherm.",
   "**Schermlezers** (Orca, NVDA, Verteller): start ze, en een bord met hun opdrachten.",
   "Op Windows voegt het installatieprogramma van NVDA de sneltoets **Ctrl+Alt+N** toe: die start NVDA (of start "
   "hem opnieuw), maar stopt hem nooit. Stop NVDA met **NVDA-toets+Q** (de NVDA-toets is Insert, of Caps Lock in zijn "
   "laptopindeling), of met **NVDA starten / stoppen** op deze pagina. Koppel Ctrl+Alt+N niet zelf zolang NVDA geïnstalleerd is."],
   ["reading", "bindings"])},
"reading": {
 "en": ("Reading & writing", "Reading aloud, word suggestions and dictation, offline.", [
   "**Read aloud**: select text anywhere and use your gesture. Pick a voice per language and the speed.",
   "**Word suggestions** while you type in any program, picked with a gesture or key.",
   "**Dictation**: speak, and the text is typed where you are.",
   "Also: spelling help, mix-ups such as *their / there*, saving text as audio, braille."],
   ["pads", "magnifier", "bindings"]),
 "nl": ("Lezen & schrijven", "Voorlezen, woordvoorstellen en dicteren, zonder internet.", [
   "**Voorlezen**: selecteer ergens tekst en gebruik je gebaar. Kies een stem per taal en de snelheid.",
   "**Woordvoorspelling** terwijl je typt in elk programma, gekozen met een gebaar of toets.",
   "**Dicteren**: praat, en de tekst wordt getypt waar je bent.",
   "Ook: spellinghulp, verwisselingen zoals *word / wordt*, tekst opslaan als geluid, braille."],
   ["pads", "magnifier", "bindings"])},
"test": {
 "en": ("Test", "Try gestures safely and see what Unhindered recognises.", [
   "While **Try freely** is on, nothing happens on your computer: only what would happen is shown.",
   "Every gesture lights up while it is seen, with a count when you repeat it.",
   "The list shows which of your bindings would act."], ["maps", "bindings"]),
 "nl": ("Testen", "Probeer gebaren veilig uit en zie wat Unhindered herkent.", [
   "Zolang **Vrij proberen** aan staat, gebeurt er niets op je computer: alleen wat er zou gebeuren wordt getoond.",
   "Elk gebaar licht op zolang het gezien wordt, met een teller als je het herhaalt.",
   "De lijst laat zien welke van je koppelingen iets zouden doen."], ["maps", "bindings"])},
"maps": {
 "en": ("Maps", "Where each gesture works for you, per head direction.", [
   "Each tile is a gesture: green where it works well, orange so-so, red where it fails. Grey: no data yet.",
   "**Train** records that gesture in a minute or two and makes its map.",
   "Record the **relaxed face** first: every map is measured against it.",
   "Maps belong to a **condition** (desk, couch, bed): each has its own training."], ["face-mouth", "training"]),
 "nl": ("Kaarten", "Waar elk gebaar voor jou werkt, per richting van je hoofd.", [
   "Elk vak is een gebaar: groen waar het goed werkt, oranje matig, rood waar het mislukt. Grijs: nog geen gegevens.",
   "**Trainen** neemt dat gebaar in een minuut of twee op en maakt de kaart.",
   "Neem eerst het **ontspannen gezicht** op: elke kaart wordt daaraan gemeten.",
   "Kaarten horen bij een **omstandigheid** (bureau, bank, bed): elk heeft een eigen training."],
   ["face-mouth", "training"])},
"training": {
 "en": ("Training", "Recordings that fit Unhindered to you. Numbers only, no pictures, kept on this computer.", [
   "**Face gestures** (a few minutes) teaches your face; afterwards the face model is fitted by itself.",
   "First you say how you sit (desk, couch, bed): recordings belong to that condition.",
   "The overview shows what is recorded per condition. A recording can be set aside or removed."],
   ["maps", "face-mouth"]),
 "nl": ("Training", "Opnames die Unhindered op jou afstemmen. Alleen getallen, geen beelden, bewaard op deze "
        "computer.", [
   "**Gezichtsgebaren** (een paar minuten) leert je gezicht; daarna wordt het gezichtsmodel vanzelf afgestemd.",
   "Eerst zeg je hoe je zit (bureau, bank, bed): opnames horen bij die omstandigheid.",
   "Het overzicht laat per omstandigheid zien wat er opgenomen is. Een opname kun je opzij zetten of verwijderen."],
   ["maps", "face-mouth"])},
"profiles": {
 "en": ("Profiles", "A profile holds your settings and bindings, for example one for the desktop and one per game.",
        [
   "Switch profiles at the top of the window, or with a binding. Changes are saved at once.",
   "**Save as…** copies the current one under a new name.",
   "**Per program**: Unhindered switches by itself when that program is in front.",
   "Export and import share a profile; imported commands that start programs come in switched off.",
   "A profile is about **what your gestures do**. A **condition** (top of the window) is about **where you sit**: the "
   "face training that is used. A profile can name its own condition, for example *Couch* for a game you play there."],
   ["bindings", "maps"]),
 "nl": ("Profielen", "Een profiel bewaart je instellingen en koppelingen, bijvoorbeeld één voor het bureaublad en één "
        "per spel.", [
   "Wissel van profiel bovenaan het venster, of met een koppeling. Wijzigingen worden meteen bewaard.",
   "**Opslaan als…** kopieert het huidige onder een nieuwe naam.",
   "**Per programma**: Unhindered wisselt vanzelf als dat programma vooraan staat.",
   "Exporteren en importeren delen een profiel; geïmporteerde opdrachten die programma's starten komen uitgezet "
   "binnen.",
   "Een profiel gaat over **wat je gebaren doen**. Een **omstandigheid** (bovenaan het venster) gaat over **waar je "
   "zit**: welke gezichtstraining gebruikt wordt. Een profiel kan een eigen omstandigheid hebben, bijvoorbeeld *Bank* "
   "voor een spel dat je daar speelt."], ["bindings", "maps"])},
"minigames": {
 "en": ("Minigames", "Small games for practising and testing. They are not meant to be polished games.", [
   "Play with your head, the mouse, keys or a controller.",
   "**Face masks** puts a mask on your face; it can go to your meeting camera too.",
   "While playing with your head, data (no pictures) can be recorded to improve the tracker."], ["training"]),
 "nl": ("Minigames", "Kleine spelletjes om te oefenen en te testen. Ze zijn niet bedoeld als afgewerkte spellen.", [
   "Speel met je hoofd, de muis, toetsen of een controller.",
   "**Gezichtsmaskers** zet een masker op je gezicht; dat kan ook naar je vergadercamera.",
   "Terwijl je met je hoofd speelt, kunnen gegevens (geen beelden) bewaard worden om de volger te verbeteren."],
   ["training"])},
"features": {
 "en": ("Features", "What you can do with your body, and which parts of Unhindered are on.", [
   "Say what you can do (turn your head, use your hands, speak …): parts that need what you cannot do switch off.",
   "A part that is off leaves the menu and does nothing in the background.",
   "Switch any part on or off by hand; you can always change it here."], ["general"]),
 "nl": ("Functies", "Wat je met je lichaam kunt, en welke delen van Unhindered aan staan.", [
   "Zeg wat je kunt (je hoofd draaien, je handen gebruiken, praten …): delen die nodig hebben wat je niet kunt, gaan "
   "uit.",
   "Een deel dat uit staat verdwijnt uit het menu en doet niets op de achtergrond.",
   "Zet elk deel met de hand aan of uit; je kunt het hier altijd veranderen."], ["general"])},
"general": {
 "en": ("General", "Settings for the whole app, the same in every profile.", [
   "**Camera** (and more cameras), language, light or dark look, text size and letters.",
   "**What this computer can run**: a check with advice; **Use this advice** sets it.",
   "**Start with the computer**, break reminders, where messages appear.",
   "**Make a report…** for a problem (nothing is sent), backups and **Start fresh**."], ["features", "profiles"]),
 "nl": ("Algemeen", "Instellingen voor de hele app, hetzelfde in elk profiel.", [
   "**Camera** (en meer camera's), taal, licht of donker, tekstgrootte en letters.",
   "**Wat deze computer kan draaien**: een test met advies; **Dit advies gebruiken** stelt het in.",
   "**Starten met de computer**, pauzeherinneringen, waar meldingen verschijnen.",
   "**Rapport maken…** bij een probleem (er wordt niets verstuurd), back-ups en **Opnieuw beginnen**."],
   ["features", "profiles"])},
"charity": {
 "en": ("Charity", "Unhindered is free, offline and has no ads. This is how you can help.", [
   "**Donate**: money goes into test hardware and the time to build it.",
   "**Give feedback**: write what works, what doesn't and what you miss.",
   "**Share a training recording**: numbers only, no pictures; you send the file yourself. It is studied with AI tools such as Claude Code (training off, kept 30 days by default).",
   "**Old hardware**: wiped, used for testing, then donated. Never sold without your permission."], ["training"]),
 "nl": ("Goed doel", "Unhindered is gratis, werkt zonder internet en heeft geen reclame. Zo kun je helpen.", [
   "**Doneren**: het geld gaat naar testapparatuur en de tijd om het te bouwen.",
   "**Feedback geven**: schrijf wat werkt, wat niet en wat je mist.",
   "**Een trainingsopname delen**: alleen getallen, geen beelden; je stuurt het bestand zelf. Het wordt bestudeerd met AI-hulpmiddelen zoals Claude Code (trainen uit, standaard 30 dagen bewaard).",
   "**Oude apparatuur**: gewist, gebruikt om te testen, daarna geschonken. Nooit verkocht zonder jouw toestemming."],
   ["training"])},
}

MENU = (("", ("live", "bindings")), ("Input", ("camerapad", "face-mouth", "head", "markers", "voice")),
        ("Output", ("controller", "pads", "macros", "mouse", "reading", "magnifier")),
        ("Test & train", ("maps", "test", "training")), ("", ("profiles", "minigames", "features", "general",
                                                             "charity")))
WORDS = {
 "en": {"Input": "Input", "Output": "Output", "Test & train": "Test & train", "see": "See also", "glance": "The page at a glance", "numbers": "The numbers match the parts below; click one to go there.", "tips": "Good to know", "welcome": "Unhindered lets you use the computer with your head, your face, your voice, your hands or a switch. This help explains every page of the app: open it from the menu, or press F1 on any page to read about that page.", "picture":
        "The %s page", "title": "Help", "start": "Getting started", "pages": "All pages", "keys": "Keys",
        "top": "The top of the window", "toplist": [
   "**Start / Stop**: the camera on or off. The coloured label before it says what is going on (tracking ON / OFF, "
   "starting, camera disconnected).",
   "**On/Off (End)**: what your gestures do, on or off; the camera keeps running, so a gesture can switch it on "
   "again.",
   "**Recenter**: where your head points now becomes the middle of the screen. Use it when the pointer has drifted "
   "to one side, or after you moved in your chair: look straight at the middle of the screen, then press it (or bind "
   "the action *Recenter (head now = centre)* to a gesture, so you never need the mouse for it). Each side then gets half of your "
   "calibrated range. **Calibrate…** measures that range: how far your head turns each way (Head & eyes page).",
   "**Profile**: a set of bindings and settings, one per use: one for the desktop, one per game, one for typing. "
   "Switch here, with a binding, or let Unhindered switch per program (Profiles page). Changes are saved in the "
   "profile shown, at once; **Save as…** copies it under a new name.",
   "**Condition**: where and how you sit, such as *Desk*, *Couch* or *Bed*. Light, distance and the camera's angle "
   "change how your face looks, so each condition has its own face training (recorded on the Maps and Training "
   "pages). Pick the one you are in now; *(shared)* uses training from everywhere. A profile can name its own.",
   "**Light mode / Dark mode**, **Hide** (to the panel; tracking goes on) and **Quit**."],
        "steps": ["**Calibrate** (Head & eyes): look at a few marks with your head.",
                  "**Add bindings**: what each gesture, sound or key does.",
                  "**Try them** on the Test page, then switch tracking on with **On/Off (End)**."],
        "keylist": ["**F1** this help", "**Ctrl+F** search the settings", "**F6** between the menu and the page",
                    "**Ctrl+Page Down / Up** next / previous page", "**End** tracking on / off",
                    "**Ctrl+Q** quit"]},
 "nl": {"Input": "Invoer", "Output": "Uitvoer", "Test & train": "Testen & trainen", "see": "Zie ook", "glance": "De pagina in één oogopslag", "numbers": "De nummers horen bij de onderdelen hieronder; klik erop om erheen te gaan.", "tips": "Goed om te weten", "welcome": "Met Unhindered gebruik je de computer met je hoofd, je gezicht, je stem, je handen of een schakelaar. Deze help legt elke pagina van de app uit: open hem vanuit het menu, of druk F1 op een pagina om over die pagina te lezen.", "picture":
        "De pagina %s", "title": "Help", "start": "Beginnen", "pages": "Alle pagina's", "keys": "Toetsen",
        "top": "Bovenaan het venster", "toplist": [
   "**Start / Stop**: de camera aan of uit. Het gekleurde label ervoor zegt wat er gebeurt (volgen AAN / UIT, "
   "bezig met starten, camera losgekoppeld).",
   "**Aan/Uit (End)**: wat je gebaren doen, aan of uit; de camera blijft lopen, zodat een gebaar het weer aan kan "
   "zetten.",
   "**Hercentreren**: waar je hoofd nu naar wijst wordt het midden van het scherm. Gebruik het als de aanwijzer naar "
   "één kant is afgedreven, of nadat je anders bent gaan zitten: kijk recht naar het midden van het scherm en druk "
   "erop (of koppel de actie *Hercentreren (hoofd nu = midden)* aan een gebaar, dan heb je er nooit de muis voor nodig). Elke kant krijgt "
   "dan de helft van je gekalibreerde bereik. **Kalibreren…** meet dat bereik: hoe ver je hoofd elke kant op draait "
   "(pagina Hoofd & ogen).",
   "**Profiel**: een set koppelingen en instellingen, één per gebruik: één voor het bureaublad, één per spel, één om "
   "te typen. Wissel hier, met een koppeling, of laat Unhindered per programma wisselen (pagina Profielen). "
   "Wijzigingen worden meteen bewaard in het getoonde profiel; **Opslaan als…** kopieert het onder een nieuwe naam.",
   "**Omstandigheid**: waar en hoe je zit, zoals *Bureau*, *Bank* of *Bed*. Licht, afstand en de hoek van de camera "
   "veranderen hoe je gezicht eruitziet, dus elke omstandigheid heeft een eigen gezichtstraining (opgenomen op de "
   "pagina's Kaarten en Training). Kies die waarin je nu zit; *(gedeeld)* gebruikt training van overal. Een profiel "
   "kan een eigen omstandigheid hebben.",
   "**Lichte modus / Donkere modus**, **Verbergen** (naar het paneel; het volgen gaat door) en **Afsluiten**."],
        "steps": ["**Kalibreer** (Hoofd & ogen): kijk met je hoofd naar een paar tekens.",
                  "**Voeg koppelingen toe**: wat elk gebaar, geluid of elke toets doet.",
                  "**Probeer ze** op de pagina Testen, en zet het volgen aan met **Aan/Uit (End)**."],
        "keylist": ["**F1** deze help", "**Ctrl+F** zoek in de instellingen", "**F6** tussen het menu en de pagina",
                    "**Ctrl+Page Down / Up** volgende / vorige pagina", "**End** volgen aan / uit",
                    "**Ctrl+Q** afsluiten"]},
}


# page file -> {language: [paragraphs]}: what the page is for, when you need it, how it is laid out
INTRO = {
"live": {
 "en": ["The Live page is where you start. It shows what the camera sees, with the points Unhindered finds on your "
        "face, and next to it what is happening right now: which way your head points and which gestures are "
        "recognised.",
        "Until everything is set up, a card on this page lists what is still to do, in order. Each item has a button "
        "that takes you there. Once you are set up, this page is mainly for checking that the camera sees you well."],
 "nl": ["Op de pagina Live begin je. Je ziet wat de camera ziet, met de punten die Unhindered op je gezicht vindt, en "
        "daarnaast wat er nu gebeurt: waar je hoofd naartoe wijst en welke gebaren herkend worden.",
        "Zolang nog niet alles is ingesteld, staat hier een kaart met wat er nog moet, op volgorde. Elk punt heeft een "
        "knop die je erheen brengt. Is alles ingesteld, dan gebruik je deze pagina vooral om te zien of de camera je "
        "goed ziet."]},
"bindings": {
 "en": ["A binding connects something you do to something that happens: raise your eyebrows twice and the "
        "magnifier opens, say \"click\" and the mouse clicks. Everything Unhindered does for you is a binding, so "
        "this is the most important page.",
        "Each row is one binding. Read it from left to right: when you do this, Unhindered does that, in these modes. "
        "To add one, press Add a binding, do the gesture (or say the word, or press the key) while Record listens, "
        "and choose what it should do."],
 "nl": ["Een koppeling verbindt iets wat jij doet met iets wat er gebeurt: twee keer je wenkbrauwen optrekken en het "
        "vergrootglas gaat open, \"klik\" zeggen en de muis klikt. Alles wat Unhindered voor je doet is een koppeling, "
        "dus dit is de belangrijkste pagina.",
        "Elke regel is één koppeling. Lees hem van links naar rechts: als je dit doet, doet Unhindered dat, in deze "
        "standen. Om er een toe te voegen druk je op Koppeling toevoegen, doe je het gebaar (of zeg je het woord, of "
        "druk je de toets) terwijl Opnemen luistert, en kies je wat het moet doen."]},
"head": {
 "en": ["Unhindered needs to know how far you can turn your head, and where the middle is. That is the calibration: "
        "you look at a few marks with your head, as far as is comfortable. A small range is fine; Unhindered scales "
        "it to the whole screen.",
        "Below the calibration you set how head movement is read: how much a tilt or a nod must be before it "
        "counts, and how steady the pointer should be. Calibrations are kept per camera, so switching cameras does "
        "not undo your work."],
 "nl": ["Unhindered moet weten hoe ver je je hoofd kunt draaien en waar het midden is. Dat is de kalibratie: je kijkt "
        "met je hoofd naar een paar tekens, zo ver als prettig is. Een klein bereik is prima; Unhindered rekt het op "
        "tot het hele scherm.",
        "Onder de kalibratie stel je in hoe hoofdbewegingen gelezen worden: hoe groot een kanteling of knik moet zijn "
        "voordat hij telt, en hoe rustig de aanwijzer moet zijn. Kalibraties worden per camera bewaard, dus van "
        "camera wisselen maakt je werk niet ongedaan."]},
"face-mouth": {
 "en": ["Face gestures are things like raising your eyebrows, a kiss, a smile or a wink. Every face is different, so "
        "Unhindered reads them best after it has seen yours: record your face once on the Training page and fit it "
        "here.",
        "For each gesture a bar shows how strongly it is seen right now. The red dot on the bar is where it starts to "
        "count, the orange dot where it lets go; drag them if a gesture fires too easily or too hard. Rules decide "
        "which gesture wins when two show at once."],
 "nl": ["Gezichtsgebaren zijn dingen als je wenkbrauwen optrekken, een kus, een glimlach of een knipoog. Elk gezicht "
        "is anders, dus Unhindered leest ze het best nadat het het jouwe gezien heeft: neem je gezicht één keer op "
        "op de pagina Training en stem het hier af.",
        "Per gebaar laat een balk zien hoe sterk het nu gezien wordt. De rode stip op de balk is waar het begint te "
        "tellen, de oranje stip waar het loslaat; sleep ze als een gebaar te makkelijk of te moeilijk afgaat. Regels "
        "bepalen welk gebaar wint als twee tegelijk te zien zijn."]},
"camerapad": {
 "en": ["The camera mouse moves the pointer the way a touchpad does: only while you hold a gesture, and only as far "
        "as you move. With your hand, a pinch picks up the pointer. With your face, a held gesture such as a kiss "
        "lets your head move it, and letting go leaves it where it is.",
        "It is switched on by a binding with the action Move the pointer. On this page you set its speed, how many "
        "hands to look for and where in the picture they count. You can make several camera mice, for example a fast "
        "one and a precise one for small buttons."],
 "nl": ["De cameramuis beweegt de aanwijzer zoals een touchpad dat doet: alleen zolang je een gebaar vasthoudt, en "
        "alleen zo ver als je beweegt. Met je hand pak je de aanwijzer met een kneepje. Met je gezicht laat een "
        "vastgehouden gebaar, zoals een kus, je hoofd hem bewegen; loslaten laat hem staan waar hij is.",
        "Je zet hem aan met een koppeling met de actie Aanwijzer bewegen. Op deze pagina stel je de snelheid in, naar "
        "hoeveel handen gekeken wordt en waar in het beeld ze tellen. Je kunt meerdere cameramuizen maken, "
        "bijvoorbeeld een snelle en een precieze voor kleine knoppen."]},
"markers": {
 "en": ["Printed markers are square paper tags with a pattern the camera recognises. Each of the ten markers is an "
        "input of its own: showing it, turning it or tilting it can trigger a binding, and one can even move the "
        "pointer. They are useful for someone who can hold or move an object but not make face gestures.",
        "Print the sheet from this page, cut the markers out and hold one up to the camera. The page shows what is "
        "seen right now."],
 "nl": ["Geprinte markers zijn vierkante papiertjes met een patroon dat de camera herkent. Elk van de tien markers is "
        "een eigen invoer: hem laten zien, draaien of kantelen kan een koppeling starten, en er kan er zelfs een de "
        "aanwijzer mee bewegen. Handig voor wie een voorwerp kan vasthouden of bewegen, maar geen gezichtsgebaren "
        "kan maken.",
        "Print het vel vanaf deze pagina, knip de markers uit en houd er een voor de camera. De pagina laat zien wat "
        "er nu gezien wordt."]},
"voice": {
 "en": ["Voice commands let a word or a sound trigger a binding. They work in any language and with any sound, even "
        "a click of the tongue, because you teach them yourself: you record each command five times. Only numbers "
        "describing the sound are kept, never the audio, and nothing leaves the computer.",
        "First switch voice on and choose your microphone, then add your commands. Each command can then be used in "
        "a binding, like a gesture."],
 "nl": ["Met spraakopdrachten laat je een woord of geluid een koppeling starten. Ze werken in elke taal en met elk "
        "geluid, zelfs een klik met je tong, omdat je ze zelf aanleert: je neemt elke opdracht vijf keer op. Alleen "
        "getallen die het geluid beschrijven worden bewaard, nooit het geluid zelf, en er gaat niets van de computer "
        "af.",
        "Zet eerst spraak aan en kies je microfoon, voeg dan je opdrachten toe. Elke opdracht kun je daarna in een "
        "koppeling gebruiken, net als een gebaar."]},
"macros": {
 "en": ["A macro is a list of steps that run one after another: press keys, type text, click, wait, read aloud, or "
        "start another macro. Use one when a single gesture should do several things, such as copying a word, "
        "switching windows and pasting it.",
        "Make a macro here, then bind it like any other action. A macro can repeat a number of times or until it is "
        "stopped; starting it again stops it."],
 "nl": ["Een macro is een lijst stappen die na elkaar lopen: toetsen drukken, tekst typen, klikken, wachten, voorlezen "
        "of een andere macro starten. Gebruik er een als één gebaar meerdere dingen moet doen, zoals een woord "
        "kopiëren, van venster wisselen en het plakken.",
        "Maak hier een macro en koppel hem daarna zoals elke andere actie. Een macro kan een aantal keer herhalen of "
        "tot hij gestopt wordt; hem opnieuw starten stopt hem."]},
"pads": {
 "en": ["A pad is a grid that appears on the screen: a keyboard, a set of numbers, phrases to say aloud, programs to "
        "start. Your head points at a cell and a gesture picks what is in it, so you can type or talk without your "
        "hands. With switch scanning, the rows light up in turn and one switch is enough; or choose gestures, keys "
        "or words of your own to step through the rows and columns.",
        "The Talk boards (Praten in Dutch) have a picture in every cell, from the Mulberry symbol set, and fill the "
        "screen. A cell can lead to another board, such as feelings or food; it opens full screen too.",
        "Choose a pad at the top of the page to change it: its size, where it shows, how cells are picked, and what "
        "each cell does. A binding with the action Open/close a pad brings it up."],
 "nl": ["Een pad is een raster dat op het scherm verschijnt: een toetsenbord, cijfers, zinnen om uit te spreken, "
        "programma's om te starten. Je hoofd wijst een vak aan en een gebaar kiest wat erin staat, zodat je zonder "
        "handen kunt typen of praten. Met scannen lichten de rijen om de beurt op en is één schakelaar genoeg; of kies "
        "eigen gebaren, toetsen of woorden om door de rijen en kolommen te stappen.",
        "De Praten-borden hebben in elk vak een plaatje, uit de symbolenset Mulberry, en vullen het scherm. Een vak "
        "kan naar een ander bord leiden, zoals gevoel of eten; dat opent ook schermvullend.",
        "Kies bovenaan een pad om het te veranderen: de grootte, waar het verschijnt, hoe vakken gekozen worden en "
        "wat elk vak doet. Een koppeling met de actie Pad openen/sluiten laat het verschijnen."]},
"mouse": {
 "en": ["The mode decides what your head does with the pointer. Gestures only leaves the pointer alone, the advised "
        "start: nothing moves until you choose to. Desktop points the pointer where your head points. Mouse-like "
        "moves it the way a mouse does. Games acts like a joystick: the further you turn, the faster it goes.",
        "Pick the mode at the top, then tune how the pointer moves in it: speed, steadiness, dead zone and the curve. "
        "Each mode keeps its own settings."],
 "nl": ["De stand bepaalt wat je hoofd met de aanwijzer doet. Alleen gebaren laat de aanwijzer met rust, het "
        "aangeraden begin: er beweegt niets tot je dat kiest. Bureaublad zet de aanwijzer waar je hoofd naartoe "
        "wijst. Als een muis beweegt hem zoals een muis. Spelletjes werkt als een joystick: hoe verder je draait, hoe "
        "sneller.",
        "Kies bovenaan de stand en stel daarna in hoe de aanwijzer erin beweegt: snelheid, rust, dode zone en de "
        "curve. Elke stand bewaart zijn eigen instellingen."]},
"controller": {
 "en": ["Unhindered can act as an Xbox controller, so games that do not work well with a mouse can be played with "
        "your head and gestures. Games see an ordinary controller.",
        "The picture shows the controller: click a button or stick to choose the gesture that presses it. Your head "
        "can also be one of the sticks, set at the top of the page."],
 "nl": ["Unhindered kan zich gedragen als een Xbox-controller, zodat je spellen die niet goed met een muis werken "
        "met je hoofd en gebaren kunt spelen. Spellen zien een gewone controller.",
        "De afbeelding toont de controller: klik op een knop of stick om het gebaar te kiezen dat hem indrukt. Je "
        "hoofd kan ook een van de sticks zijn; dat stel je bovenaan de pagina in."]},
"magnifier": {
 "en": ["Visual aids help with seeing the screen. The system's magnifier enlarges part of the screen and follows the "
        "pointer. The reading ruler is a band that follows your line of text and can darken the rest, which helps "
        "you keep your place.",
        "Each can be switched on here or with a binding, so you can bring it up and put it away with a gesture."],
 "nl": ["Visuele hulp helpt je het scherm te zien. Het vergrootglas van het systeem vergroot een deel van het scherm "
        "en volgt de aanwijzer. De leesliniaal is een balk die je tekstregel volgt en de rest donkerder kan maken, "
        "zodat je je plek houdt.",
        "Je zet ze hier aan of met een koppeling, zodat je ze met een gebaar tevoorschijn haalt en weer opbergt."]},
"reading": {
 "en": ["Reading and writing support, without internet. Unhindered can read selected text aloud in a natural voice, "
        "suggest words while you type in any program, and write down what you say (dictation).",
        "Choose the voices first, then try them in the Try it card. Each feature has a button to add a binding for "
        "it, so it is one gesture away."],
 "nl": ["Hulp bij lezen en schrijven, zonder internet. Unhindered kan geselecteerde tekst voorlezen met een natuurlijke "
        "stem, woorden voorstellen terwijl je in elk programma typt, en opschrijven wat je zegt (dicteren).",
        "Kies eerst de stemmen en probeer ze op de kaart Probeer het. Elk onderdeel heeft een knop om er een "
        "koppeling voor te maken, zodat het één gebaar verwijderd is."]},
"test": {
 "en": ["Try your gestures here without anything happening on the computer: while this page is open, bindings are "
        "paused (unless you untick Try freely). Each gesture lights up when it is recognised, and the page says what "
        "the bindings would have done.",
        "Use it to find out which gestures work well for you before you bind them."],
 "nl": ["Probeer hier je gebaren zonder dat er iets op de computer gebeurt: zolang deze pagina open is, staan de "
        "koppelingen stil (tenzij je Vrij proberen uitvinkt). Elk gebaar licht op als het herkend wordt, en de pagina "
        "zegt wat de koppelingen gedaan zouden hebben.",
        "Gebruik het om uit te vinden welke gebaren goed voor je werken, voordat je ze koppelt."]},
"maps": {
 "en": ["A gesture may work well looking straight ahead and badly with your head turned. The maps show this for "
        "every gesture: one tile per gesture, coloured by head direction, from green (works) to red (fails).",
        "To make a map, train the gesture: it takes a minute or two. Record the relaxed face first, since every map "
        "is measured against it. Maps belong to the condition chosen at the top: where and how you sit."],
 "nl": ["Een gebaar kan goed werken als je recht vooruit kijkt en slecht met je hoofd gedraaid. De kaarten laten dat "
        "voor elk gebaar zien: een vak per gebaar, gekleurd per richting van je hoofd, van groen (werkt) tot rood "
        "(mislukt).",
        "Om een kaart te maken train je het gebaar: dat duurt een minuut of twee. Neem eerst het ontspannen gezicht "
        "op, want elke kaart wordt daaraan gemeten. Kaarten horen bij de omstandigheid die bovenaan gekozen is: waar "
        "en hoe je zit."]},
"training": {
 "en": ["Training recordings teach Unhindered how your face looks and moves. You follow instructions on the screen "
        "for a few minutes; only numbers are kept (the points on your face), never pictures, and they stay on this "
        "computer.",
        "Start with Face gestures: after it, the face model is fitted by itself and gestures are recognised much "
        "better. The other recordings improve particular cases, such as gestures with your head turned."],
 "nl": ["Trainingsopnames leren Unhindered hoe jouw gezicht eruitziet en beweegt. Je volgt een paar minuten de "
        "aanwijzingen op het scherm; alleen getallen worden bewaard (de punten op je gezicht), nooit beelden, en ze "
        "blijven op deze computer.",
        "Begin met Gezichtsgebaren: daarna wordt het gezichtsmodel vanzelf afgestemd en worden gebaren veel beter "
        "herkend. De andere opnames verbeteren bepaalde gevallen, zoals gebaren met je hoofd gedraaid."]},
"profiles": {
 "en": ["A profile is a complete set of bindings and settings. Make one for each way you use the computer: the "
        "desktop, typing, each game. Switching profiles changes what all your gestures do at once.",
        "Switch at the top of the window or with a binding, or let Unhindered switch by itself when a program comes "
        "to the front. Changes are saved in the profile shown straight away."],
 "nl": ["Een profiel is een complete set koppelingen en instellingen. Maak er een voor elke manier waarop je de "
        "computer gebruikt: het bureaublad, typen, elk spel. Van profiel wisselen verandert in één keer wat al je "
        "gebaren doen.",
        "Wissel bovenaan het venster of met een koppeling, of laat Unhindered vanzelf wisselen als een programma naar "
        "voren komt. Wijzigingen worden meteen in het getoonde profiel bewaard."]},
"minigames": {
 "en": ["Small games to practise with and to try how well Unhindered follows you. They are made for that, not to be "
        "polished games.",
        "Play with your head, the mouse, keys or a controller. While you play with your head, Unhindered can record "
        "numbers (no pictures) that help improve the tracker."],
 "nl": ["Kleine spelletjes om mee te oefenen en om te proberen hoe goed Unhindered je volgt. Ze zijn daarvoor "
        "gemaakt, niet als afgewerkte spellen.",
        "Speel met je hoofd, de muis, toetsen of een controller. Terwijl je met je hoofd speelt, kan Unhindered "
        "getallen opnemen (geen beelden) die helpen de volger te verbeteren."]},
"features": {
 "en": ["Not everybody can do everything, and not everybody needs everything. Here you say what you can do with your "
        "body, and Unhindered switches on what makes sense: no hand gestures without hands, no voice without speech.",
        "You can always switch a part on or off yourself. Pages of parts that are off leave the menu, which keeps the "
        "app simpler."],
 "nl": ["Niet iedereen kan alles, en niet iedereen heeft alles nodig. Hier geef je aan wat je met je lichaam kunt, en "
        "Unhindered zet aan wat zinvol is: geen handgebaren zonder handen, geen spraak zonder spreken.",
        "Je kunt een onderdeel altijd zelf aan of uit zetten. Pagina's van onderdelen die uit staan verdwijnen uit het "
        "menu, zodat de app eenvoudiger blijft."]},
"general": {
 "en": ["Settings for the whole app, the same in every profile: the camera, the language, how the app looks, "
        "starting with the computer, and what to do when something goes wrong.",
        "If something does not work, Make a report gives a text to send with your question: you read it first, and "
        "nothing is sent by the app itself."],
 "nl": ["Instellingen voor de hele app, hetzelfde in elk profiel: de camera, de taal, hoe de app eruitziet, starten "
        "met de computer, en wat je doet als er iets misgaat.",
        "Werkt er iets niet, dan geeft Rapport maken een tekst om met je vraag mee te sturen: je leest hem eerst, en "
        "de app verstuurt zelf niets."]},
"charity": {
 "en": ["Unhindered is free, works without internet and has no ads. It is built so that anyone who needs it can "
        "use it, whatever they can afford.",
        "If you would like to help, this page shows how: share a training recording, report a problem, help with the "
        "code or a translation, donate, or give old hardware for testing."],
 "nl": ["Unhindered is gratis, werkt zonder internet en heeft geen reclame. Het is gemaakt zodat iedereen die het "
        "nodig heeft het kan gebruiken, wat hij ook kan betalen.",
        "Wil je helpen, dan staat hier hoe: een trainingsopname delen, een probleem melden, helpen met de code of een "
        "vertaling, doneren, of oude apparatuur geven om mee te testen."]},
}


STYLE = ("<style>h1 { font-size: x-large; } h2 { font-size: large; margin-top: 22px; } p { margin-bottom: 8px; } "
         "td { padding: 5px 10px 5px 0; vertical-align: top; } li { margin-bottom: 4px; }</style>")


def inline(text):
    """Plain words for the page: HTML-escaped, *x* in italics, the old **bold** marks dropped (only headings stand
    out)."""
    text = html.escape(text.replace("**", ""), quote=False)
    return re.sub(r"\*([^*]+)\*", r"<i>\1</i>", text)


def pairs(items):
    """[(name, text)] as a two-column table (aligned, no bold)."""
    rows = "".join('<tr><td width="34%%">%s</td><td>%s</td></tr>' % (inline(a), inline(b)) for a, b in items)
    return '<table width="100%%" cellspacing="0">%s</table>' % rows


def split(item):
    """"**Name**: what it does" (or "**Name** what it does") -> (name, what it does)."""
    m = re.match(r"\*\*(.+?)\*\*:?\s*(.*)", item, re.S)
    return (m.group(1), m.group(2)) if m else ("", item)


def cards(name, lang):
    """The page's cards, numbered as on its map (listed by tools/make_help_shots.py from the running app:
    unhindered/help/settings/<language>/<page>.json)."""
    f = OUT / "settings" / lang / (name + ".json")
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def page(name, lang):
    """A help page: title, introduction, a map of the page with its parts numbered, each part (its picture, what it
    is for, its settings in a table), tips, related pages."""
    title, purpose, points, related = PAGES[name][lang]
    w = WORDS[lang]
    shots = "../shots/%s/dark/%s" % (lang, name)
    out = ["<html><head><meta charset=\"utf-8\">", STYLE, "</head><body>", "<h1>%s</h1>" % inline(title)]
    out += ["<p>%s</p>" % inline(p) for p in INTRO[name][lang]]
    parts = cards(name, lang)
    out.append("<h2>%s</h2>" % w["glance"])
    listed = "".join('<li><a href="#part%d">%s</a></li>' % (c["shot"], inline(c["card"])) for c in parts)
    out.append('<table cellspacing="0"><tr><td><img src="%s.png" alt="%s"></td><td>%s%s</td></tr></table>'
               % (shots, inline(w["picture"] % title), "<p>%s</p>" % w["numbers"] if parts else "",
                  "<ol>%s</ol>" % listed if parts else ""))
    for c in parts:
        out.append('<h2><a name="part%d"></a>%d. %s</h2>' % (c["shot"], c["shot"], inline(c["card"])))
        if c["about"]:
            out.append("<p>%s</p>" % inline(c["about"]))
        out.append('<p><img src="%s-%d.png" alt="%s"></p>' % (shots, c["shot"], inline(c["card"])))
        items = [(a.rstrip(":"), b[:1].upper() + b[1:]) for a, b in c["items"]]
        if items:
            out.append(pairs(items) + "<br>")
    out.append("<h2>%s</h2>" % w["tips"])
    out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % inline(p) for p in points))
    out.append("<p>%s: %s</p>" % (w["see"], " · ".join('<a href="%s.html">%s</a>' % (r, inline(PAGES[r][lang][0]))
                                                    for r in related)))
    out.append('<p><a href="index.html">%s</a></p></body></html>' % w["pages"])
    return "\n".join(out) + "\n"


def index(lang):
    """The overview: the pages first, as the app's menu shows them (sections; A to Z inside a section by the shown
    name, as the menu sorts), then the top of the window, getting started and the keys."""
    from unhindered.ui.choices import az
    w = WORDS[lang]
    out = ["<html><head><meta charset=\"utf-8\">", STYLE, "</head><body>", "<h1>%s</h1>" % w["title"],
           "<p>%s</p>" % w["welcome"], "<h2>%s</h2>" % w["start"],
           "<ol>%s</ol>" % "".join("<li>%s</li>" % inline(x) for x in w["steps"]), "<h2>%s</h2>" % w["pages"]]
    for section, names in MENU:
        if section:
            names = sorted(names, key=lambda n: az(PAGES[n][lang][0]))
            out.append("<h3>%s</h3>" % w[section])
        rows = "".join('<tr><td width="34%%"><a href="%s.html">%s</a></td><td>%s</td></tr>'
                       % (n, inline(PAGES[n][lang][0]), inline(PAGES[n][lang][1])) for n in names)
        out.append('<table width="100%%" cellspacing="0">%s</table>' % rows)
    out += ["<h2>%s</h2>" % w["top"], pairs([split(t) for t in w["toplist"]])]
    out += ["<h2>%s</h2>" % w["keys"], pairs([split(k) for k in w["keylist"]]), "</body></html>"]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    for lang in ("en", "nl"):
        (OUT / lang).mkdir(parents=True, exist_ok=True)
        for old in (OUT / lang).glob("*.md"):
            old.unlink()
        for name in PAGES:
            (OUT / lang / (name + ".html")).write_text(page(name, lang), encoding="utf-8")
        (OUT / lang / "index.html").write_text(index(lang), encoding="utf-8")
    print(len(PAGES), "pages + index, en and nl")
