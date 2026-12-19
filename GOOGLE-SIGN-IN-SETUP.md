# Setting up Google Sign-In for RiskSight

RiskSight is behind a login. Email + password sign-up works straight away. To also offer "Continue with Google", you need a free Google OAuth Client ID (not an API key) once. Until then the Google button is greyed out with a note.

1. Open https://console.cloud.google.com/ and create a project (top bar > project picker > New project), or pick an existing one.
2. Go to **APIs & Services > OAuth consent screen** (called **Google Auth Platform > Branding** in newer consoles).
   - User type: **External**. App name: RiskSight. Add your email as support and developer contact. Save.
   - Under **Audience** (or **Test users**), add every Gmail address that should be able to sign in while the app is in "Testing" mode.
   - Scopes: the defaults (`openid`, `email`, `profile`) are all RiskSight uses. No verification is needed for them.
3. Go to **APIs & Services > Credentials > Create credentials > OAuth client ID** (or **Google Auth Platform > Clients > Create client**).
   - Application type: **Web application**. Name: RiskSight local.
   - **Authorized JavaScript origins**: add both
     - `http://localhost:8000`
     - `http://127.0.0.1:8000`
   - **Authorized redirect URIs**: leave empty. The sign-in popup uses Google's `postmessage` flow, which needs none.
   - Click **Create**. Copy the **Client ID** and **Client secret**.
4. In the `edi-app` folder, open `.env` (run.bat / run.sh create it from `.env.example` the first time) and paste:
   ```
   GOOGLE_CLIENT_ID=1234567890-abc...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-...
   ```
5. Restart the server (close the window and run `run.bat` or `./run.sh` again), then open **http://localhost:8000**.
   Use exactly that address (or http://127.0.0.1:8000); any other origin will be refused by Google.

New origins can take a few minutes to start working after you save them in Google Cloud Console.
If you later host the app elsewhere, add that site's origin (for example `https://risksight.example.com`) to the same list.

## How it works
- "Continue with Google" opens Google's account chooser every time (`prompt: "select_account"`).
- The server swaps the one-time code for an ID token, verifies its signature, audience and expiry with `google-auth`,
  and keys all your data (portfolios, assets, settings, reports, where you left off) to your Google account id (`sub`).
- Log out saves where you were, ends the session and resets Google auto-select. Your data stays in `data/riskapp.db`.
- The first Google account that signs in takes over any portfolios created before sign-in was added.
  Every other new account starts with an empty "My portfolio".
- Keep `.env` private: it holds the client secret.
