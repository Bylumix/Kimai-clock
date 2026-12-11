class KimaiClockPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._screen = "home";
    this._action = "";
    this._profile = null;
    this._pin = "";
    this._error = "";
    this._busy = false;
    this._result = null;
    this._renderedScreen = null;
    this._returnTimer = null;
    this._clockTimer = null;
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  set panel(panel) {
    this._panel = panel;
    this._render();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._render();
  }

  connectedCallback() {
    this._clockTimer = window.setInterval(() => this._updateClock(), 1000);
  }

  disconnectedCallback() {
    window.clearInterval(this._clockTimer);
    window.clearTimeout(this._returnTimer);
  }

  _escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[char]);
  }

  _formatDuration(seconds) {
    const minutes = Math.max(0, Math.floor(Number(seconds || 0) / 60));
    return `${Math.floor(minutes / 60)} Std. ${String(minutes % 60).padStart(2, "0")} Min.`;
  }

  _formatTime(value) {
    if (!value) return "–";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "–" : date.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  }

  _getState() {
    const entityId = this._panel?.config?.entity_id || "sensor.kimai_stempeluhr_status";
    return this._hass?.states?.[entityId];
  }

  _getProfiles() {
    const profiles = this._getState()?.attributes?.profiles;
    return Array.isArray(profiles) ? profiles : [];
  }

  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const state = this._getState();
    const profiles = this._getProfiles();
    const serviceReady = state?.state === "Bereit";
    const screenChanged = this._renderedScreen !== this._screen;
    const errorDetail = state?.attributes?.last_error || (state
      ? "Der Statussensor hat keine Detailmeldung geliefert."
      : "Der Statussensor sensor.kimai_stempeluhr_status ist in Home Assistant nicht verfügbar.");
    const now = new Date();
    const today = now.toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "long", year: "numeric" });
    const topbar = `
      <header class="topbar">
        <div class="brand-mark">K</div>
        <div class="brand-copy"><strong>Stempeluhr</strong><span>ZEITERFASSUNG</span></div>
        <div class="connection ${serviceReady ? "online" : "offline"}"><i></i>${serviceReady ? "Kimai verbunden" : "Verbindung prüfen"}</div>
      </header>`;

    let content = "";
    if (this._screen === "home") {
      content = `
        <main class="home-view">
          <div class="clock-block">
            <div class="time" id="clock-now">${now.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}<small>${String(now.getSeconds()).padStart(2, "0")}</small></div>
            <div class="date" id="clock-date">${this._escape(today)}</div>
          </div>
          <div class="active-summary">${this._activeSummary(profiles)}</div>
          <div class="action-grid">
            <button class="action-card come" data-action="clock_in" ${!serviceReady || profiles.length === 0 ? "disabled" : ""}>
              <span class="action-icon">⇥</span><strong>KOMMEN</strong><small>Arbeitsbeginn erfassen</small>
            </button>
            <button class="action-card leave" data-action="clock_out" ${!serviceReady || profiles.length === 0 ? "disabled" : ""}>
              <span class="action-icon">⇥</span><strong>GEHEN</strong><small>Feierabend erfassen</small>
            </button>
          </div>
          ${profiles.length === 0 ? `<p class="empty-note">Noch keine Mitarbeiterprofile eingerichtet. Ein Admin kann sie unter <b>Einstellungen → Geräte & Dienste → Kimai Stempeluhr → Optionen</b> hinzufügen.</p>` : ""}
          ${!serviceReady ? `<p class="empty-note">Kimai ist nicht erreichbar. Bitte Verbindung und API-Rechte in den Integrationsoptionen prüfen.</p>` : ""}
          ${!serviceReady ? `<details class="error-detail" open><summary>Verbindungsfehler im Detail</summary><pre>${this._escape(errorDetail)}</pre><small>Die Stempeluhr prüft die Verbindung automatisch erneut.</small></details>` : ""}
        </main>`;
    } else if (this._screen === "select") {
      content = this._renderProfiles(profiles);
    } else if (this._screen === "pin") {
      content = this._renderPin();
    } else {
      content = this._renderResult();
    }

    this.shadowRoot.innerHTML = `
      <style>${this._styles()}</style>
      <div class="shell">${topbar}<section class="stage${screenChanged ? " stage-enter" : ""}">${content}</section><footer>Kimai Stempeluhr <span>•</span> Home Assistant</footer></div>`;
    this._renderedScreen = this._screen;
    this._bindActions();
  }

  _activeSummary(profiles) {
    const active = profiles.filter((profile) => profile.active);
    if (!active.length) return `<div class="shift-pill idle"><span></span>Aktuell ist niemand eingestempelt</div>`;
    const names = active.map((profile) => this._escape(profile.name)).join(", ");
    return `<div class="shift-pill working"><span></span>Aktiv: ${names}</div>`;
  }

  _renderProfiles(profiles) {
    const actionLabel = this._action === "clock_in" ? "KOMMEN" : "GEHEN";
    const items = profiles.map((profile) => `
      <button class="profile" data-profile="${this._escape(profile.user_id)}">
        <span class="avatar">${this._escape(profile.initials || "?")}</span>
        <span class="profile-copy"><strong>${this._escape(profile.name)}</strong><small>${profile.active ? `Eingestempelt seit ${this._formatTime(profile.active_timesheets?.[0]?.begin)}` : "PIN erforderlich"}</small></span>
        <span class="profile-state ${profile.active ? "is-active" : ""}">${profile.active ? "AKTIV" : ""}</span>
      </button>`).join("");
    return `
      <main class="flow-view">
        <div class="flow-heading"><div><span class="eyebrow">${actionLabel}</span><h1>Mitarbeiter wählen</h1><p>Tippe auf dein Profil, um fortzufahren.</p></div><button class="text-button" data-back>Abbrechen</button></div>
        <div class="profiles">${items || `<p class="empty-note">Keine Mitarbeiterprofile eingerichtet.</p>`}</div>
      </main>`;
  }

  _renderPin() {
    const initials = this._escape(this._profile?.initials || "?");
    const name = this._escape(this._profile?.name || "");
    const dots = Array.from({ length: 4 }, (_, index) => `<i class="pin-dot ${index < this._pin.length ? "filled" : ""}"></i>`).join("");
    const digits = [1, 2, 3, 4, 5, 6, 7, 8, 9].map((number) => `<button class="key" data-digit="${number}" ${this._busy ? "disabled" : ""}>${number}</button>`).join("");
    return `
      <main class="pin-view">
        <div class="pin-person"><span class="avatar">${initials}</span><div><strong>${name}</strong><small>Bitte persönlichen Code eingeben</small></div></div>
        <div class="pin-dots" aria-label="${this._pin.length} von 4 Ziffern">${dots}</div>
        ${this._error ? `<p class="error-message">${this._escape(this._error)}</p>` : ""}
        <div class="keypad">${digits}<button class="key secondary" data-back>Zurück</button><button class="key" data-digit="0" ${this._busy ? "disabled" : ""}>0</button><button class="key secondary" data-delete aria-label="Letzte Ziffer löschen">⌫</button></div>
        ${this._busy ? `<p class="busy">Kimai wird aktualisiert …</p>` : ""}
      </main>`;
  }

  _renderResult() {
    const result = this._result || {};
    const success = result.success;
    const isIn = this._action === "clock_in";
    const title = success ? (isIn ? "Willkommen!" : "Schönen Feierabend!") : "Buchung fehlgeschlagen";
    const message = success ? `${this._escape(this._profile?.name || "")} – ${isIn ? "Kommen" : "Gehen"} erfasst um ${this._formatTime(new Date().toISOString())} Uhr` : this._escape(result.message || "Bitte erneut versuchen.");
    const details = success && !isIn ? `
      <div class="summary-box">
        <div><span>Kommen</span><strong>${this._formatTime(this._result?.begin)}</strong></div>
        <div><span>Gehen</span><strong>${this._formatTime(new Date().toISOString())}</strong></div>
        <div class="total"><span>Arbeitszeit heute</span><strong>${this._formatDuration(this._profile?.today_seconds)}</strong></div>
      </div>` : "";
    return `
      <main class="result-view">
        <div class="result-icon ${success ? (isIn ? "green" : "red") : "failed"}">${success ? "✓" : "!"}</div>
        <h1>${title}</h1><p>${message}</p>${details}
        <button class="done-button" data-done>Fertig</button>
        <small class="auto-return">Diese Ansicht kehrt nach 7 Sekunden zurück.</small>
      </main>`;
  }

  _bindActions() {
    this.shadowRoot.querySelectorAll("[data-action]").forEach((button) => button.addEventListener("click", () => {
      this._action = button.dataset.action;
      this._screen = "select";
      this._error = "";
      this._render();
    }));
    this.shadowRoot.querySelectorAll("[data-profile]").forEach((button) => button.addEventListener("click", () => {
      this._profile = this._getProfiles().find((profile) => String(profile.user_id) === button.dataset.profile) || null;
      if (!this._profile) return;
      this._pin = "";
      this._error = "";
      this._screen = "pin";
      this._render();
    }));
    this.shadowRoot.querySelectorAll("[data-digit]").forEach((button) => button.addEventListener("click", () => this._enterDigit(button.dataset.digit)));
    this.shadowRoot.querySelector("[data-delete]")?.addEventListener("click", () => {
      if (!this._busy) { this._pin = this._pin.slice(0, -1); this._error = ""; this._render(); }
    });
    this.shadowRoot.querySelectorAll("[data-back]").forEach((button) => button.addEventListener("click", () => {
      this._screen = this._screen === "pin" ? "select" : "home";
      this._pin = "";
      this._error = "";
      this._render();
    }));
    this.shadowRoot.querySelector("[data-done]")?.addEventListener("click", () => this._reset());
  }

  _enterDigit(digit) {
    if (this._busy || this._pin.length >= 4) return;
    this._pin += String(digit);
    this._error = "";
    if (this._pin.length === 4) {
      this._submitPin();
      return;
    }
    this._render();
  }

  async _submitPin() {
    if (!this._hass || !this._profile) return;
    const pin = this._pin;
    const profile = this._profile;
    const before = profile.active_timesheets?.[0]?.begin || null;
    this._busy = true;
    this._render();
    try {
      await this._hass.callService("kimai_clock", this._action, {
        profile_id: String(profile.user_id),
        pin,
      });
      const fresh = this._getProfiles().find((item) => String(item.user_id) === String(profile.user_id));
      if (fresh) this._profile = fresh;
      this._result = { success: true, begin: before };
      this._screen = "result";
      this._busy = false;
      this._render();
      window.clearTimeout(this._returnTimer);
      this._returnTimer = window.setTimeout(() => this._reset(), 7000);
    } catch (error) {
      this._busy = false;
      this._pin = "";
      this._error = error?.message || "Die Buchung konnte nicht gespeichert werden.";
      this._render();
    }
  }

  _reset() {
    window.clearTimeout(this._returnTimer);
    this._screen = "home";
    this._action = "";
    this._profile = null;
    this._pin = "";
    this._error = "";
    this._result = null;
    this._busy = false;
    this._render();
  }

  _updateClock() {
    if (!this.shadowRoot) return;
    const now = new Date();
    const time = this.shadowRoot.querySelector("#clock-now");
    const date = this.shadowRoot.querySelector("#clock-date");
    if (time) time.innerHTML = `${now.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}<small>${String(now.getSeconds()).padStart(2, "0")}</small>`;
    if (date) date.textContent = now.toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "long", year: "numeric" });
  }

  _styles() {
    return `
      @keyframes screen-in{from{opacity:0;transform:translateY(12px) scale(.99)}to{opacity:1;transform:translateY(0) scale(1)}}
      @keyframes card-in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}
      @keyframes pin-in{from{opacity:.55;transform:scale(.7)}to{opacity:1;transform:scale(1)}}
      @keyframes icon-in{0%{opacity:0;transform:scale(.72)}70%{opacity:1;transform:scale(1.08)}100%{transform:scale(1)}}
      @keyframes feedback-in{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:translateY(0)}}
      .stage.stage-enter>main{animation:screen-in 260ms cubic-bezier(.2,.75,.25,1) both}
      .stage.stage-enter .profile{animation:card-in 240ms ease-out both}
      .stage.stage-enter .profile:nth-child(2){animation-delay:35ms}.stage.stage-enter .profile:nth-child(3){animation-delay:70ms}.stage.stage-enter .profile:nth-child(4){animation-delay:105ms}.stage.stage-enter .profile:nth-child(5){animation-delay:140ms}.stage.stage-enter .profile:nth-child(6){animation-delay:175ms}
      .pin-dot.filled{animation:pin-in 150ms ease-out both}.error-message{animation:feedback-in 180ms ease-out both}.result-icon{animation:icon-in 340ms cubic-bezier(.2,.8,.25,1) both}
      .stage .action-card:active:not(:disabled),.stage .profile:active:not(:disabled),.key:active:not(:disabled),.text-button:active,.done-button:active{transform:scale(.97)}
      .key{transition:transform 120ms ease,filter 150ms ease,background-color 150ms ease}.text-button,.done-button{transition:transform 120ms ease,filter 150ms ease}.text-button:hover,.done-button:hover{filter:brightness(1.12)}
      @media(prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important;scroll-behavior:auto!important}}
      .error-detail{max-width:760px;margin:18px auto 0;text-align:left;border:1px solid #ff716e55;border-radius:12px;background:#ff716e0b;padding:12px 15px;color:#e5edf6}.error-detail summary{cursor:pointer;font-weight:700;color:#ffaaa7}.error-detail pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:#f0d7d6;margin:11px 0}.error-detail small{color:#aebdd0}
      :host{display:block;min-height:100%;color:var(--primary-text-color,#f3f5fa);font-family:Roboto,"Helvetica Neue",Arial,sans-serif;background:var(--primary-background-color,#131923)}
      *{box-sizing:border-box} .shell{min-height:100vh;padding:0 clamp(18px,4vw,60px) 18px;background:radial-gradient(ellipse at 50% 30%,rgba(49,77,111,.35),transparent 52%),linear-gradient(145deg,#141b27,#1b2635 55%,#111722);display:flex;flex-direction:column}
      .topbar{height:82px;display:flex;align-items:center;gap:14px;border-bottom:1px solid rgba(255,255,255,.09);flex:none}.brand-mark{width:39px;height:39px;border-radius:12px;background:linear-gradient(145deg,#03a9f4,#1e70d2);display:grid;place-items:center;font-size:21px;font-weight:800;box-shadow:0 6px 20px #0004}.brand-copy{display:flex;flex-direction:column;gap:2px}.brand-copy strong{font-size:17px;letter-spacing:.01em}.brand-copy span,.eyebrow{font-size:10px;font-weight:700;letter-spacing:.18em;color:#93a9c5}.connection{margin-left:auto;display:flex;align-items:center;gap:8px;font-size:12px;color:#b8c5d6}.connection i,.shift-pill span{width:8px;height:8px;border-radius:50%;background:#32c979;box-shadow:0 0 12px #32c97966}.connection.offline i{background:#ff716e;box-shadow:0 0 12px #ff716e66}
      .stage{flex:1;display:grid;place-items:center;padding:clamp(22px,5vh,56px) 0}.home-view,.flow-view,.pin-view,.result-view{width:min(920px,100%);margin:auto}.home-view{text-align:center}.clock-block{margin:0 auto 28px}.time{font-size:clamp(74px,12vw,142px);line-height:1;font-weight:650;letter-spacing:-.07em;font-variant-numeric:tabular-nums;color:#f2f7ff;text-shadow:0 8px 40px #94b9ed35}.time small{font-size:.25em;letter-spacing:0;vertical-align:baseline;margin-left:10px;color:#a8bed7}.date{text-transform:capitalize;color:#b5c5d8;font-size:16px;margin-top:12px}.shift-pill{width:max-content;max-width:100%;padding:10px 16px;border:1px solid rgba(255,255,255,.1);border-radius:999px;margin:0 auto 34px;display:flex;align-items:center;gap:9px;color:#c3d0e0;font-size:13px;background:#ffffff08}.shift-pill.idle span{background:#74849a;box-shadow:none}.shift-pill.working{border-color:#29c37c55;color:#d4f5e4}.action-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;max-width:750px;margin:auto}.action-card{min-height:178px;border:1px solid;border-radius:20px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:9px;color:#f4f7fb;cursor:pointer;transition:transform .15s,filter .15s;box-shadow:0 15px 40px #0002}.action-card:hover:not(:disabled){transform:translateY(-3px);filter:brightness(1.13)}.action-card:disabled{opacity:.42;cursor:not-allowed}.action-card.come{background:linear-gradient(140deg,rgba(26,144,99,.27),rgba(40,74,114,.38));border-color:#52ce9b66}.action-card.leave{background:linear-gradient(140deg,rgba(173,68,67,.29),rgba(74,70,91,.45));border-color:#ef817666}.action-icon{font-size:34px;line-height:1;color:#53d18f}.leave .action-icon{color:#ff6969;transform:scaleX(-1)}.action-card strong{font-size:23px;letter-spacing:.04em}.action-card small{font-size:13px;color:#c2cedc}.empty-note{color:#bac7d7;line-height:1.55;text-align:center;margin:24px auto 0;max-width:640px;font-size:14px}
      .flow-view{max-width:830px}.flow-heading{display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:24px;gap:18px}.flow-heading h1{font-size:clamp(25px,4vw,35px);margin:7px 0}.flow-heading p{margin:0;color:#aebdd0}.text-button{background:#ffffff08;color:#d9e3f0;border:1px solid #ffffff20;border-radius:11px;padding:11px 17px;font-size:14px;cursor:pointer}.profiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px}.profile{display:flex;align-items:center;text-align:left;gap:12px;padding:15px 13px;background:linear-gradient(135deg,#29364a,#253246);border:1px solid #ffffff17;border-radius:15px;color:#f5f8fc;cursor:pointer;min-height:76px;box-shadow:0 8px 22px #0002}.profile:hover{border-color:#4db4ff;transform:translateY(-1px)}.avatar{width:42px;height:42px;border-radius:13px;flex:none;display:grid;place-items:center;background:linear-gradient(145deg,#08b9a2,#1284cb);color:#fff;font-weight:800;font-size:15px;box-shadow:0 5px 16px #0003}.profile:nth-child(3n+2) .avatar{background:linear-gradient(145deg,#138cdf,#2863cd)}.profile:nth-child(3n) .avatar{background:linear-gradient(145deg,#ffb34b,#f17a3e)}.profile:nth-child(4n) .avatar{background:linear-gradient(145deg,#ac72fa,#7657d9)}.profile:nth-child(5n) .avatar{background:linear-gradient(145deg,#ed75b3,#d250a0)}.profile-copy{display:flex;flex-direction:column;gap:4px;min-width:0}.profile-copy strong{font-size:14px;overflow-wrap:anywhere}.profile-copy small{color:#afbed0;font-size:11px}.profile-state{font-size:9px;letter-spacing:.1em;color:#78d5a5;margin-left:auto}.profile-state:not(.is-active){display:none}
      .pin-view{max-width:420px;display:flex;flex-direction:column;align-items:center}.pin-person{display:flex;align-items:center;gap:13px;margin:0 0 24px}.pin-person .avatar{width:50px;height:50px}.pin-person div{display:flex;flex-direction:column;gap:5px}.pin-person strong{font-size:19px}.pin-person small{color:#aebdd0;font-size:13px}.pin-dots{display:flex;gap:12px;margin:0 0 15px}.pin-dot{width:13px;height:13px;border-radius:50%;border:1.5px solid #91a6bf}.pin-dot.filled{background:#49b6f5;border-color:#49b6f5;box-shadow:0 0 13px #49b6f577}.error-message{margin:0 0 13px;color:#ff8583;text-align:center;font-size:13px}.keypad{width:min(100%,310px);display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.key{height:56px;border:1px solid #ffffff15;background:linear-gradient(145deg,#2c3b50,#283449);border-radius:13px;color:#f4f7fc;font-size:22px;font-weight:600;cursor:pointer;touch-action:manipulation}.key:hover:not(:disabled){background:#3a4d66}.key:disabled{opacity:.65}.key.secondary{font-size:14px;color:#c3d0df}.busy{font-size:13px;color:#aebdd0;margin:13px 0 0}
      .result-view{text-align:center;max-width:560px;display:flex;flex-direction:column;align-items:center}.result-icon{width:76px;height:76px;border-radius:50%;display:grid;place-items:center;font-size:39px;font-weight:700;margin-bottom:16px;box-shadow:0 12px 35px #0003}.result-icon.green{color:#54d98f;background:#29b7702c;border:1px solid #5ae39955}.result-icon.red{color:#ff7472;background:#de58582b;border:1px solid #ff7b7955}.result-icon.failed{color:#ffc266;background:#e6a54428;border:1px solid #ffcb7155}.result-view h1{font-size:31px;margin:0 0 7px}.result-view>p{color:#b6c4d5;margin:0 0 20px;line-height:1.5}.summary-box{width:min(100%,410px);border:1px solid #ffffff18;background:#ffffff09;border-radius:15px;padding:12px 16px;text-align:left;margin:0 0 20px}.summary-box div{display:flex;justify-content:space-between;gap:18px;padding:8px 0;color:#afbdd0;font-size:13px}.summary-box div+div{border-top:1px solid #ffffff10}.summary-box strong{color:#f1f5fa;font-variant-numeric:tabular-nums}.summary-box .total strong{color:#fa7778;font-size:16px}.done-button{border:0;border-radius:12px;padding:12px 34px;color:#fff;background:linear-gradient(135deg,#0da7ee,#1976d2);font-weight:700;font-size:16px;box-shadow:0 8px 24px #087ec555;cursor:pointer}.auto-return{font-size:11px;color:#8fa2b8;margin-top:8px}footer{flex:none;text-align:center;color:#718197;font-size:11px;padding:6px}footer span{padding:0 5px;color:#4a617b}
      @media(max-width:760px){.shell{padding:0 15px 12px}.topbar{height:66px}.connection{font-size:10px}.stage{padding:22px 0}.action-grid{gap:10px}.action-card{min-height:150px;border-radius:16px}.action-card strong{font-size:20px}.action-card small{font-size:11px}.profiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.profile{padding:11px 9px;gap:9px}.profile .avatar{width:37px;height:37px}.profile-copy strong{font-size:13px}.flow-heading{align-items:flex-start}.flow-heading p{font-size:13px}}
      @media(max-width:440px){.profiles{grid-template-columns:1fr}.profile{min-height:67px}.action-grid{grid-template-columns:1fr}.action-card{min-height:125px}.date{font-size:14px}.time{font-size:76px}.flow-heading{flex-direction:column}.text-button{align-self:flex-end}}
    `;
  }
}

if (!customElements.get("kimai-clock-panel")) {
  customElements.define("kimai-clock-panel", KimaiClockPanel);
}
