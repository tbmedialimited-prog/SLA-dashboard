# Setting up your SLA Dashboard on Replit

Follow these steps in order. **Total time: about 10 minutes.**

You don't need to install anything on your computer.

---

## Step 1 — Make a Replit account

1. Open **https://replit.com** in your browser.
2. Click **Sign up** (top right). Email and password is fine, or use Google.
3. Once signed in, you'll see your "Home" dashboard.

---

## Step 2 — Create a new Repl from these files

1. Click the **"+ Create Repl"** button (top right, blue/purple).
2. In the dialog that opens, look for a tab or link that says **"Import from upload"** or **"Import folder"**.
   - If you don't see it directly, click **"Import"** in the upper right of the dialog instead.
3. Drag the **`sla-dashboard-replit.zip`** file I provided into the upload area.
4. Give it a name — something like `sla-dashboard`. Leave language as auto-detect.
5. Click **Create** (or **Import**).

Replit will unzip the files and open the editor. You'll see a file tree on the left with folders like `app/` and files like `requirements.txt`, `start.sh`, `README.md`. That's correct.

---

## Step 3 — Add your secret credentials

This is the most important step. **Do NOT type credentials into the code.** Use Replit's built-in Secrets manager so they're encrypted.

1. In the left sidebar of Replit, look for a **🔒 lock icon** labelled **"Secrets"**. (On newer Replit, it may be under **Tools → Secrets**.)
2. Click it. You'll see an empty list and a form to add new secrets.
3. Add these one at a time. For each: click **"+ New Secret"**, type the key, paste the value, click **Add Secret**.

| Key (exactly this) | Value |
|---|---|
| `MINTSOFT_API_KEY` | Your Mintsoft API key |
| `DPD_USERNAME` | Your DPD Local username |
| `DPD_PASSWORD` | Your DPD Local password |
| `DPD_ACCOUNT_NUMBER` | Your DPD Local account number (e.g. `830567`) |

That's the minimum. Optional ones you can add later if you want to change defaults:

| Key | Default | What it does |
|---|---|---|
| `WAREHOUSE_CUTOFF_HOUR` | `13` | Cut-off hour (UK time, 24h) |
| `DPD_DELIVERY_SLA_DAYS` | `1` | Delivery target in working days |
| `INITIAL_BACKFILL_DAYS` | `90` | How far back to pull on first run |
| `SYNC_INTERVAL_MINUTES` | `15` | How often to sync |

---

## Step 4 — Run it

1. At the top of the Replit screen, click the big green **"Run"** button.
2. The first run takes **2-3 minutes** while Replit installs Python libraries. You'll see lots of text scrolling in the "Console" panel — this is normal.
3. When it's done, you'll see something like:
   ```
   INFO: Uvicorn running on http://0.0.0.0:8000
   ```
4. A small browser window ("Webview") opens inside Replit showing your dashboard. There's also a **URL** displayed at the top of the webview — that's your public link. Anyone with it can visit your dashboard.

---

## Step 5 — First sync

When the dashboard loads, click **"Sync now"** in the top right.

- The first sync pulls 90 days of orders from Mintsoft.
- It then looks up DPD tracking for any DPD orders.
- This takes a few minutes for a busy warehouse. The page will update once done.
- After this, the app re-syncs automatically every 15 minutes.

---

## Important: Free Replit "sleeps"

On the free plan, your Repl will **go to sleep** after about 30 minutes of no traffic. When you visit the URL after a sleep, it takes ~30 seconds to wake up. This is fine for occasional checking.

**While it's asleep, the background sync doesn't run** — so when you wake it up, it'll do a catch-up sync.

If you want it always-on and synced 24/7, upgrade to Replit Core (~$7/month) and turn on **"Always On"** for the Repl (in the Repl settings).

---

## If something goes wrong

**"Run" button doesn't do anything**
- Check the **Console** panel at the bottom for red error text. Common causes:
  - Missing secret — go back to Step 3 and double-check all four are added with the exact key names.

**"Mintsoft auth failed: 401"**
- Your `MINTSOFT_API_KEY` is wrong. Get it from Mintsoft → Settings → API Keys.

**"DPD Local auth failed: 401"**
- Wrong DPD username/password, OR you haven't changed your DPD password from the temporary one DPD sent you. Log into DPD Local's website/app, set a permanent password, and update the secret.

**"DPD Local auth failed: 403"**
- Your account doesn't have API access enabled yet. Call DPD Local on **0121 275 7336** and ask for API access to be turned on.

**Dashboard shows zero orders**
- Click "Sync now" — initial sync only happens after you trigger it.
- If sync runs but no orders appear, your date range might be wrong. Check the filter at the top of the dashboard.

**Mintsoft sync error: 404 on /api/Order/Search**
- Your Mintsoft tenant uses a different endpoint name. Open `app/mintsoft.py` in the Replit editor, find line ~108 (the `get_orders` method), and change `/api/Order/Search` to `/api/Order/Orders`. Click Run again.

---

## How to make changes later

The Replit editor lets you click any file in the left sidebar to edit it. After making changes, click "Run" again (it auto-restarts).

If you just want to change a setting (cutoff time, SLA target days, etc.), do it through **Secrets** — no code editing needed.
