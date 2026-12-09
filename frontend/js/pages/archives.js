/* 畸形字节流台 · 归档展开（第三面：侧栏与解压台同一把冷却锁） */
(function () {
  const api = "/api/archives";
  const title = "归档展开";
  let timer = null;
  let lockMap = {};

  async function refresh() {
    const rows = await MF.get(api);
    const items = rows.items || [];
    const board = await MF.get("/api/cooldown/board");
    lockMap = {};
    (board.keys || []).forEach((k) => { lockMap[k.job_no] = k; });
    renderArchiveTable(items);
    MF.renderArcSidebar(document.getElementById("arc-sidebar"), board);
    const mem = await MF.get("/api/mem/probe");
    MF.renderMemIndicator(document.getElementById("mem-box"), mem);
    const sum = await MF.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  function renderArchiveTable(items) {
    const el = document.getElementById("data-table");
    if (!items.length) { el.innerHTML = "<p class='muted'>暂无数据</p>"; return; }
    const keys = ["id", "status", "arc_no", "job_no", "cooldown"];
    el.innerHTML = "<table><thead><tr>" + keys.map(k => "<th>" + k + "</th>").join("") +
      "</tr></thead><tbody>" + items.map(r => {
        const lock = lockMap[r.job_no];
        let lockCell;
        if (!lock) {
          lockCell = '<span class="chip ready">无冷却牌·可预接</span>';
        } else if (lock.window_open) {
          // 锁态：禁止齐套绿灯，只给拒因
          lockCell = MF.cooldownBadge(lock) + "<div class='muted' style='font-size:.78rem'>禁止可展开齐套</div>";
        } else {
          lockCell = MF.cooldownBadge(lock);
        }
        return "<tr><td>" + (r.id ?? "") + "</td><td>" + MF.chipForStatus(r.status) +
          "</td><td>" + MF.escape(r.arc_no) + "</td><td>" + MF.escape(r.job_no) +
          "</td><td>" + lockCell + "</td></tr>";
      }).join("") + "</tbody></table>";
  }

  function bind() {
    MF.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => MF.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        // 前端先按同一事实源给一次冷却锁提示，后端仍是最终拦截
        const lock = lockMap[body.job_no];
        if (lock && lock.window_open) {
          MF.flash("归档预接拒因：冷却窗 " + lock.cool_no + " 剩余 " + lock.remaining_seconds + "s，禁止渲染可展开齐套", true);
          return;
        }
        await MF.post(api, body);
        MF.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { MF.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await MF.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        MF.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { MF.flash(ex, true); }
    };

    const bp = document.getElementById("btn-probe");
    if (bp) bp.onclick = async () => {
      try {
        const hex = document.getElementById("probe-hex").value.trim();
        const out = await MF.post("/api/codec/expand_archive", { hex });
        document.getElementById("probe-out").textContent = JSON.stringify(out, null, 2);
      } catch (ex) { MF.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await MF.boot(title); await refresh();
        timer = setInterval(() => refresh().catch(() => {}), 1000);
      }
      catch (e) { MF.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
