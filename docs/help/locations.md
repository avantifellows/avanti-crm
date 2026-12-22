# Locations (how they're stored and picked)

Every location in the CRM — on a contact, an account, or an event — is a **real place picked from a
worldwide list**, not free text you type. Behind each one sits a stable GeoNames city id, so the
same place always means the same thing: filters group cleanly, and "Bay Area", "bay area, ca" and
"SF Bay Area" no longer split into three.

## Setting a location

1. In a create/edit form, by clicking the **Location** cell on the Accounts or Contacts list,
   or in the **Location** box on a contact's page, start typing a city.
2. Pick from the drop-down — it searches worldwide and understands common alternates
   ("Bangalore" finds Bengaluru, "Bombay" finds Mumbai, "Bay Area" resolves to San Francisco).
3. The pick is the data. If you need nuance a city can't capture ("splits time NY / Mumbai",
   "HQ in Austin, lives here"), put it in the **Location note** beside the picker.

An account with no location of its own borrows its main contact's, the same way it always did.

## What you get for it

- **Region filter** on the Accounts and Contacts lists groups by state / metro reliably, because it
  reads the structured place, not a typed string.
- **City / country** are consistent everywhere they're shown or exported.
- The **Giving** page's location filter and the individuals list group by the same clean regions.

## The one-time cleanup, and the review list

The existing free-text locations were converted in one pass: most matched a real place
automatically; the rest were kept as a **note** and flagged for review. Admins can finish those
under **Team → Fix locations** — it shows how many resolved, runs the conversion (it backs the
database up first), then lists anything left for a one-click pick or "keep note".

## Precision, and why not street-level

Locations are **city / region** level. That's what donor records actually need, and it keeps us from
storing home-level coordinates (which would be sensitive personal data). Places come from the
open **GeoNames** gazetteer (CC-BY 4.0), shipped with the app — no external map service, no per-lookup
cost, works offline.
