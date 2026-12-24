# FieldScribe

**Offline voice-to-structured clinical record generator for first responders.**
Team RCB · Virtusa hackathon · Stage 2 working prototype

An EMT dictates on scene ("gave ecosprin 300 mg chewed at 10:42, RL 500 ml iv…"). FieldScribe transcribes it on the device, extracts every drug, dose, unit, route, time, procedure and vital, runs protocol safety checks, and lets the EMT confirm and sign. The record is appended to a hash-chained, Ed25519-signed audit ledger and exported as a FHIR R4 bundle and an ATMIST handover PDF, all with no network. When signal returns, the outbox syncs to the ED hub.

## Get it

| Device | Download | How |
|---|---|---|
| **Windows laptop** | [Source code (zip)](https://github.com/saisiddhanthks/FieldScribe/archive/refs/heads/main.zip) | Extract, run `Install FieldScribe.bat` |
| **Android phone** (10 or later) | [FieldScribe-Android.apk](https://saisiddhanthks.github.io/FieldScribe/FieldScribe-Android.apk) (25 MB) | Open the file and allow the install. On first launch it downloads the speech model once (150 MB, use Wi-Fi). After that it works offline |
| **iPhone / iPad** (iOS 18.6 or later) | [saisiddhanthks.github.io/FieldScribe](https://saisiddhanthks.github.io/FieldScribe/) | Open in **Safari** on Wi-Fi (about 200 MB), then **Share → Add to Home Screen**. After that it works offline |
| **Server** | this repository | `docker compose up --build` |

The phone apps are the whole FieldScribe, not a viewer: the same Python backend, database, ledger and speech model run **inside the phone**. An iPhone app file (.ipa) can only be installed when it is signed with a paid Apple Developer account, so iPhones use the home-screen app.

### What's new in v4.0

| | |
|---|---|
| **Dictation reaches the record** | Up to v3, most of what was *spoken* never became an entry: the recogniser wrote "Dye's up and 5mg" or "one forty over ninety" and the extractor dropped it or read 41/90. A new tokeniser (`backend/app/nlp/voicetext.py`) reads spoken numbers, clock times, spelled letters, units and routes, and matches medicines by sound. **Capture** shows every token and what it was taken as. |
| **No dose is dropped silently** | A dose with an unrecognised medicine is shown as "Not recognised" with suggestions, and the record cannot be signed until the crew names it or rejects it. |
| **A clinical speech model** | English dictation uses **MedASR** (Google, 105M parameters, 154 MB) with our own decoder that knows the drug list. Numbers it nearly heard differently are shown for checking. |
| **Noise filtering** | In a noisy scene the recording is read as it is, through a noise filter (**GTCRN**, for sirens and engines) and through voice isolation (**VoxLock**, for crowds), and the most certain reading is kept. |
| **Phone apps** | Android and iPhone, fully offline. |
| **Deployable** | The Docker image contains the speech models, so a server needs no downloads at run time. |
| **19 more medicines** | Oxytocin, lorazepam, phenytoin, labetalol, calcium gluconate, antivenom and others. |

**Measured on 24 dictations written after the rules were finished, read by voices not used in development (25 Dec 2026).** Score: drug, dose, unit, route, time and vital values that reached the record correctly, out of 133.

| Scene | v3.0 | v4.0 |
|---|---|---|
| Quiet | 40 (30%) | **122 (92%)** |
| Crowd, moderate (10 dB) | 41 (31%) | **108 (81%)** |
| Crowd, loud (5 dB) | 28 (21%) | **96 (72%)** |
| Siren and engine, loud (5 dB) | 43 (32%) | **100 (75%)** |
| Siren and engine, as loud as the voice (0 dB) | 43 (32%) | **95 (71%)** |
| Medicines lost without any sign, all scenes | 89 of 130 | **5 of 130** |
| Wrong medicine shown without a warning, all scenes | 0 | **0** |

Numbers can still be misheard: 3 of the 338 numbers v4.0 wrote down were wrong (one was a dose of 5 instead of 50, under the loudest siren), and only 1 of the 3 was flagged. The crew must read every dose and time before signing.

These are **computer-generated voices and noise**, not ambulance recordings. v3 was run with the same Whisper small weights but without its vocabulary prompt, so its real figure may be somewhat better. In loud noise about a quarter of the details are still missed: check every entry before signing.

### Added in v3.0

| | |
|---|---|
| **Triage that means something** | Every patient shows a level in words and colour (Critical, Serious, Stable), the reasons, and the NEWS2 score for adults. The crew's tag stands, but if the vitals look worse the page says so. A newly dictated triage now replaces the old one. Cut-offs need a doctor's review: `docs/doctor-review.md`. |
| **Syncing that works by itself** | Signed records send within seconds and after every dead zone, with no button. Each item is marked sent only when the hub returns a matching SHA-256 receipt. A hospital's change of destination comes back to the ambulance. **Sync & device** says exactly where records go. |
| **A real hospital hub** | `python hub_server.py` on the hospital's computer: its own encrypted store and a live patient board. Traffic is sealed with AES-256-GCM. |
| **One complete care timeline** | Drugs, procedures, vitals, history, triage, hospital, corrections and handover, all with full dates. Open pages update within about 2 seconds. |
| **A readable ledger** | Every block says what was done at that moment, taken from the signed contents. |
| **Dose tampering you can see** | Pick a signed dose and falsify it three ways. New check: editing only the patient record, and not the ledger, is caught too. |
| **Safety review without false repeats** | The box clears after signing, and the same drug, dose and time is recognised as already recorded. |
| **Who gave the medicine?** | Medicines from home, relatives or a clinic are separated from crew care. If it is unclear, signing stops until the EMT answers. |
| **Microphone** | The app window never needs the permission pop-up, falls back to another microphone, lets you choose one, and warns while recording if no sound arrives. |
| **Also** | Several mass-casualty incidents at once, bulk casualty reports, a QR any phone reads offline, shortcuts that survive Caps Lock and Hindi or Kannada layouts, "Transported" wording. |

**Measured on sentences written after the rules were finished (24 Dec 2026, synthetic):** home medicines kept out of crew care 12 of 20 (v2: 1 of 20), history-related dangers warned 14 of 16 (v2: 12 of 16), unneeded warnings 0 of 10 (v2: 1 of 10), crew's own doses kept 10 of 10. The "Did your crew give this?" question was added after that test to catch the rest. Not measured: real EMT speech.

---

## 0. Install as a desktop app (Windows 10/11, one click)

There are two editions (`edition.txt` says which; the source zip is Full). Both run the same app and keep every record signed, encrypted and offline-capable.

| | **FieldScribe Lite** | **FieldScribe Full** |
|---|---|---|
| For | older or 4–8 GB laptops, quick demos, slow internet | the complete experience |
| Speech (offline) | MedASR clinical English, noise filter, voice isolation (~235 MB) | the same, plus Whisper `small` (~480 MB) for the weaker Hindi and Kannada options |
| Copilot | Gemini online, built-in protocol engine offline | + **local AI (Ollama)** that works fully offline |
| ED hub | built-in hub | + PostgreSQL driver |
| Download / installed | ~0.35 GB / ~0.7 GB | ~3–7 GB / ~5–8 GB |
| Source code, tests, Docker | not included | included |

Upgrade any time: run the Full installer over Lite, and records, keys and PINs are kept. Lite options: `Install FieldScribe.bat -Speech small` adds Hindi and Kannada speech (480 MB), `-NoAI:$false` to add the local AI.

1. Extract `FieldScribe.zip` anywhere.
2. Double-click **`Install FieldScribe.bat`**.

The installer (`installer/install.ps1`) does everything, and it's safe to run again: it resumes, upgrades and never overwrites your records.

| Step | What it does |
|---|---|
| App | copies FieldScribe to `%LOCALAPPDATA%\Programs\FieldScribe`, keeping an existing setup's records, keys and models |
| Python | uses Python 3.11–3.13 if present, otherwise installs 3.11 for this user (no admin) |
| Packages | private environment with SQLCipher, faster-whisper and the PostgreSQL driver |
| Offline AI | installs **Ollama** and downloads a light Qwen 2.5 model: 1.5B (~1 GB) by default, 3B (~1.9 GB) at ≥15 GB RAM. 7B only with `-AIModel qwen2.5:7b` |
| Speech | MedASR, noise filter and voice isolation for English. Whisper `small` (≥6 GB RAM) or `base` for Hindi and Kannada; `-Speech large-v3-turbo` for a stronger one, `-Speech none` to skip |
| Map | Bengaluru roads for offline routing |
| Shortcuts | **FieldScribe** on the Desktop and Start menu, plus tablet mode and Uninstall |

It downloads about 1.5–2.5 GB the first time. After that, everything (records, speech, Copilot AI, map) works with no internet. Options: `Install FieldScribe.bat -NoAI`, `-NoMap`, `-Speech small`, `-AIModel qwen2.5:1.5b`.

The **FieldScribe** icon starts the backend with no console window, shows a start-up screen, and opens FieldScribe in its own app window (Edge or Chrome app mode). Closing the window stops it. **Uninstall FieldScribe** (Start menu) first copies records and the encryption key to `Documents\FieldScribe backup`.

### Offline Copilot (Ollama)

**Settings → Offline AI** shows the engine and memory, recommends a model, downloads it with a progress bar, and runs a test question. FieldScribe starts Ollama itself when it opens and keeps the model loaded (30 min) so replies are quick. Copilot uses Ollama's native chat API with an 8k context window, so the protocol tools and instructions aren't cut off, and it calls the same tools as Gemini: find protocol, check medication, log care (always held for the crew's confirmation), handover draft, audit check.

Provider order: Gemini when online → **local AI** in dead zones → the built-in protocol engine. Switch on *Always use the local AI* and patient details never leave the laptop for AI, even with signal. CPU speed varies: on a typical 8 GB laptop with the 1.5B model, expect replies in a few seconds; the 3B model words answers better and is a little slower. With no model at all, the built-in engine still answers complex, multi-part questions.

## 1. Run it (Windows, simplest)

You need **Python 3.10–3.12** ([python.org](https://www.python.org/downloads/), tick *Add Python to PATH*). Node is **not** needed because the dashboard is pre-built in `frontend/dist`.

1. Unzip `FieldScribe.zip` anywhere, e.g. `C:\Users\<you>\Desktop\FieldScribe`.
2. Double-click **`run_windows.bat`**.
   The first run creates `.venv` and installs dependencies (2–4 min). Later runs start in seconds.
3. Your browser opens **http://127.0.0.1:8000**. API docs: http://127.0.0.1:8000/docs

The demo data (9 synthetic Bengaluru incidents) seeds itself on first start.

### Manual steps (any OS)

```bash
cd FieldScribe
python -m venv .venv
# Windows:  .venv\Scripts\activate        macOS/Linux:  source .venv/bin/activate
pip install -r backend/requirements.txt          # includes SQLCipher encryption
pip install -r backend/requirements-asr.txt     # offline speech recognition
pip install -r backend/requirements-hub.txt     # optional: PostgreSQL hub driver
python run.py
```

macOS/Linux shortcut: `./run_mac_linux.sh`

### Offline voice

Typing works out of the box. For voice:

```bash
pip install -r backend/requirements-asr.txt
python backend/fetch_model.py          # MedASR and voice isolation, ~205 MB, checked by SHA-256
python backend/fetch_model.py small    # optional: Whisper for Hindi and Kannada, ~480 MB
python run.py
```

After that the machine can stay in airplane mode. On **Capture** choose **Voice → Start dictation**, speak, and press **Stop**.

**From voice to record:** voice ID (who) → noise filter and isolation → MedASR → drug-aware decoding → tokeniser → extraction → safety review → crew confirms. The note under the recorder says how noisy it was, which filter was used and which numbers to check.

**If the microphone doesn't work in the desktop window:** start FieldScribe from its desktop icon (the launcher re-allows the microphone for its own window every time). If it is still blocked, **Settings → Microphone** shows why: usually Windows' *Privacy & security → Microphone* switches ("Let desktop apps access your microphone"). The button there opens that Windows page.

### Voice ID: only the crew's voices (speaker lock)

Like "Hey Siri" recognising its owner, FieldScribe can listen only to the people on the ambulance.

1. Each EMT: **Settings → Voice ID**, read three phrases (~20 s). FieldScribe stores a 256-number voiceprint in the encrypted database, never the recording; the ledger records only its fingerprint.
2. On **Capture**, *Voice lock* is on once you're enrolled. Add your crew partner as a chip if they dictate too.
3. Dictate anywhere. Before recognition, the recording is cut into 1.6 s windows, grouped by voice, and only the enrolled crew's stretches are kept. The strip under the recorder shows who spoke when, what was kept and what was dropped.
4. With spoken read-back on, the "confirm" that signs a record must be in the signer's own voice: a bystander saying "yes" can't sign.

How it works: the GE2E speaker encoder (3-layer LSTM, 256-d; weights from Resemblyzer, Apache-2.0) ported to plain numpy (2.6 MB, no PyTorch; output identical to the PyTorch model to 1e-6). Enrolment also prepares voiceprints for 20/15/10/5 dB crowd noise, and the decision is made per voice (all windows of one voice together), so the crew member nearest the microphone still stands out when the crowd lowers every score. Measured on a real two-person recording with four-voice crowd babble added: the other speaker was kept ≤7% of the time at every noise level; the enrolled speaker was kept 71% clean and about 50% at 10 dB crowd noise (turn edges are trimmed). Below ~5 dB the voices can't be told apart: nothing is dropped and the screen says so, so dictation is never silently lost. *Strict / Normal / Relaxed* moves the bar. These are lab numbers: measure it on your own crews' recordings before relying on it.

### Medical history

Say it the way you'd hand over: "known case of diabetes and hypertension on metformin 500 bd and telma 40, took ecosprin 300 at home, no h/o asthma, smoker". FieldScribe records conditions (SNOMED CT), regular medicines (with Indian brands), medicines taken before arrival (with time), past procedures (stent, CABG, dialysis…), pregnancy weeks and G/P, social history and pertinent negatives, and "no significant past history" when that is what was said.

* Home medicines are **history, not care**: "on metformin 500 mg bd" is kept out of the doses given. The rules miss some phrasings, so the EMT still checks the list before signing.
* It is merged across the call, sealed in the signed record, shown on Capture, the incident, the ED handover, the PDF and in FHIR (`Condition`, `MedicationStatement`). Anything said outside a record can be noted (or corrected, with a reason) on the incident page; each change is a ledger block.
* The safety review uses it: nitrates after sildenafil/tadalafil (critical), aspirin/clopidogrel already taken before arrival, beta-blockers or NSAIDs in asthma/COPD, trauma or antiplatelets on an anticoagulant, fluid boluses in heart failure or kidney disease, NSAIDs/tramadol in pregnancy, a known diabetic with altered consciousness and no GRBS.

### Hindi and Kannada

**Typed** Hindi, Kannada, Hinglish and Kanglish work well. **Spoken** Hindi and Kannada are experimental: Whisper `small` gets about 38% of Hindi words and nearly all Kannada words wrong in [its own paper](https://arxiv.org/abs/2212.04356) (FLEURS test), which earlier versions of this README did not say. The screen warns about it. The phone apps listen in English only.

Before extraction, an on-device language layer (`backend/app/nlp/indic.py`, no model, no network):

1. reads Devanagari and Kannada script, including native digits, and writes it in plain Latin letters (with Hindi schwa rules, so आदमी → *admi*),
2. matches drug names Whisper spelled in Indian scripts to the lexicon by consonant skeleton (ಪ್ಯಾರಸಿಟಮಾಲ್ → *pyarasitamal* → paracetamol),
3. maps about 330 clinical phrases, numbers and grammar words to clinical English (*seene mein dard* → chest pain, *teen sau* → 300, *munnooru* → 300, *kottiddini* → given, *nas mein* → IV, *nalige kelage* → sublingual).

Plain English passes through untouched. A text only counts as Hindi or Kannada when it has at least one unambiguous Hindi or Kannada word. Capture shows which phrases were mapped. **Model lab → Hindi and Kannada dictation** measures it on 40 development sentences and **24 held-out sentences written after the layer was finished**. On the held-out set, medication F1 is **92% vs 65%** for the English-only engine, and age and sex detection is **92% vs 4%**. The misses are shown sentence by sentence. These are hand-written test sentences, typed, not spoken, so they say nothing about speech accuracy.

### Login, roles and encryption

FieldScribe opens on a **sign-in screen**. Pick your name and enter your PIN. Demo PINs: **crew 1080**, **ED doctors 2020**, **supervisor 9090** (change them before any real use).

Each role gets its own panel, and the server enforces the same rules on every request (hidden buttons are not the protection):

| Role | Lands on | Sees | Can do |
|---|---|---|---|
| Ambulance crew (EMT) | **My shift** | Only incidents they crew (plus the shared mass-casualty board) | Capture, sign, amend, Copilot logging, mass-casualty triage, voice ID, sync |
| ED doctor | **Inbound to <hospital>** | Only patients coming to, or handed over at, their hospital (set per account; demo: Dr. Rao → Victoria, Dr. Menon → Jayadeva) | Acknowledge handover, read the record, ask Copilot (read-only) |
| Supervisor | **Command centre** | Everything | Users, model lab, sync & device, readiness, tamper drill, demo reset |

A record outside your scope answers *not found* (its existence isn't revealed), Copilot can't read it, and its ledger blocks show only hashes and signatures, so anyone can still verify the whole chain.

Every signed record, amendment and handover carries the **logged-in user's name**, taken from the session and not from what's typed. Five wrong PINs lock that user for 60 s. The screen **auto-locks after 5 minutes idle**, or press the lock icon.

The device database is **encrypted with SQLCipher (AES-256)** when `sqlcipher3-wheels` is installed (it's in `requirements.txt`). On first start the key is generated and saved in `backend/.env`, and an existing unencrypted database is converted automatically. **Back up `backend/.env`**: without the key the data cannot be read.

### Clinical tools

- **Clinical clock:** timers from what's logged. Vitals recheck (every 5/10/15 min for red/yellow/green), adrenaline repeat window, pain reassessment after analgesia, airway watch after benzodiazepines, glucose recheck after dextrose, tourniquet time (warns at 60 min, critical at 120), CPR 2-minute cycles, and the golden hour for time-critical patients. The bell in the top bar beeps and shows a toast when a timer falls due.
- **Handover readiness:** a score and checklist of what the ED needs (age and sex, allergies, triage, vitals, GCS, doses and routes…) plus condition-specific items, e.g. *time last known well* for stroke, *ECG and aspirin* for chest pain, *glucose before and after* for hypoglycaemia. It's shown on the incident page and to the ED before they accept.
- **Amendments:** on an incident, every entry has **Amend** and **Void**. A reason is required. The original is never deleted: it's marked superseded or voided, the correction is a new `ENTRY_AMENDED` / `ENTRY_VOIDED` block in the audit chain, and the history is shown under the care timeline.
- **Spoken read-back:** turn on the speaker icon in the top bar. Before signing, the record is read aloud ("Aspirin, 300 milligrams, oral, at 10:42 …"), and you say **"confirm"** (or *yes / haan*) to sign, or **"cancel"**. Copilot reads its answers aloud and asks for voice confirmation of held items. It uses Windows' built-in offline voices and the on-device Whisper.

### Field features for real 108 work

- **Right hospital, not nearest hospital** (incident page): works out what the patient needs (stroke unit, cath lab, trauma centre, neurosurgery, burns, children, obstetrics, poisoning, ICU) from the complaint and record, then ranks hospitals by capability and road time. It warns when the nearest hospital can't treat the condition. **Go here** sets the destination and ETA the ED sees. The directory is `backend/hospitals.json`. The capabilities shipped there are a sample, so replace them with your control room's verified list.
- **Medico-legal case (MLC):** road accidents, assault, burns, poisoning, falls from height, hanging, drowning and electrocution are flagged automatically. Record the police station, the time police were informed, the officer, the GD/FIR number, who brought the patient, and belongings handed over. It's sealed in the audit ledger and printed on the handover PDF.
- **ABHA (ABDM) identity:** link a 14-digit ABHA number or an ABHA address (`name@abdm`). The format is checked on the device. It goes into the FHIR `Patient.identifier` and the PDF, marked *linked, not yet verified*, because verification needs ABDM gateway credentials at the hospital. The ledger stores only the last 4 digits.
- **Refusal of care (LAMA):** records what was refused, the reason, capacity or representative, the advice given, a witness, and a finger or stylus signature. The signature's SHA-256 hash is sealed in the ledger, and the image prints on the PDF.
- **Mass casualty mode** (sidebar → Mass casualty, or `G X`): declare an incident, then triage each casualty with **START** (walking? breathing after opening the airway? breathing over 30? radial pulse or capillary refill? follows commands?). Each casualty gets a tag (T-01, T-02 …) and a live board of Red, Yellow, Green and Black counts with one-tap re-triage. Every casualty is a full incident record.
- **Who viewed this record:** every view, PDF download and FHIR export is logged per person, with role and time (DPDP Act 2023 accountability). Each person's views are logged at most once every 10 minutes, so the live auto-refresh doesn't flood the log.

### Where records sync

| Setting | Where records go |
|---|---|
| Nothing set | A demo hub file on the **same laptop**. Records have not left the device, and the app says so. |
| `python hub_server.py` on another computer | The hospital's computer. It prints two lines (`FIELDSCRIBE_HUB_URL`, `FIELDSCRIBE_HUB_TOKEN`) to paste into `backend\.env` here; then restart. Both must be on the same network or VPN. Needs Python and `pip install -r backend/requirements.txt`. |
| `FIELDSCRIBE_HUB_URL=postgresql://…` | A PostgreSQL server, set up as below. |

When you switch to a real hub, everything already recorded is sent across. The hub's patient board opens only on the hospital's own computer, at http://127.0.0.1:8100.

### Hospital hub on PostgreSQL (optional)

1. Install PostgreSQL for Windows from https://www.postgresql.org/download/windows/ (EDB installer). Keep port 5432, set a password for the `postgres` user, and skip Stack Builder.
2. Open **SQL Shell (psql)** from the Start menu, press Enter through the prompts, type your password, then run: `CREATE DATABASE fieldscribe_hub;`
3. Install the driver: `.\.venv\Scripts\pip install -r backend\requirements-hub.txt`
4. In `backend\.env` add: `FIELDSCRIBE_HUB_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/fieldscribe_hub`
5. Restart. **Sync & device** shows *PostgreSQL · Connected*, and *Sync now* writes every queued item into `hub_events` (idempotent) and `hub_patients` (versioned, with conflict detection).

If PostgreSQL is unreachable, sync reports it and the items simply stay queued on the device.

### Offline street map and road routing

The Command centre map can show real Bengaluru streets, lakes, parks and area names with **no internet**. Download the map data once:

```bash
cd backend
..\.venv\Scripts\python fetch_map.py          # Windows   (macOS/Linux: ../.venv/bin/python fetch_map.py)
#   adds ~10-25 MB: main roads, lakes, parks, area names from OpenStreetMap
#   python fetch_map.py --full   also includes every residential street (much larger)
```

It saves `backend/maps/bengaluru.json`. The map then switches automatically:

| Connection | Map | Routes and ETAs |
|---|---|---|
| Online | Live map with a **Dark / Streets / Satellite** switcher (OpenStreetMap with a night filter, OpenStreetMap, Esri imagery) | Live road routing (OSRM), saved after first use |
| Internet drops, the device is set to Offline, or tiles stop loading | **Offline street map** drawn from the downloaded file | **Computed on the laptop** over the real road network |
| Offline and no map file downloaded | True-to-scale offline plot | Saved routes, else labelled straight-line estimates |

It switches back to the live map as soon as the connection returns (checked every 20 s). The ED handover countdown and the "On the road" cards use the same road ETA. Ambulances may use either direction of one-way roads. Map data © OpenStreetMap contributors (ODbL).

### DistilBERT clinical NER (hybrid engine)

FieldScribe ships with a rule + lexicon + fuzzy extractor. Training the DistilBERT model turns on the **hybrid** engine. DistilBERT confirms rule hits and catches drug mentions the rules miss (unseen brands, badly mis-heard names). The rules still own codes, doses and safety checks, and anything found only by DistilBERT is flagged for EMT review.

```bash
pip install -r backend/requirements-ml.txt     # torch + transformers (CPU is fine)
cd backend
python train_ner.py                           # downloads distilbert-base-uncased once, ~10-25 min on CPU
#   quicker:  python train_ner.py --epochs 2 --train-n 4000
#   1-minute pipeline check, no download:  python train_ner.py --tiny
```

The model is saved to `backend/models/ner-distilbert/`. Restart FieldScribe and **Model lab** shows a held-out three-way comparison (rules vs DistilBERT vs hybrid) plus the model card. On Windows you can double-click `train_distilbert_windows.bat` instead.

Training data is synthetic, BIO-labelled dictations (DRUG, DOSE, UNIT, ROUTE, TIME, PROC, NEG) generated from the lexicon, random ASR-style corruptions and invented brand names in drug position, so the model learns context and not just spelling. The test split uses a different seed, heavier corruption and **real Indian brands that appear in neither the lexicon nor the training data**.

### AI Copilot (agent)

The **Copilot** page is a tool-calling agent. Describe a patient and it opens the matching first-aid protocol card. Tell it what you have done ("gave ecosprin 300 mg chewed, collar applied, bp 140/90") and it writes that into the signed record. Items with a critical safety flag (allergy conflict, ~10× dose) are held until the EMT presses **Checked, log it**. It never logs its own suggestions.

It works without any key using the built-in offline protocol engine. For the full conversational agent, add a free key:

1. Go to https://aistudio.google.com/apikey and create a Gemini API key (free tier; your ChatGPT subscription is not an API key).
2. Copy `backend/.env.example` to `backend/.env`. The Windows launcher does this for you on first run.
3. Paste the key after `GEMINI_API_KEY=` and restart. The Copilot header shows *Google Gemini*. New keys start with `AQ.` (older ones with `AIza`); both work.

Models: `GEMINI_MODEL=gemini-3.8-flash` (best answers) or `gemini-3.5-flash-lite` (fastest). If the main model is slow, busy or over quota, FieldScribe retries once on `GEMINI_FALLBACK_MODEL` (default `gemini-3.5-flash-lite`) before moving to the next provider. Gemini 2.5 models are not available to new keys.

**Fully offline Copilot (no internet at all):** install [Ollama](https://ollama.com), then run `ollama pull qwen2.5:1.5b` (~1 GB; `qwen2.5:3b` on 16 GB laptops). The query planner does the hard part (splitting complex questions into tool calls), so a small model is enough. Leave Ollama running and the Copilot uses it whenever the device is offline.

Optional backups, tried in this order: `GROQ_API_KEY` (free, https://console.groq.com/keys), `OPENAI_API_KEY`, then a local model via [Ollama](https://ollama.com) (`ollama pull qwen2.5:1.5b`), then the offline engine. When the device is set to **Offline**, cloud providers are skipped automatically. Cloud models only receive de-identified clinical fields (no place, vehicle or crew names). Keys stay in `backend/.env` and are never returned by the API. Do not share that file or commit it.

### Navigating the app

- **Ctrl K** (or `/`) opens the command bar: search incidents by dispatch ID or complaint, jump to any page, go offline, sync, lock, sign out.
- **?** shows every shortcut. **G then a letter** jumps to a page (G C Capture, G A Copilot, G E ED handover, G P Settings …). **N** starts a new incident.
- A short guided tour runs the first time each person signs in on a device. Replay it from the command bar or Settings.

### Settings

- **My account:** see what your role can do, and change your PIN.
- **Users** (supervisor only): add people, reset a PIN (also unlocks and signs them out everywhere), disable or re-enable accounts. The login screen stops showing the demo PIN hint once every account has its own PIN.
- **Readiness check:** every component (dashboard, encryption, PINs, Whisper, DistilBERT, cloud and offline Copilot, map, hub) shows green, amber or red, with the exact command to fix it.
- **Preferences & app:** spoken read-back, install as an app, shortcuts, tablet access.

### Install as an app

In Chrome or Edge, open FieldScribe and click the install icon in the address bar (or **Settings → Preferences & app → Install FieldScribe**). You get a desktop icon and FieldScribe opens in its own window. The app's screens are stored on the device, so it opens with no network.

### Phones and tablets (laptop does the work, phones are the screens)

The laptop in the ambulance runs FieldScribe. Crew phones and the ED tablet use it over the ambulance Wi-Fi or the laptop's **mobile hotspot** (Windows Settings → Network → Mobile hotspot), with no internet needed.

1. Start **FieldScribe (tablet mode)** from the Start menu (or `start_tablet_mode.bat`). The window shows a QR code, and so does **Settings → Preferences & app**. Allow *Private networks* if Windows asks about the firewall.
2. On the phone, scan the QR code. It opens `http://<laptop-ip>:8000/phone`, a set-up page that walks through three steps:
   - **Download the laptop's certificate.** FieldScribe creates its own certificate authority on the laptop the first time. Only the public certificate is ever served; the private key stays in `backend/data/certs`.
   - **Trust it** (the page shows the exact Android or iPhone steps).
   - **Open FieldScribe securely** at `https://<laptop-ip>:8443`, sign in with your PIN, and add it to the home screen.

Over HTTPS the phone can **dictate** (browsers only allow the microphone on secure pages) and install FieldScribe as an app icon that opens full-screen. Speech recognition, the AI and the records all stay on the laptop. The phone is just the screen and microphone. The certificate covers the laptop's current Wi-Fi addresses and renews itself if the address changes. Phones then reuse the same trusted authority, so they only set up once.

### Docker (app + PostgreSQL hub in one command)

```bash
docker compose up --build        # http://localhost:8000
```

This starts two containers: FieldScribe and a PostgreSQL 17 hub that it syncs to. The encrypted device database and its key live in the `fieldscribe-data` volume. For cloud Copilot, create a `.env` file next to `docker-compose.yml` with `GEMINI_API_KEY=...`. Set `HUB_DB_PASSWORD` there too for anything beyond a demo. A local Ollama on the host is reached automatically.

### Developing the dashboard

```bash
cd frontend
npm install
npm run dev                       # http://localhost:5173 (proxies /api to :8000; keep run.py running)
npm run build                     # rebuild frontend/dist
```

### Tests

```bash
pip install -r backend/requirements-dev.txt
cd backend && python -m pytest -q
```

---

## 2. Five-minute judge demo

| # | Screen | What to do | What it proves |
|---|---|---|---|
| 1 | Command centre | Point at the fleet plot, live units and their monitor traces | Situational view; the trace speed follows each patient's recorded HR |
| 2 | Top bar | Click **Online** to go **Offline** | Dead-zone mode; everything below still works |
| 3 | Capture | Click the **Noisy ASR + traps** sample | Misspellings auto-corrected *and flagged*; allergy conflict; 10× adrenaline dose caught; "no morphine" recorded as withheld; duplicate aspirin caught |
| 4 | Capture | Edit a dose, open **Why these values**, tick the critical acknowledgements, **Confirm and sign** | Human in the loop, explainable extraction, signed block |
| 5 | Capture | Try **Hinglish trauma** or dictate by voice | Code-mixed speech ("RL 500 ml iv chadhaya", "c collar lagaya") |
| 6 | Incident | Open the incident: 108 timeline, vitals trend, care timeline, **FHIR bundle**, **Handover PDF** | Interoperable output (MedicationAdministration, Procedure, Observation, Provenance) |
| 7 | Sync & device | **Simulate ED edit**, then go back **Online** | Outbox sync with conflict resolution |
| 8 | ED handover | Countdown board, ATMIST summary, **Acknowledge handover** | ED receives the record before the patient arrives |
| 9 | Audit ledger (supervisor) | Run each attack: edit a dose, edit **and re-hash**, change the signer, delete a block, cut the tail. Each is caught by a different check. **Re-check in this browser**, then **Restore original** | Tamper-evidence that doesn't rely on trusting the server; the PDF footer and QR carry the ledger head |
| 10 | Copilot | Click the bleeding quick prompt, then type "allergic to diclofenac. tourniquet applied at 10:05, txa 1 g iv given, collar applied, voveran 75 mg im" | Protocol card with checklist; safe items signed instantly; Voveran held for confirmation |
| 10b | Copilot | Click the long chest-pain prompt (history + care + three questions) | History noted, only the care done is logged, aspirin flagged as already taken at home, PCI hospital chosen, recheck timer, protocol |
| 10c | Settings → Voice ID, then Capture | Enrol, then dictate while someone else talks | Bystander speech dropped before transcription; who-spoke-when strip |
| 10d | Sign in as Dr. Rao, then EMT-07 | Compare the panels; open another crew's incident URL | Role panels; per-incident scoping enforced by the server |
| 11 | Model lab | Noise-robustness curve, slice F1, silent-error rate, live probe | Honest evaluation, including where it breaks |

---

## 3. Architecture

```
 Mic / keyboard ─► Offline ASR ─► Normaliser ─► Hybrid clinical NER ─► Safety engine ─► EMT review & sign
   voice ID,      MedASR +        tokeniser:     lexicon + fuzzy         allergy, range,       │
   noise filter,  drug-aware      numbers, times, + sound + clause       duplicate, high-alert, ▼
   isolation      decoding        letters, routes attachment + negation  paediatric, units   SQLite (WAL)
                                                                                                │
             ┌──────────────────────────┬───────────────────────┬─────────────────────────────┤
             ▼                          ▼                       ▼                             ▼
   SHA-256 hash chain +         FHIR R4 Bundle            ATMIST PDF + QR             Outbox ─► ED hub sync
   Ed25519 device signature     (RxNorm, SNOMED,          (reportlab)                 (append-only merge,
   verify / tamper drill        LOINC, UCUM)                                          conflict log)
```

| Layer | Tech |
|---|---|
| Noise | GTCRN noise filter (48k parameters), VoxLock voice isolation, and a chooser that keeps the reading the recogniser is surest of |
| ASR | MedASR 105M CTC int8 on onnxruntime, prefix beam search with a formulary trie in numpy; Whisper small for Hindi and Kannada |
| Tokeniser | Spoken numbers, clock times, spelled letters, units, routes; phonetic medicine matching with dose plausibility; unexplained doses are always shown |
| Phone apps | The same FastAPI backend on Pyodide (WebAssembly), MedASR on onnxruntime-web, storage in IndexedDB; Android WebView package and installable web app (`gh-pages` branch) |
| NER | Rule + lexicon + fuzzy engine (55 drugs / 210+ aliases incl. Indian brands, 16 procedures, code-mixed verbs) merged with a fine-tuned **DistilBERT** token classifier (BIO: DRUG, DOSE, UNIT, ROUTE, TIME, PROC, NEG); per-field confidence + evidence trail |
| Safety | Demo reference ranges, ×10 unit errors, allergy conflicts, duplicates across the incident, high-alert/controlled, paediatric, ambiguous brands never auto-resolved |
| Records | FastAPI + SQLite, FHIR R4 (MedicationAdministration, Procedure, Observation, AllergyIntolerance, Encounter, Provenance) |
| Audit | Canonical-JSON SHA-256 chain (header v2 seals the signer), Ed25519 signatures (`cryptography`), sequence-gap check, signed head checkpoint outside the database (catches cut-off tails), full replay verification on the server and in the browser (WebCrypto) |
| Voice ID | GE2E speaker encoder in numpy (2.6 MB), multi-condition enrolment, per-voice clustering, noise-matched thresholds |
| History | Rule + lexicon extractor for conditions (SNOMED CT), home medicines (Indian brands), pre-arrival doses, procedures, pregnancy, social history, negatives; history-aware safety rules |
| Map & routing | Offline OpenStreetMap extract (roads, lakes, parks, places) drawn with Leaflet on canvas; on-device Dijkstra routing over the road graph; OSRM and tile fallback online |
| Agent | Tool-calling Copilot (Gemini → Groq → OpenAI → Ollama → offline engine), 11 tools incl. protocol lookup, patient-aware medication check, hospital choice, timers, care logging with confirmation hold; a query planner splits complex messages into ordered jobs |
| UI | React 18 + TypeScript + Vite + Tailwind + Recharts + Framer Motion, fonts bundled (fully offline) |

## 4. API (selected)

`POST /api/extract` · `POST /api/asr` (form fields `voice_lock`, `speakers`, `strictness`, `noise`) · `GET /api/voice/status` · `POST /api/voice/enroll` · `POST /api/voice/verify` · `POST /api/incidents/{id}/history` · `GET /api/device/mic` · `GET/POST /api/incidents` · `POST /api/incidents/{id}/records` (sign) · `GET /api/incidents/{id}/fhir` · `GET /api/incidents/{id}/pdf` · `POST /api/incidents/{id}/handover` · `GET /api/ledger/verify?detail=true` · `POST /api/ledger/tamper?mode=edit|rehash|signer|delete|truncate` · `POST /api/ledger/restore` · `GET /api/sync` · `POST /api/settings/online` · `GET /api/eval` · `GET /api/lexicon` · `POST /api/agent/chat` · `POST /api/agent/confirm` · `GET /api/agent/status`. Full interactive docs at `/docs`.

## 5. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `FIELDSCRIBE_ASR_MODEL` | `small` | Whisper for Hindi and Kannada: `base`/`small`/`medium` or a local folder |
| `FIELDSCRIBE_DRUG_BOOST` | `0.8` | How strongly decoding prefers the drug list |
| `FIELDSCRIBE_ASR_COMPUTE` | `int8` | CTranslate2 compute type |
| `FIELDSCRIBE_DATA` | `backend/data` | SQLite DB and device key location |
| `FIELDSCRIBE_AUTOSEED` | `1` | Seed demo incidents on an empty DB |
| `PORT` / `HOST` | `8000` / `127.0.0.1` | Server bind (use `HOST=0.0.0.0` to open it from a phone on the same Wi-Fi) |

Reset the demo any time from **Sync & device → Reset demo data**.

### Building the phone apps

`mobile/build.py` assembles the web part and `mobile/android/build.sh` packages and signs the APK (Ubuntu's own Android tools are enough). Each file says what it needs.

## 6. Honest limits

- **Prototype, not a medical device.** No doctor has approved the triage limits, dose ranges or safety rules. Do not use it on real patients.
- Speech accuracy was measured on computer-generated voices and noise only, never on real crews.
- The phone apps were tested in a phone-sized Chromium browser, not on physical Android or iPhone hardware.
- The phone apps do not send records to a hospital hub yet. Records stay on the phone (in the app's private storage, without SQLCipher) and are handed over by PDF or QR code. Deleting the app deletes them.
- MedASR is provided under Google's [Health AI Developer Foundations terms](https://developers.google.com/health-ai-developer-foundations/terms), which apply to everyone who uses or passes on FieldScribe. Other parts are listed in `THIRD_PARTY_NOTICES.txt`.
- All data is synthetic. No real PHI is used.
- Dose reference ranges are demo values that raise review flags only. They are not clinical guidance; a deployment loads its state 108 / medical-director protocol.
- RxNorm codes are ingredient-level RXCUIs. Entries shown as *verify* and local `FS-PROC` codes must be mapped by a terminology service before production.
- DistilBERT is trained on synthetic dictations. In the sandbox the full pipeline was verified with a tiny locally built DistilBERT (held-out hybrid F1 0.95 vs 0.82 for rules alone). Numbers for `distilbert-base-uncased` come from your own training run and appear in Model lab.
- The templated benchmark is a regression floor. The noise-robustness curve and field WER from EMT-corrected transcripts are the more realistic signals. Pilot validation on recorded 108 dictations is the next step.
