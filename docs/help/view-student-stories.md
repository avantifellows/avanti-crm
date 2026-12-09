# Student stories (Comms)

Every story we have about a named student — from Discord's **#student-stories**, from longer
field posts that turn out to be about one student, and from Comms' story docs in Drive —
in one list, each tagged to that student's record in the student database where we can find it.

## What it's for

When a donor asks "tell us about a student we fund", or a report needs two stories from
JNV Sampleville, this is where to look. Each story shows the student, their centre, what they
achieved, the donor the post was tagged to, the photos, and the full text.

## An example

A teammate posts the story of **Asha Example** in #student-stories: JNV Sampleville, now at IIT Kanpur,
a Sample Telecom scholar. The next night the CRM reads the post, finds one student in it
(Asha, JNV Sampleville, "IIT Kanpur, B.Tech CSE"), takes the donor from the post's field-stream tag
(Sample Telecom Foundation), and looks for him in the student database: grade 11–13 students at
a school or centre sharing the word "Sampleville" whose name contains "Asha" and "Example".

## What the Student DB column means

- **Matched** — exactly one student in the database fits. Their name and last year show beside it.
- **Needs review** — several students fit (two "Pankaj"s at Bundi), or the name was found only at a
  different school. Open the story and pick the right one.
- **Not found** — nobody by that name. Often correct: scholarship students (Sample Telecom, Sample Scholarships, Sample IT)
  and children met on school visits are usually not in the student database at all.
- **Set by hand** — someone picked the student (or marked "Not in DB"). A re-sync never changes it.

## How to use it

1. The **Not matched** tab is the to-do list: every story with no student attached.
2. Click a story to read it and see its photos. Then either:
   - **pick the student** from the likely matches, or type in **Search the student database**
     (a name, or a `student_id`) and pick from the results; or
   - **fix the details** — the name, centre or outcome at the top — and press **Save & re-match**.
     Adding the centre is usually enough: "Tar Mercy" with no centre finds nobody; with
     "JNV Kohima" it can. An edited story is never overwritten by the nightly sync.
   - A wrong photo (someone else, or a form that slipped through): press the **×** on it. It
     stays removed after the nightly sync.
   - **↻ Re-read photos from the doc** (Formal stories): a testimonial doc's photos are read
     once. When the photos behind its link change — Comms re-filed a folder that held another
     student, or a photo was just shared with the CRM — press it to read them again. Photos you
     removed come back if the doc still links them.
   - **Not in DB** says the student genuinely isn't in the database, so the story stops showing
     as a to-do. **Not a student story** removes a story the AI got wrong.
3. Filter by **Kind**, **Centre**, **Donor** or **Source** to pull stories for a report.
   **Kind** says what the story is: **Formal** is a finished story Comms wrote (from a Drive
   doc, ready to use with donors); **Discord** is a staff post the AI read; **Tagged** is a
   student someone added to a field post. Each kind has its colour — a bar down the left of the
   row and of each story: **teal = Formal**, **amber = Discord**, **indigo = Tagged**.
4. **One row per student.** When a student has more than one story (a formal write-up and a
   Discord post, or two posts), they share one row — "Mallika Mog · 2 stories", with a pill for
   each kind. Click it to see all of them together, the formal one first; **Open / edit** on a
   card fixes that story. Stories are grouped by the matched student; ones not yet matched are
   grouped by name and centre as written, so matching them to the right student merges them.
5. Admins can press **Sync now** to read new posts straight away; otherwise it runs every night.

## Tagging a student from the Field stream

Every post in the [Field stream](page:view-field-stream) shows 🎓 chips for the students it is
about. Press **+ student**, search by name, and pick — the post becomes a story about that
student, already matched. Use it for posts the AI missed (a photo of a topper with a one-line
caption). The **×** on a chip removes it.

## Where stories come from

- **Discord**: every post in #student-stories (with or without a photo; a reply under 40
  characters is skipped), and long posts (400+ characters) in the field
  channels. An AI reads each post once and lists the students it is *about* — a school-visit
  report that mentions a student in passing gives none.
- **Tagged by hand**: a student someone added to a post with **+ student** on the Field stream.
- **Drive**: the Comms story docs (currently *Instructions to post Student Stories_JEE/NEET 2026*),
  split by their headings: each **tab** of the doc named after a centre ("COE Bundi") gives the
  centre, and each student heading under it starts a story. The CRM can only read a doc shared
  with its service account.
  Each story's **testimonial doc** (the link under the student's name) is opened too, and the
  student's **photos** are taken from it — the photo files it links to ("Photo 1",
  "MALLIKA MOG.jpg"), a linked folder of photos (up to 6 from it), and pictures pasted into the
  doc. **Consent forms are left out**: a link or folder labelled or named consent (e.g.
  "18. Consent Forms"), any PDF, and a picture placed right after the template's *Consent Form*
  line. Links in a story's text open in a new tab.

## Gotchas

- A #student-stories post with **no photo** is read as a story, but it doesn't appear in the Field
  stream, which shows photo posts only.
- A photo the CRM can't open (not shared with `avanti-crm-runner@<project>.iam.gserviceaccount.com`)
  is skipped. Share it as Viewer, then press **↻ Re-read photos from the doc** on the story.
- The centre is what the writer wrote. A CoE student often came from a feeder JNV, so a story
  saying "JNV Banswara" may match a student enrolled at CoE Bundi.
- The student list the CRM matches against is a snapshot of the warehouse, refreshed every Sunday,
  so a brand-new student may show **Not found** for up to a week.
