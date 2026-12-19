// auth.js — login gate, public homepage, Google Sign-In (account chooser), email + password, and logout.
// Nothing in the dashboard is shown or loaded until /api/auth/me confirms a session.
const Auth = {
  user: null,
  config: null,

  show(which) {            // 'boot' | 'login' | 'app'
    $('#boot').hidden = which !== 'boot';
    $('#login').hidden = which !== 'login';
    $('#app').hidden = which !== 'app';
  },

  // Google's script is loaded async in index.html; wait for it (max 10 s).
  gis() {
    return new Promise((resolve, reject) => {
      const t0 = Date.now();
      (function wait() {
        if (window.google && google.accounts && google.accounts.oauth2) return resolve(google.accounts);
        if (Date.now() - t0 > 10000) return reject(new Error('Could not load Google Sign-In. Check your internet connection or ad blocker.'));
        setTimeout(wait, 100);
      })();
    });
  },

  loginError(msg) { const b = $('#loginErr'); b.textContent = msg || ''; b.hidden = !msg; },

  mode: 'signin',

  // Switch the card between "Sign in" and "Create account".
  setMode(mode) {
    this.mode = mode;
    const up = mode === 'signup';
    $('#tabSignin').setAttribute('aria-selected', !up);
    $('#tabSignup').setAttribute('aria-selected', up);
    $('#authTitle').textContent = up ? 'Create your account' : 'Welcome back';
    $('#authSub').textContent = up ? 'Free and private. Your portfolios are saved to your account.' : 'Sign in to see your portfolios and pick up where you left off.';
    $('#nameFld').hidden = !up;
    $('#pwHint').hidden = !up;
    $('#authPassword').autocomplete = up ? 'new-password' : 'current-password';
    $('#authSubmit').textContent = up ? 'Create account' : 'Sign in';
    this.loginError('');
  },

  async showLogin() {
    this.user = null;
    this.show('login');
    document.title = 'RiskSight · AI portfolio risk analysis';
    document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => this.setMode(b.dataset.mode));
    document.querySelectorAll('[data-auth]').forEach(b => b.onclick = () => {
      this.setMode(b.dataset.auth);
      $('#authCard').scrollIntoView({ behavior: 'smooth', block: 'center' });
      (this.mode === 'signup' ? $('#authName') : $('#authEmail')).focus({ preventScroll: true });
    });
    document.querySelectorAll('[data-scroll]').forEach(b => b.onclick = () => $('#' + b.dataset.scroll).scrollIntoView({ behavior: 'smooth' }));
    $('#pwToggle').onclick = () => {
      const i = $('#authPassword'), show = i.type === 'password';
      i.type = show ? 'text' : 'password';
      $('#pwToggle').textContent = show ? 'Hide' : 'Show';
      $('#pwToggle').setAttribute('aria-label', show ? 'Hide password' : 'Show password');
    };
    $('#authForm').onsubmit = e => { e.preventDefault(); this.submitEmail(); };
    this.setMode(this.mode);

    const btn = $('#googleBtn'), note = $('#googleNote');
    try { this.config = this.config || await API.get('/api/auth/config'); }
    catch (e) { this.loginError(e.message); btn.disabled = true; $('#authSubmit').disabled = true; if (!e.status) this.waitForServer(); return; }
    if (!this.config.configured) {
      btn.disabled = true;
      note.hidden = false;
      note.textContent = 'This is the demo: Google sign-in works only in the full app. Use any email and password here.';
      return;
    }
    btn.onclick = () => this.signIn();
  },

  // Email + password: create an account or sign in.
  async submitEmail() {
    const email = $('#authEmail').value.trim(), password = $('#authPassword').value, up = this.mode === 'signup';
    if (!email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { this.loginError('Please enter a valid email address.'); $('#authEmail').focus(); return; }
    if (!password) { this.loginError('Please enter your password.'); $('#authPassword').focus(); return; }
    if (up && password.length < 8) { this.loginError('Use at least 8 characters for your password.'); $('#authPassword').focus(); return; }
    const sub = $('#authSubmit');
    sub.disabled = true; this.loginError('');
    try {
      const body = up ? { name: $('#authName').value.trim(), email, password } : { email, password };
      const r = await API.request(up ? '/api/auth/signup' : '/api/auth/login', { method: 'POST', body: JSON.stringify(body),
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XmlHttpRequest' } });
      $('#authPassword').value = '';
      this.enter(r.user, r.state);
    } catch (e) { this.loginError(e.message); }
    finally { sub.disabled = false; }
  },

  // Opens Google's popup. prompt: 'select_account' makes Google always show the account chooser.
  async signIn() {
    const btn = $('#googleBtn');
    this.loginError('');
    btn.disabled = true;
    try {
      const accounts = await this.gis();
      const client = accounts.oauth2.initCodeClient({
        client_id: this.config.google_client_id,
        scope: 'openid email profile',
        ux_mode: 'popup',
        prompt: 'select_account',
        callback: r => this.finish(r),
        error_callback: e => { btn.disabled = false; if (e && e.type !== 'popup_closed') this.loginError('Google sign-in was interrupted. Please try again.'); },
      });
      client.requestCode();
    } catch (e) { this.loginError(e.message); btn.disabled = false; }
  },

  // The popup returned a one-time code: the server swaps it for a verified Google ID token.
  async finish(resp) {
    const btn = $('#googleBtn');
    if (resp.error) { this.loginError('Google sign-in was cancelled.'); btn.disabled = false; return; }
    this.show('boot');
    try {
      const r = await API.request('/api/auth/google', { method: 'POST', body: JSON.stringify({ code: resp.code }),
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XmlHttpRequest' } });
      this.enter(r.user, r.state);
    } catch (e) { this.show('login'); this.loginError(e.message); btn.disabled = false; }
  },

  enter(user, state) {
    this.user = user;
    $('#userName').textContent = user.name || user.email;
    $('#userEmail').textContent = user.email;
    $('#userCard').title = `${user.name} · ${user.email}`;
    const pic = $('#userPic'), ini = $('#userInitials');
    ini.textContent = (user.name || user.email || '?').trim().charAt(0).toUpperCase();
    pic.hidden = !user.picture; ini.hidden = !!user.picture;
    if (user.picture) { pic.src = user.picture; pic.onerror = () => { pic.hidden = true; ini.hidden = false; }; }
    $('#logoutBtn').onclick = () => this.logout();
    this.show('app');
    startApp(state || {});
  },

  // Save where the user is, end the session (saved data stays in the database), reset Google
  // auto-select so the next sign-in shows the account chooser again, and reload to the login screen.
  async logout() {
    $('#logoutBtn').disabled = true;
    await S.saveState(true);
    try { await API.post('/api/auth/logout'); } catch (e) { /* the reload below still shows the login screen */ }
    try {
      const accounts = await Promise.race([this.gis(), new Promise((_, rej) => setTimeout(rej, 2000))]);
      accounts.id.initialize({ client_id: this.config ? this.config.google_client_id : '' });
      accounts.id.disableAutoSelect();
    } catch (e) { /* Google script unavailable: nothing to reset */ }
    location.replace(location.pathname);      // full reload: no previous user's data stays in memory
  },

  // Server not reachable: check every 3 s and reload by itself as soon as it is back.
  waitForServer() {
    if (this._waiting || location.protocol === 'file:') return;
    this._waiting = setInterval(async () => {
      try { const r = await fetch('/api/health', { cache: 'no-store' }); if (r.ok) location.reload(); } catch (e) { /* still down */ }
    }, 3000);
  },

  sessionLost() { if (this.user) { this.user = null; location.replace(location.pathname); } },

  async init() {
    this.show('boot');
    try {
      this.config = await API.get('/api/auth/config');
      const r = await fetch('/api/auth/me');
      if (r.ok) { const me = await r.json(); return this.enter(me.user, me.state); }
    } catch (e) { /* fall through to the login screen, which shows the error */ }
    this.showLogin();
  },
};
window.Auth = Auth;
Auth.init();
