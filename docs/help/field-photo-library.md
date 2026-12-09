# Field photo library

Every photo posted to the [Field stream](page:view-field-stream) is kept at full size and
described, so you can find the right picture by what is in it — from the CRM, or by asking
Claude through the Avanti connector.

## What it's for

Finding photos for a donor report, a deck or a check-in without scrolling a year of posts:

- *"Photos of students doing a lab practical at JNV Sampleville this year."*
- *"Which photos could go in Example Foundation's half-yearly report?"*
- *"Photos for a public post — no recognisable students."*
- *"How many field photos did each centre post last quarter?"*

## Where the photos come from

- **Discord**: everything posted in a watched field channel ([Field stream](page:view-field-stream)).
- **The comms photo master folder** (since 24 Nov 2026): every photo in *Avanti Photos - Master
  Folder* on the Comms Media Dump drive, under its year folders. Each event folder is one album; the
  folder's name ("21st January 2026: Donor Visit by Sample Motors Team JNV Palghar") is what the
  caption and the centre match read. These rows have channel `comms-master-photos`. The CRM keeps a
  2048px copy; *width* and *height* are the original's, and the original stays in Drive.

## How it works

1. A teacher posts a photo in a watched Discord channel. That night the CRM keeps the full-size
   original and a small preview in Avanti's private storage.
2. The photo gets a row in the library with the post's date, channel, author and text, and the
   **centres and donors the Field stream shows for it** — retag a post there and the library
   follows the next night.
3. Gemini looks at each new field photo and writes:
   - a **caption** that describes the adults by apparent age and look (*"an older man with grey
     hair"*), says girls, boys or mixed for the students, and names the school, centre or event
     when the post does. It never names a person,
   - the **activity** (class, lab, test, event, ceremony, sports, visit, group photo, document,
     other) and **setting** (classroom, lab, hall, outdoors, office, other),
   - roughly **how many people** are in it, and the **subject** when a board or notebook shows it,
   - **minors identifiable** — a student's face is clear enough to recognise,
   - **good for a donor report** — in focus, lit, and showing students learning or an event.

Chit-chat photos (memes in the Share channels) are kept but not described.

## How to use it

- **In Claude**, ask in plain words: *"find me three photos of girls doing experiments at an Example Foundation
  centre, good for a report"*. Claude searches the library (`media` table) and gives you a link to
  a **photo page** in the CRM with every photo it found: caption, centre, date, and a warning on any
  where a student is recognisable. Click a photo for the full-size original. You need to be signed in
  to the CRM; if the link lands you on the home page after signing in, click it again. (Claude itself
  can look at a photo only if you have **Can edit from Claude** on the Team page.)
- **In the CRM**, click any photo in the Field stream, a donor's KB or Student stories: it now opens
  the full-size original through the CRM (you must be signed in), not in Google Drive.

## Watch out

- **These are photos of children.** Nothing in the library has a public link. Check
  *minors identifiable* before anything goes outside Avanti, and look at the photo yourself — the
  descriptions are machine-written.
- Only team members with **Can edit from Claude** can see the photos through Claude. Everyone
  else on the connector, board members included, can search the library but not fetch images.
- Photos posted before this library started (November 2026) are copied from Drive and described over the first week or so;
  until then some have no caption yet.
- New photos are no longer copied to Google Drive. The `Field Photos` folders in the Fundraising
  drive stay as an archive of everything posted before then.

## Related

- [Field stream](page:view-field-stream) — where the photos are posted, tagged and retagged.
- [Student stories](page:view-student-stories) — stories about named students, with their photos.
- [Editing the CRM from Claude](page:edit-from-claude) — the connector this library is read through.
