# Contact photos

A contact can carry a photo. It shows beside their name on the contact page and in the event guest
book, so you know who to look for at an evening.

## Adding or replacing a photo on the website

1. Open the contact (search their name, or open them from **Contacts**).
2. Click the circle beside their name. A contact with no photo shows an empty circle marked
   **+ photo**; one with a photo shows it, and clicking it replaces it.
3. Pick the image. It must be a **JPEG, PNG or WebP**, 8 MB at most.

The photo appears in the circle straight away; the page does not reload. Editors can do this;
viewers see the photo but cannot change it.

Only the photo changes. Nothing else on the contact (name, email, education, roles, summary,
**Talking point**, the LinkedIn PDF, notes) is touched, and the change goes in the Edit log under your
name.

The CRM keeps a tidy copy: at most 1000 pixels on the long side, as a JPEG, with the camera details
(including any location) stripped. Photos are private: only people signed in to the CRM can see them.

## Asking Claude to do it

With **Can edit from Claude** on (see [Editing the CRM from Claude](page:edit-from-claude)), say
"set Asha Guest's photo to this" and give Claude the picture or a direct link to it (a LinkedIn
photo link works). Claude:

- finds the one contact you mean, by their email, contact id or exact full name. If two contacts
  share the name, it lists them and asks which;
- shows you whose photo it will set, and whether it replaces one, before it saves;
- changes only the photo, exactly as on the website, logged under your name and marked *via Claude*.

A link must be a public https address pointing straight at the image. Photos are open to editors and
admins through Claude by default; an admin can switch the **Contact photos** row on the Team page's
Claude permissions.

## Not here

- Removing a photo without putting another in its place isn't possible yet; replace it instead.
- Re-reading a LinkedIn PDF to fill education and roles is a separate, admin-only job.
- On staging, photos can't be saved (its photo store is read-only); you'll see a message saying so.
