# EA to: whose executive assistant a contact is

At many funders the way to a decision maker is through their **executive assistant**: the EA books
the meeting, the principal signs. The **EA** role on an account says someone is an EA. **EA to**
says *whose*, so with two partners and three EAs at one firm you can see who books whose time.

## Where you see it

- **On the EA's contact page**: an **EA to** box in the header card, with the person they assist.
  Click their name to open that person.
- **On the person they assist**: an **EA** box listing everyone who assists them. It appears only
  when someone does.
- **On the account page**: in **Who to talk to**, and beside the Role on the **Contacts** tab, an
  EA shows *EA to <name>* under their own name.

## Setting it

1. Open the EA's contact page.
2. Click the ✎ beside **EA to**.
3. Search for the person they assist (name, company or email) and click them.

To change it, click ✎ again and pick someone else. To remove it, click ✎ and **Unlink**. You can also
set it in the contact's **Edit** form (the **EA to** field).

Rules the CRM keeps:

- The person must already be a contact. The picker never creates one: add them first.
- A contact cannot be their own EA, and two people cannot be each other's EA.
- An EA assists one person here. Someone with several EAs shows them all.
- Archived contacts cannot be picked.

## Worked example

At **Example Capital**, **Asha Example** is a partner and **Ravi Test** is her EA.

1. Open Ravi Test's contact page, click ✎ beside **EA to**, search *Asha*, click **Asha Example**.
2. Ravi's page now shows **EA to: Asha Example**. Asha's page shows **EA: Ravi Test**.
3. On the Example Capital account, tag Ravi with the **EA** role. In **Who to talk to** he shows as
   *Ravi Test · EA to Asha Example*.

## From Claude

The connector can set it too: `agentSetEA(contact_id, ea_to_contact_id)` previews first, then
writes with `confirm=true`. Pass `""` as the second id to unlink.

## Merging contacts

If you merge a duplicate of Asha, Ravi stays her EA: links to the duplicate move to the contact you
keep.
