"""Friday's portfolio backup in Google Drive: one JSON file, kept beside the local store. Standard library only.

- backup() writes the portfolio's exported content to the Drive file NAME. It never overwrites a backup with a higher
  revision than this computer last backed up: it returns "newer" and writes nothing (the user restores, or renames or
  deletes the file in Drive). It returns ("failed", message) rather than raising.
- remote() finds the backup file. restore() replaces the local store with it and returns the number of holdings.
- Every Drive call goes through google_auth (drive_find, drive_create, drive_update, drive_read).
"""

import google_auth
import portfolio_store

NAME = "Friday portfolio backup.json"
SAVED_TEXT = "Friday backed up the portfolio to Drive."
NEWER_TEXT = ("Drive has a newer portfolio backup than this computer, so Friday didn't change it. Restore it, or rename "
              "or delete the file in Drive yourself.")


def remote():
    """The backup file in Drive: {"id", "revision"} or None."""
    return google_auth.drive_find(NAME)


def backup():
    """(status, message): "saved", "newer" (nothing written) or "failed" (the reason, safe to show)."""
    try:
        found = remote()
        data = portfolio_store.export()
        revision = data["revision"]
        if found is not None and found["revision"] > portfolio_store.backup_revision():
            return "newer", NEWER_TEXT
        if found is None:
            google_auth.drive_create(NAME, data, revision)
        else:
            google_auth.drive_update(found["id"], data, revision)
        portfolio_store.mark_backed_up(revision)
    except (google_auth.GoogleError, portfolio_store.StoreError) as error:
        return "failed", str(error)
    return "saved", SAVED_TEXT


def restore():
    """Replaces the local portfolio with the Drive backup and returns the number of holdings restored. Raises
    portfolio_store.StoreError when there is no backup or it is damaged, and GoogleError when Drive can't be reached."""
    found = remote()
    if found is None:
        raise portfolio_store.StoreError("Friday found no portfolio backup in Drive.")
    portfolio_store.restore(google_auth.drive_read(found["id"]))
    return len(portfolio_store.holdings())
