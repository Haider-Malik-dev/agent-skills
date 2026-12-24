---
name: check-fixtures-for-real-data
description: Scan test fixtures, sample files, seeds, prompts and docs for personal data that looks real (emails, phone numbers, card numbers, IBANs, US social security numbers) and replace it with values reserved for examples. Use this before making a repo public, when adding fixtures copied from production or from a customer ticket, when writing sample data, and when someone asks whether a repo is safe to share.
---

# Check fixtures for real data

Sample data is often a real record with the name changed. Once pushed, it is in every clone, and
deleting the file does not remove it from the history.

## Steps

1. Run the script on the repo, or on the folders with samples:

   ```bash
   python <skill folder>/scripts/scan_fixtures.py .
   ```

   It skips values that cannot belong to anyone, such as `example.com` addresses and published test
   card numbers. The values it prints are masked. Keep them masked in your reply as well, because a
   chat or a CI log is one more copy.
2. Open each hit in its file. Many are harmless: a maintainer's address in `pyproject.toml`, or an id
   that happens to pass a checksum. Judge from the surroundings and say why.
3. Look for what the script cannot see: names with addresses, dates of birth, medical or claim notes,
   screenshots, and documents. Read free-text fixtures yourself.
4. Replace real values with reserved ones:

   | Kind | Use |
   | --- | --- |
   | Email | anything at `example.com`, `example.org` or a `.test` domain |
   | US phone | 555-0100 to 555-0199, with any area code |
   | UK phone | 07700 900000 to 07700 900999, or 020 7946 0000 to 020 7946 0999 |
   | Card | the payment provider's published test numbers, such as 4242 4242 4242 4242 |
   | US SSN | an area of 000 or 666, which are never issued |

   Run the tests again afterwards. Validation code may reject a reserved value.
5. If a real value was already committed, tell the user before doing anything about it. Rewriting
   history changes every commit id and breaks open branches, and someone may already have a copy.
   Whether to rewrite, and whether anyone has to be told, is their decision.

## Report

Say what was replaced, what was left and why, and what is still in the history. A clean scan means
these five kinds were not found, so do not describe the repo as free of personal data.
