# When the CRM is updating

Now and then a new version of the CRM goes out. While it does, the CRM pauses for a minute or
two, and you see **Updating the CRM** in place of the page.

## What you see

- **Updating the CRM.** A new version is going out. The page underneath stays as it was,
  including a form you were filling in, but you can't click on it until the update is done.
- **The CRM is restarting.** The server is starting up again, usually for 20 seconds to 3
  minutes. You can also see this without an update, if the CRM restarts for another reason.
- **This one is taking longer than usual.** Added after six minutes. Leave the page open: it
  keeps checking.

When the new version is ready, the page **reloads by itself** and you are back where you were,
on the same page.

## Your unsaved work

Nothing you have typed is thrown away:

- While the CRM is updating, **saves wait**. If you press Save at that moment, the change is not
  saved and you are told so. Press Save again once the update is done.
- If a form still has something you typed in it when the update finishes, the page does **not**
  reload. A bar at the bottom says *The CRM has been updated. Save what you are working on, then
  reload*, with a **Reload** button. Save your change first, then press Reload.

Reading keeps working during the update: lists and pages you already have open stay as they are.
Edits from Claude through the connector wait too.

## If it doesn't come back

An update normally takes a few minutes. The pause lifts by itself after 20 minutes even if an
update goes wrong, so it can never lock you out. If the CRM is still not answering after that,
tell an admin.

A page opened for the first time during the restart (a new tab, a link from an email) shows a
Cloudflare error page instead, because there is no CRM to answer yet. Wait a minute and refresh.

## For admins

Every update pauses the CRM the same way, however it is started: from **Settings & cleanup →
Deploy**, from a laptop, or from a Claude session. The staging copy pauses the same way during
a staging deploy.
