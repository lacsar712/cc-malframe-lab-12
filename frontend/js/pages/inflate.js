/* 畸形字节流台 · 压缩层解压 */
(function () {
  const api = "/api/inflate";
  const title = "压缩层解压";
  let timer = null;
  let lockMap = {};

  async function refresh() {
    const rows = await MF.get(api);
    const items = rows.items || [];
    const board = await MF.get("/api/cooldown/board");
    lockMap = {};
    (board.keys || []).forEach((k) => { lockMap[k.job_no] = k; });
    renderInflateTable(items);
    MF.renderCooldownBoard(document.getElementById("cooldown-board"), board);
    const sum = await MF.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    const mem = await MF.get("/api/mem/probe");
    MF.renderMemIndicator(document.getElementById("mem-box"), mem);
  }

  function renderInflateTable(items) {
    const el = document.getElementById("data-table");
    if (!items.length) { el.innerHTML = "<p class='muted'>暂无数据</p>"; return; }
    const keys = ["id", "status", "job_no", "cooldown"];
    el.innerHTML = "<table><thead><tr>" + keys.map(k => "<th>" + k + "</th>").join("") +
      "</tr></thead><tbody>" + items.map(r => {
        const lock = lockMap[r.job_no];
        const lockCell = lock ? MF.cooldownBadge(lock) : '<span class="chip ready">无冷却牌·可再解</span>';
        return "<tr><td>" + (r.id ?? "") + "</td><td>" + MF.chipForStatus(r.status) +
          "</td><td>" + MF.escape(r.job_no) + "</td><td>" + lockCell + "</td></tr>";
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
        await MF.post(api, body);
        MF.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { MF.flash(ex, true); }
    };
    const rf = document.getElementById("reinflate-form");
    if (rf) rf.onsubmit = async (e) => {
      e.preventDefault();
      const body = {};
      new FormData(e.target).forEach((v, k) => { body[k] = v; });
      try {
        const res = await MF.post("/api/cooldown/reinflate", body);
        MF.flash("再解排他成功，已重开冷却窗（正式 " + res.state.formal_retry_total + " 笔）", false);
        e.target.reset();
      } catch (ex) {
        MF.flash("再解拒因：" + (ex.message || ex), true);
      }
      await refresh();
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
        const out = await MF.post("/api/codec/inflate", { hex });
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
