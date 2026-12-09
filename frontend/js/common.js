window.MF = {
  tokenKey: "malframe_token",
  getToken() { try { return sessionStorage.getItem(this.tokenKey) || ""; } catch (_) { return ""; } },
  setToken(token) {
    try {
      if (token) sessionStorage.setItem(this.tokenKey, token);
      else sessionStorage.removeItem(this.tokenKey);
    } catch (_) {}
  },
  headers(extra) {
    const h = Object.assign({}, extra || {});
    const token = this.getToken();
    if (token) h["X-Malframe-Token"] = token;
    return h;
  },
  wireChrome() {
    const btn = document.getElementById("btn-logout");
    if (btn && !btn.dataset.bound) {
      btn.dataset.bound = "1";
      btn.onclick = async () => {
        try { await this.post("/api/logout", {}); } catch (_) {}
        this.setToken("");
        location.href = "/login";
      };
    }
    document.querySelectorAll("nav.mf-bottom a").forEach((a) => {
      if (location.pathname.endsWith(a.getAttribute("href"))) a.classList.add("active");
    });
  },
  chipForStatus(st) {
    const s = String(st || "");
    if (["失败", "截断", "坏魔数", "越界"].some((x) => s.includes(x))) return '<span class="chip warn">' + s + "</span>";
    if (["正式", "已签发", "已完成"].some((x) => s.includes(x))) return '<span class="chip ok">' + s + "</span>";
    return '<span class="chip">' + s + "</span>";
  },
  async boot(title) {
    this.wireChrome();
    let me = null;
    try { me = await this.get("/api/me"); } catch (_) { me = null; }
    if (!me || !me.user) { location.href = "/login"; return; }
    const banner = document.getElementById("session-banner");
    if (banner) banner.textContent = me.user.username + " · " + me.user.role + (title ? " · " + title : "");
    if (me.user.role !== "dispatcher") {
      document.querySelectorAll("[data-write-only]").forEach((el) => {
        el.style.opacity = .5;
        el.querySelectorAll("input,button,select,textarea").forEach(i => i.disabled = true);
      });
    }
    this.renderChainHint();
  },
  renderChainHint() {
    const box = document.getElementById("triage-hint");
    if (!box) return;
    this.get("/api/gate/triage").then((data) => {
      if (!data.items || !data.items.length) {
        box.innerHTML = '<span class="chip ok">当前无阻断提示</span>';
        return;
      }
      box.innerHTML = "<p class=\"muted\">共 " + data.count + " 条</p><ul>" +
        data.items.slice(0, 12).map(i => "<li>" + this.chipForStatus(i.kind) + " " + i.ref + " · " + i.text + "</li>").join("") +
        "</ul>";
    }).catch((e) => { box.textContent = e.message || String(e); });
  },
  renderReadiness(el, readiness) {
    if (!el || !readiness) return;
    el.innerHTML = "<p>" + (readiness.summary_zh || "") + "</p>" + (readiness.checks || []).map(c =>
      '<div class="chip ' + (c.ok ? "ok" : "warn") + '">' + c.title + ": " + (c.ok ? "可继续" : "阻断") + '</div> <span class="muted">' + c.detail + "</span><br/>"
    ).join("");
  },
  async get(url) {
    const r = await fetch(url, { credentials: "same-origin", headers: this.headers() });
    if (r.status === 401) { this.setToken(""); location.href = "/login"; throw new Error("未登录"); }
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: this.headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || data.reason || ("HTTP " + r.status));
    return data;
  },
  async api(method, url, body) {
    if (method === "GET") return this.get(url);
    const data = await this.post(url, body);
    if (data.token) this.setToken(data.token);
    return data;
  },
  renderTable(el, rows, prefer) {
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = "<p class=\"muted\">暂无数据</p>"; return; }
    const keys = prefer && prefer.length ? [...new Set([...prefer, ...Object.keys(rows[0])])] : Object.keys(rows[0]);
    el.innerHTML = "<table><thead><tr>" + keys.map(k => "<th>" + k + "</th>").join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + keys.map(k => {
        if (k === "status") return "<td>" + MF.chipForStatus(r[k]) + "</td>";
        return "<td>" + (r[k] ?? "") + "</td>";
      }).join("") + "</tr>").join("") + "</tbody></table>";
  },
  flash(msg, err) {
    const bar = document.getElementById("flash-bar");
    if (!bar) { alert(msg); return; }
    bar.classList.remove("hidden");
    bar.classList.toggle("err", !!err);
    bar.textContent = String(msg && msg.message ? msg.message : msg);
  },
  // ---- 冷却窗 INF-COOL 统一渲染：单一事实源来自后端，前端只做二选一 ----
  cooldownBadge(st) {
    if (!st) return '<span class="chip">无冷却牌</span>';
    // window_open 与 can_reinflate 互斥，同键绝不并写
    if (st.window_open) {
      return '<span class="chip lock">冷却锁 · ' + this.escape(st.cool_no || "INF-COOL") +
        " · 剩 <span class='countdown'>" + (st.remaining_seconds | 0) + "s</span></span>";
    }
    return '<span class="chip ready">可再解 · 冷却窗已归零</span>';
  },
  cooldownReason(st) {
    if (!st) return "";
    if (st.window_open) {
      return '<div class="cool-reason">再解拒因：冷却窗未归零，' +
        "剩余 " + (st.remaining_seconds | 0) + "s，再解写口整笔打回（影子记账，不入正式表）</div>";
    }
    return '<div class="cool-reason ok">现行态：冷却窗已归零，可再解（排他放行后自动重开窗）</div>';
  },
  escape(s) { return String(s == null ? "" : s).replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },
  renderCooldownCard(el, st) {
    if (!el) return;
    const locked = !!st.window_open;
    el.className = "cool-card " + (locked ? "locked" : "zeroed");
    el.innerHTML =
      "<div class='row' style='justify-content:space-between'>" +
      "<strong>" + this.escape(st.job_no) + "</strong>" + this.cooldownBadge(st) + "</div>" +
      "<div class='cool-grid'>" +
      "<div class='cool-metric'>正式再解<br/><b>" + (st.formal_retry_total | 0) + "</b></div>" +
      "<div class='cool-metric'>影子打回<br/><b>" + (st.shadow_retry_total | 0) + "</b></div>" +
      "<div class='cool-metric'>窗长(s)<br/><b>" + (st.window_seconds | 0) + "</b></div>" +
      "<div class='cool-metric'>剩余(s)<br/><b class='" + (locked ? "countdown" : "countdown zero") + "'>" +
        (st.remaining_seconds | 0) + "</b></div></div>" + this.cooldownReason(st);
  },
  renderCooldownBoard(el, board) {
    if (!el) return;
    if (!board || !board.keys || !board.keys.length) {
      el.innerHTML = "<p class='muted'>暂无冷却牌</p>";
      return;
    }
    el.innerHTML = board.keys.map((k) => {
      const locked = !!k.window_open;
      return "<div class='cool-card " + (locked ? "locked" : "zeroed") + "'>" +
        "<div class='row' style='justify-content:space-between'><strong>" + this.escape(k.job_no) +
        "</strong>" + this.cooldownBadge(k) + "</div>" +
        "<div class='cool-grid'>" +
        "<div class='cool-metric'>正式再解<br/><b>" + (k.formal_retry_total | 0) + "</b></div>" +
        "<div class='cool-metric'>影子打回<br/><b>" + (k.shadow_retry_total | 0) + "</b></div>" +
        "<div class='cool-metric'>剩余(s)<br/><b>" + (k.remaining_seconds | 0) + "</b></div>" +
        "<div class='cool-metric'>状态<br/><b>" + this.escape(k.status) + "</b></div></div>" +
        this.cooldownReason(k) + "</div>";
    }).join("");
  },
  renderMemIndicator(el, snap) {
    if (!el || !snap) return;
    const pct = Math.max(0, Math.min(100, (snap.rss_mb / snap.red_mb) * 100));
    const danger = !!snap.over_red_line;
    el.innerHTML = "<div class='mem-line'><strong>内存红线</strong>" +
      "<span class='chip " + (danger ? "lock" : "ok") + "'>" +
      (danger ? "越过红线" : "红线内") + "</span>" +
      "<span class='mono'>RSS " + snap.rss_mb + "MB / 红线 " + snap.red_mb + "MB</span></div>" +
      "<div class='mem-bar " + (danger ? "danger" : "") + "'><span style='width:" + pct + "%'></span></div>";
  },
  renderArcSidebar(el, board) {
    if (!el) return;
    const keys = (board && board.keys) || [];
    if (!keys.length) { el.innerHTML = "<p class='muted'>无预接键</p>"; return; }
    el.innerHTML = "<p class='muted'>归档预接侧栏 · 与解压台同一把冷却锁</p>" +
      keys.map((k) => {
        const locked = !!k.window_open;
        return "<div class='arc-side " + (locked ? "locked" : "") + "' style='margin:8px 0'>" +
          "<div class='row' style='justify-content:space-between'><strong>" + this.escape(k.job_no) +
          "</strong>" + this.cooldownBadge(k) + "</div>" +
          "<p class='muted' style='margin:4px 0'>预接下一层：" +
          (locked ? "禁止渲染可展开齐套灯" : "可推进（现行态）") + "</p>" +
          this.cooldownReason(k) + "</div>";
      }).join("");
  }
};
MF.wireChrome();
