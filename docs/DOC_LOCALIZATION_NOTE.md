# Documentation localization note — November 30, 2026

**Basis:** the locally accessible `HSE_ESG_V6_FULL_WINDOWS_PRESCALE_RC_HOLD_20261122.zip`, not an authenticated fetch of the current private GitHub branch.

Within that checkpoint, the 45 top-level/active Markdown pages inventoried in `DOC_LANGUAGE_AUDIT_SNAPSHOT.csv` included 39 containing at least one Cyrillic character. This is a **Cyrillic presence** check, not a count of fully Russian-language documents. Historical `docs/history` entries were intentionally excluded from this active-page count.

The current patch adds **12 English operator guide editions**, an English navigation index, an English proposed root README, a before/after feature matrix, GitHub-rendered Mermaid architecture diagrams and an explicit testing/evidence status page. Existing Russian runbooks/reports are preserved because they are historical or detailed technical evidence.

**Outstanding localization, not silently claimed as complete:** long historical `reports/*_RU.md`, release-specific HOTFIX revalidation instructions, description authorization design proposals, some root status/changelog entries and historical `docs/history/**` Markdown. Translate them only from the actual checked-out HEAD, preserving dates, source contracts, operational warnings and proof status. Do not delete the originals during a documentation-only change.

The installer is add-only by default and adds an English entry link to the current README. For complete conversion of the current repository to English primary documentation, use the optional README replacement switch after reviewing the diff. This is not a request to change implementation code.
