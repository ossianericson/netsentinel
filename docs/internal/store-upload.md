# Sending a release to the Microsoft Store from GitHub

`.github/workflows/store-upload.yml` starts an update of the Store app (`9NZ124C7HJWS`), uploads the MSIX of a
published release, puts in "Description" and "What's new" from `assets/store/partner-center-listing.md` and
hands it in for certification. 25 % of the users get it first. **It cannot publish**: the job waits for your
approval, and after certification the update waits until you press "Publish now" in Partner Center.

## Set up once

**Partner Center → gear icon → Account settings**

1. *Tenants*: link your Microsoft Entra tenant, or create one there.
2. *User management → Microsoft Entra applications*: create `NetSentinel GitHub`, role **Manager**.
3. Open it, copy *Tenant ID* and *Client ID*, press *Add new key* and copy the key (shown once).
4. *Identifiers*: copy the *Seller ID*.

**GitHub → Settings → Environments → New environment `store`**

5. Tick *Required reviewers*, add yourself, save. Without this, every branch of this repository could use the key.
   Leave *Prevent self-review* off, or you cannot approve your own upload.
6. Add four environment secrets: `AZURE_AD_TENANT_ID`, `AZURE_AD_APPLICATION_CLIENT_ID`,
   `AZURE_AD_APPLICATION_SECRET`, `SELLER_ID`.

The key expires. When "Sign in to Partner Center" fails one day, make a new key and replace the third secret.

## For each release

1. Partner Center: no update may be open that was started by hand. Delete it there; Microsoft's API cannot.
2. GitHub → Actions → "Microsoft Store upload" → *Run workflow* → the version. (Or push a commit to the branch
   `store-upload`: it sends the version of that commit.)
3. Approve the run ("Review deployments").
4. Do not change the update in Partner Center while it is in certification.
5. After certification: Partner Center → *Publish now*. Later raise the rollout to 100 % there.

New pictures are not part of this; they are still uploaded by hand.

## If it stops

| Step | What it means |
|---|---|
| Is everything there? | A secret is missing; the line names it |
| Sign in to Partner Center | Wrong or expired key, or the application does not have the role Manager |
| Start the update … | An update started by hand is still open (delete it), or the app's price is set per market: add `--priceId Free` to `msstore publish` |
| Hand it in for certification | Partner Center found an error; the lines above name it |

Checked on 2026-12-24 with the real package of v2.9.1 and a stand-in for the Store
(`tests/test_store_upload.py` covers the script and the guards). The first real run is still to come.
