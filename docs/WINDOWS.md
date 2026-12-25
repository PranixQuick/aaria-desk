# Aaria Desk on Windows

Aaria Desk is a Pranix AI Labs product. It is built on Freefall
(github.com/walidboulanouar/freefall, MIT licence); the original licence is in
`LICENSE` and is installed with the app as `LICENSE.txt`.

## What you get

One installer file, `AariaDesk-windows-x64.msi`. It installs:

- the Aaria Desk Windows client and its "brain" (with its own Python inside, so
  nothing else needs installing);
- a Start menu entry called **Aaria Desk**;
- an entry in **Settings → Apps → Installed apps** called **Aaria Desk**,
  publisher **Pranix AI Labs**, so it can be removed like any other app.

It installs into `C:\Program Files\Aaria Desk`.

## Where to download it

Every pull request and every change to `main` builds the installer, installs it
on a clean Windows machine, checks it, and removes it again. The checked
installer is kept for 7 days:

1. Open the repository on GitHub, then **Actions → CI**.
2. Open the newest run with a green tick.
3. Scroll to **Artifacts** and download **AariaDesk-windows-x64-msi**.
4. Unzip it; inside is `AariaDesk-windows-x64.msi`.

## Install

1. Double-click `AariaDesk-windows-x64.msi`.
2. Windows may say the publisher is unknown (the installer is not code-signed
   yet). Choose **More info → Run anyway** only if you downloaded it from the
   PranixQuick/aaria-desk Actions page yourself.
3. Accept the licence, then **Install**. The last page says where it went.

## Start

Open the Start menu and choose **Aaria Desk**. A window opens, starts the brain
in a second (minimised) window, and asks: *What should Aaria Desk do?*

Today the Windows version is a preview: it plans each task and shows what it
would do, but does not click or type yet. Press **Esc twice** to stop a task.

## Speak instead of typing

At *What should Aaria Desk do?* just speak: Aaria Desk is already listening.
It waits until you stop talking, turns your words into text **on this
laptop**, shows "Task: ..." and runs it. To type instead, start typing: the
first key stops listening, and Enter runs the typed task. Telugu, Hindi
and English all work.

- The first time, it asks to download the on-device speech model (about
  250 MB, once, checked against its fingerprint). After that your voice never
  leaves the laptop.
- To fix the language instead of letting it detect, set `AARIA_LANGUAGE` to
  `te`, `hi` or `en` (Settings → System → About → Advanced system settings →
  Environment Variables).
- From a terminal: `freefall hear --language te` prints what it heard.

## Hands-free: "Hey Aaria"

Open **Aaria Desk (Hey Aaria)** from the Start menu (or set `AARIA_WAKE` to
`on`, same place as `AARIA_LANGUAGE`, and start Aaria Desk). It then listens
for **"Hey Aaria"**, plays a short beep, shows "Yes? Listening.", and takes
your task by voice. Say the task after the beep. It is off unless you turn it
on.

- The wake word runs on this laptop: the microphone is checked 80 ms at a
  time and nothing is kept or sent.
- Tested on voices it never trained on: it wakes for about 9 in 10 "Hey
  Aaria" in a quiet room and about 3 in 4 over fan or TV noise, with about one
  false wake every three hours.
- Close the Aaria Desk window to stop listening.
- To turn the beep off, set `AARIA_BEEP` to `off`.

### What Aaria hears while it waits

One line in the window shows that Aaria is listening and what it hears. It
changes every two seconds:

    Listening... microphone: OK; "Hey Aaria" now 0.31, best 0.74 (needs 0.84)

- **microphone** is the loudest moment of the last two seconds: `no sound`,
  `quiet`, `OK` or `loud`. A silent room reads `quiet`; while you speak it
  should read `OK`. `loud` means the sound is hitting the microphone's limit.
- **"Hey Aaria" now** is how close the last two seconds came to "Hey Aaria",
  from 0 to 1, and **best** is the closest since it started waiting. Aaria
  wakes when "now" reaches the number after "needs".
- A microphone that sends nothing at all for ten seconds turns the line into
  "microphone: no sound. Is it muted or switched off?".
- If Aaria half-hears "Hey Aaria" twice within ten seconds, and all of it is
  very quiet, it says so in plain words: "Your microphone is very quiet — move
  closer or raise the mic level in Windows Sound settings." (Settings >
  System > Sound > Input.) It says the same right after "Yes? Listening." when
  the "Hey Aaria" that woke it was too quiet for your task to be recorded. A
  silent room, or a television in the next room, is not told this.
- If the microphone stops sending sound altogether (unplugged, blocked, or the
  laptop woke from sleep), Aaria says "Your microphone sent no sound..." and
  starts listening again by itself.
- If the dots after "Listening" stop moving and the window's title starts
  with "Select", a click in the window has paused it: press Esc.

If it still does not wake, run this in a terminal, say "Hey Aaria" a few
times, and send what it prints. It lists every score above 0.05, how loud
the sound behind it was, and the microphone level in numbers (0 dB is the
loudest a microphone can send; speech is usually between -30 and -15):

    "C:\Program Files\Aaria Desk\brain\python\python.exe" -I -B -m freefall.cli hear --wake --scores

## Replies read aloud

Set `AARIA_SPEAK` to `on` and Aaria Desk reads its replies aloud with a voice
Windows already has, in your `AARIA_LANGUAGE` (Telugu, Hindi or English).
Nothing is sent anywhere and no key is needed. If the laptop has no voice for
that language, it says so once in text; add one in Settings > Time & language
> Language & region > the language > Language options > Text-to-speech.

## Guide mode: Aaria shows, you click

Set `AARIA_MODE` to `guide` and Aaria Desk only explains and points: it never
clicks or types. Ask "how do I collect a fee in EdProSys?" or "QuickScanZ lo
warranty ela chudali?" and it teaches one step at a time in your language,
pointing at each button on the screen, while you do the clicking. It never
asks for passwords, OTPs or card numbers; you type those yourself.

## Remove

**Settings → Apps → Installed apps → Aaria Desk → Uninstall.** This removes the
files, the Start menu entry and the PATH entry.

## Safety, now and next

- It never types passwords, card or bank numbers, or one-time codes, and never
  solves CAPTCHAs.
- Anything that sends, deletes or pays asks you first.
- **Never look:** while a password manager, a bank or payment page, a sign-in
  or one-time-code page, or a page that shows secret keys (Supabase API keys,
  Vercel environment variables, GitHub tokens, Doppler, `.env` files) is in
  front, Aaria Desk sends no picture of the screen at all and waits. It
  checks only the window's title and program name, on your laptop; the title
  is never sent. Add your own words with the `AARIA_NEVER_LOOK` setting,
  comma separated (for example `Tally, salary sheet`).
- Voice is turned into text on the laptop by default (above).

## Pranix tools: PRs and sites

Ask by voice or typing, in English, Telugu or Hindi:

- **"Which PRs are ready?"** / "మెర్జ్ కి రెడీ ఉన్న పీఆర్లు ఏవి" / "कौन से पीआर तैयार हैं": reads every open pull request in the Pranix repositories, which ones are all green (every check and Vercel passed, no conflicts) and why the others are not.
- **"Is InsureUPI up?"** / "InsureUPI పని చేస్తోందా": loads the live site and says if it answered.
- **"Merge the EdProSys PR"** / "merge PR 670" / "EdProSys PR మెర్జ్ చెయ్యి": Aaria checks that it is all green, reads its number and title back, and waits 30 seconds for **"yes, merge it"** ("అవును, మెర్జ్ చెయ్యి", "हाँ, मर्ज करो"). A bare "yes" does not count. It merges only the exact version it checked; if anything was pushed since, GitHub refuses and nothing changes.

Merging and private repositories need a GitHub key in the setting `AARIA_GITHUB_TOKEN` on this laptop (a fine-grained token with Pull requests: read and write, and Contents: read and write, for the Pranix repositories only). It is never stored in Aaria Desk.

## Password autofill on your spoken yes

On a sign-in page, say **"fill my password"** ("పాస్‌వర్డ్ ఫిల్ చెయ్యి",
"पासवर्ड भरो"). Aaria checks that a sign-in page is in front, asks you to
click into the email or username box, and waits 30 seconds for
**"yes, fill it"** ("అవును, ఫిల్ చెయ్యి", "हाँ, भरो"). A bare "yes" never
counts; "cancel" stops it.

Aaria then presses the keys that make your browser's own password manager
pick your saved sign-in (`{DOWN}{ENTER}` by default). Aaria never sees, hears,
stores or types the password, and the screen stays hidden from it on sign-in
pages (never-look). If another window comes in front before your yes,
nothing is pressed.

- Banking and payment pages are never filled: card numbers, bank details,
  UPI PINs and payments stay with you.
- Using Bitwarden or another password manager? Set `AARIA_AUTOFILL_KEYS` to
  its autofill shortcut, for example `^+l` (Ctrl+Shift+L). Only key codes are
  accepted, never text.
- Only you can ask for it, by typing or speaking; the AI model and other
  connected tools cannot.

## Telugu replies read aloud (a voice on this laptop)

Windows has no Telugu voice. To have Aaria read Telugu replies aloud, run once:

    "C:\Program Files\Aaria Desk\brain\python\python.exe" -I -B -m freefall.cli voice install te

It downloads, on request, the free Piper voice program (MIT; it includes
eSpeak NG, GPL-3.0, as its own files) and the Telugu voice "padmavathi"
(trained on AI4Bharat IndicVoices-R, CC-BY-4.0), about 85 MB, and checks
every file. Replies are then spoken on this laptop; the text is never sent
anywhere. Hindi uses the Microsoft Hindi voice from Windows Settings.
