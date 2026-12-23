"""What each kind of person may do in the CRM through the Avanti connector (Claude), by group.

8 Dec 2026: "FR should be able to WA any contact. Money tagging FR can do as long as we log
who did it. Receipt fields and emailing receipts: FR and finance. Importing donations and
adjustments: only finance and admin. Clean-up and outbound: FR all. AI/heavy jobs and admin
settings stay with admin. Is there a permissions page we can add?"

So every CRM RPC belongs to exactly one GROUP below (tests/test_agent_permissions.py fails on one
that doesn't), and each group is on or off for each TIER:

  editor   an editor on the Team page with "Can edit from Claude" (the fundraising team)
  finance  the Team role "finance" (a website viewer; the bridge lets its calls pass the website's
           editor check, see agent_rpc.FINANCE_CALL)
  admin    an admin with "Can edit from Claude"

The defaults are the grid the CRM owner set. Admins change it on Team > Claude permissions; every change
is a row in agent_permissions and a changelog entry. Two groups are locked: plain reads (always on)
and NEVER (always off: who may do what, deploys, bank-link consent, phones, PANs, a private address
book, and this grid itself, so Claude can never widen its own access).

The grid only narrows or widens what the CONNECTOR lets through. The website's own permission check
still runs on every call, so ticking "admin settings" for editors does nothing: those RPCs check for
an admin themselves. Every change through the connector is logged under the person's email with
changelog.source = 'agent'.
"""
from __future__ import annotations

import webdb

TIERS = ("editor", "finance", "admin")
TIER_LABELS = {"editor": "Editors (FR)", "finance": "Finance", "admin": "Admins"}
E, F, A = "editor", "finance", "admin"

# key: (label, what it covers, default tiers, methods)
GROUPS: dict[str, tuple[str, str, frozenset, frozenset]] = {
    "whatsapp": ("WhatsApp links", "wa.me links to any contact, message filled in",
                 frozenset({E, A}), frozenset({"agentWhatsappLinks"})),
    "edits": ("Everyday edits", "Notes, field changes (preview, then confirm), creates, tasks, meetings, "
              "reporting, RSVPs, archive, people at an account, partners, EAs, renames, summary corrections",
              frozenset({E, A}), frozenset({
                  "agentPatch", "agentAddNote", "saveRecord", "agentSetPartner", "agentRenameContact",
                  "agentDeleteNote", "agentSetAccountPeople", "agentSetEA", "setSummaryOverride", "createTask",
                  "setAccountTaskStatus", "setAccountTaskOwner", "resolveConcern", "saveMeeting",
                  "setMeetingStatus", "setMeetingDismissed", "addReporting", "addReportingSeries",
                  "updateReporting", "updateReportingSeries", "setReportingInputs", "setReportingStatus",
                  "setArchived", "setEventAttendance"})),
    "more_edits": ("Other website edits", "Inline and grid edits, notes the website way, expected renewals, "
                   "institutions, account type, name and details, giving vehicle, comms and story tags, grant doc fields",
                   frozenset({E, A}), frozenset({
                       "addNote", "editNote", "pinNote", "setInlineField", "setInlineFields", "setInlineCells",
                       "setSummary", "setTaskStatus", "closeTask", "addFlagTask", "assignContact", "unassignContact", "setAccountInstitution",
                       "setContactInstitution", "makeIndividualAccount", "setContactField", "setAccountType", "setAccountField", "renameAccount", "setGivingVehicle", "setVehiclePerson",
                       "setAccountPerson", "setAccountPersonRole", "setAccountCultivation", "setDecisionMaker", "setRenews", "setDonationGrant", "setNoRenewal", "setRenewalStatus", "setDonorNoRenewal", "startRenewal", "setContactEA", "resolveLocationReview", "setCommsTag",
                       "setCommsTags", "editStory", "setStoryStudent", "tagPostStudent", "removeStoryPhoto",
                       "writeGrantFields", "setDonorRenewal", "setPersonStage", "accountForInstitution",
                       "resolveQuestion"})),
    "contact_photos": ("Contact photos", "Set or replace one contact's photo (only the photo: no other field "
                       "on the contact changes)",
                       frozenset({E, A}), frozenset({"setContactPhoto", "agentSetContactPhoto"})),
    "grant_money": ("Grant money", "A grant's yearly amounts, carry-forwards, entity, currency, and its "
                    "disbursement schedule (each needs its exact confirm phrase)",
                    frozenset({E, F, A}), frozenset({"agentPatchGrantMoney", "addGrantDisbursement", "addGrantDisbursements",
                                                 "editGrantDisbursement", "removeGrantDisbursement"})),
    "bank_tagging": ("Bank Recon tagging", "Tag a credit to a donor or grant, set its status, resolve or "
                     "ignore tagging questions, never-a-donor names, workplace-match clean-up",
                     frozenset({E, F, A}), frozenset({
                         "mapDonation", "setTxnStatus", "resolveTagging", "bulkIgnoreTagging",
                         "getDonorHintNever", "setDonorHintNever", "cleanWorkplaceMatches"})),
    "receipts": ("Receipts", "Receipt type, method, recipients, generate the PDF, skip, the queue, "
                 "emailing a receipt to the donor, and linking a scanned or uploaded receipt to a gift",
                 frozenset({E, F, A}), frozenset({
                     "setReceiptType", "setReceiptMethod", "setReceiptRecipients", "generateReceipt",
                     "listReceiptQueue", "skipReceipt",
                     "sendReceipt", "receiptCandidates", "attachReceipt", "uploadReceipt"})),
    "money_admin": ("Imports and adjustments", "Donation imports (Stripe, Razorpay, Chase, Benevity, Bonterra, "
                    "Fidelity, GiveFreely), the bank feed, cheque OCR, deposit fee adjustments, corpus gifts, expense-head "
                    "tags",
                    frozenset({F, A}), frozenset({
                        "importStripeAPI", "importRazorpayAPI", "importChaseCSV", "importChasePDF",
                        "importBenevityCSV", "importBonterraCSV", "importFidelityCSV", "importGiveFreelyCSV",
                        "addDepositAdjustment", "addCorpusGift",
                        "setExpenseHeadTag", "refreshMoneyFeeds", "importStripeFC", "enrichChecks"})),
    "cleanup": ("Clean-up", "Merge accounts, contacts, grants and institutions, dismiss duplicates, bulk "
                "edits, deletes",
                frozenset({E, A}), frozenset({
                    "mergeAccount", "mergeContact", "mergeGrant", "mergeInstitution", "ignoreDuplicate",
                    "declineContacts", "bulkSetContactList", "bulkSetGrantStatus", "bulkSetInlineField",
                    "bulkTaskAction", "deleteNote", "deleteReporting", "deleteReportingSeries",
                    "removeStory", "markDuplicateFiles"})),
    "outbound": ("Outbound", "Calendar invites, Mailchimp, mailing lists, donor-page links, the Google "
                 "Contacts push, Google Tasks, fundraiser pages (approve, publish, pitch, photos)",
                 frozenset({E, A}), frozenset({
                     "sendCalendarInvite", "declineCalendar", "mintDonorToken", "getDonorPageUrl",
                     "syncMailchimp", "importMailchimp", "setContactList", "createMailingList",
                     "setContactsSyncLive", "syncMyGoogleTasks", "googleTasksStatus", "saveFundraiser",
                     "setFundraiserStatus", "setFundraiserPhoto", "getFundraiserPitch", "saveFundraiserPitch",
                     "setFundraiserPitchPhoto", "setFundraiserDeck"})),
    "ai_jobs": ("AI and heavy jobs", "Regenerate summaries, "
                "calendar/Drive/profile ingest, recomputes, email search, one-shot migrations and seeds",
                frozenset({A}), frozenset({
                    "generateSummary", "assistantChat", "helpChat",
                    "classifyCommsPosts", "detectCommsEngagements",
                    "ingestCalendar", "ingestContactProfile",
                    "recomputeEngagement", "startEmailSearch",
                    "syncStudentStories", "addInstruction", "rereadStoryPhotos", "promoteDiscoveries",
                    "reclassifyDonorFiles", "rescreenRejectedContacts", "mergeHighConfidenceDuplicates",
                    "migrateGrantFunnel", "migrateLocationsToGeoname",
                    "seedDonorFiles", "undoLearntDomains",
                    # searches of staff mailboxes (mail_searches.py, receipt_queue.py)
                    "listMailSearches", "runMailSearch", "startReceiptEmailCheck", "getReceiptEmailCheck"})),
    "admin_settings": ("Admin settings", "Dropdown lists, the AI-summary switch, sync and token status, "
                       "Discord suggestions, test DMs, the profiler, deploy status, this grid (read)",
                       frozenset({A}), frozenset({
                           "saveListOption", "setListOptionActive", "reorderList", "getSummariesNightly",
                           "setSummariesNightly", "profileRpc", "tokenScopes", "contactsSyncStatus",
                           "emailSyncStatus", "suggestDiscordLinks", "sendTestDMs", "stripeFcStatus",
                           "getDeployStatus", "getAgentPermissions"})),
}
# Locked off for everyone: these would let Claude widen its own access, ship code, act in the
# person's own browser, or put private numbers into a chat.
NEVER = frozenset({
    "saveTeamMember", "linkDiscordId", "revokeGmail", "setAgentPermission",   # who may do what
    "startDeploy",                                                           # ships code
    "stripeFcStart", "stripeFcSave",                                         # bank-link consent
    "getContactPhone", "setContactPhone", "backfillPhonesFromMyContacts", "bookPhonesPlan",
    "getDonationPan", "listDonationPans", "searchPrivateContacts",
    "setGrantBudgetCheck",          # FR's own attestation that a grant's line budgets match its MoU
    # A person's word that a flag does not apply, with their note (flag_suppressions.py): a chat must
    # not quietly switch the CRM's warnings off. Widen to a group only if the owner asks.
    "dontFlag", "setNotNeeded", "liftSuppression", "setFlagDefault", "dismissConcern",
    # The grant page's own dialogs. A chat makes the same changes with agentPatch (account, grant_code),
    # through the same code (grant_move.py), behind its money confirmation.
    "getGrantMove", "moveGrant", "getGrantCodeChange", "changeGrantCode",
})
GROUP_OF = {m: g for g, (_, _, _, ms) in GROUPS.items() for m in ms}

DDL = ("CREATE TABLE IF NOT EXISTS agent_permissions (grp TEXT, tier TEXT, allowed TEXT, "
       "updated_by TEXT, updated_at TEXT, PRIMARY KEY (grp, tier))")


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def grid() -> dict:
    """{group: {tier: bool}}: the defaults with every admin's change applied."""
    ensure_table()
    out = {g: {t: t in d for t in TIERS} for g, (_, _, d, _) in GROUPS.items()}
    with webdb._conn() as c:
        for g, t, a in c.execute("SELECT grp, tier, allowed FROM agent_permissions").fetchall():
            if g in out and t in out[g]:
                out[g][t] = a == "1"
    return out


def allowed(method: str, tier: str, plain_read: bool, current: dict | None = None) -> bool:
    """May someone of this tier call this method through the connector? plain_read: the method is
    a harmless read (agent_rpc decides), open to every tier. current: a grid() already read, so a
    caller checking every RPC reads the table once."""
    if method in NEVER:
        return False
    g = GROUP_OF.get(method)
    if g:
        return bool(tier) and (current or grid())[g][tier]
    return plain_read


def _require_admin(user):
    import server
    if not server._is_admin(user):
        raise PermissionError("Only an admin can see or change what Claude may do")


def getAgentPermissions(user):
    """The Claude permissions grid for the Team page: each group with its methods, defaults and
    current setting per tier, the locked rows, and who is in each tier now."""
    _require_admin(user)
    import agent_rpc
    import server
    g = grid()
    members = {t: [] for t in TIERS}
    for m in webdb.rows("team"):
        if (m.get("active") or "1") != "1" or str(m.get("archived") or "") == "1":
            continue
        t = agent_rpc.tier_of(m)
        if t:
            members[t].append(m.get("initials") or m.get("name") or "")
    return {"tiers": [{"key": t, "label": TIER_LABELS[t], "members": sorted(members[t])} for t in TIERS],
            "groups": [{"key": k, "label": lab, "blurb": blurb, "methods": sorted(ms),
                        "default": {t: t in d for t in TIERS}, "allowed": g[k]}
                       for k, (lab, blurb, d, ms) in GROUPS.items()],
            "locked": [{"label": "Reading", "blurb": "Every plain read: records, giving, events, search",
                        "allowed": True},
                       {"label": "Never", "blurb": "Team and permissions (this grid too), deploys, linking a "
                        "bank through Stripe, phone numbers, PANs, a private address book, FR's check of a grant's "
                        "line budgets against its MoU, the grant page's move and change-code dialogs (Claude previews and "
                        "confirms those changes its own way)",
                        "methods": sorted(NEVER & set(server.RPC)), "allowed": False}]}


def setAgentPermission(user, group, tier, on):
    """Turn one group on or off for one tier. Admins only, on the website only (NEVER)."""
    _require_admin(user)
    if group not in GROUPS:
        raise ValueError(f"no permission group {group!r}")
    if tier not in TIERS:
        raise ValueError(f"no tier {tier!r} (use {', '.join(TIERS)})")
    on = str(on).lower() in ("1", "true")
    before = grid()[group][tier]
    with webdb._conn() as c:
        c.execute("INSERT INTO agent_permissions (grp, tier, allowed, updated_by, updated_at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(grp, tier) DO UPDATE SET allowed=excluded.allowed, updated_by=excluded.updated_by, "
                  "updated_at=excluded.updated_at", (group, tier, "1" if on else "", user, webdb.now_iso()))
    if before != on:
        webdb.log_change("agent_permissions", f"{group}:{tier}", "edit", user,
                         [{"field": "allowed", "old": "1" if before else "", "new": "1" if on else ""}])
    return {"ok": True, "group": group, "tier": tier, "allowed": on}
