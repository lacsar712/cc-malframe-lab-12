/* 畸形字节流台 · 冷却窗 INF-COOL 详情页 */
(function () {
  let timer = null;
  async function refresh() {
    const board = await MF.get("/api/cooldown/board");
    MF.renderCooldownBoard(document.getElementById("cooldown-board"), board);
    const recon = await MF.get("/api/cooldown/reconcile");
    const box = document.getElementById("recon-box");
    box.innerHTML = recon.consistent
      ? '<span class="recon-ok">账实一致</span> · 主表 ' + recon.inflate_main_total +
        " · 正式再解 " + recon.formal_retry_total + " · 影子打回 " + recon.shadow_retry_total +
        " · 开窗 " + recon.open_windows
      : '<span class="recon-bad">账实不符</span>：' + (recon.mismatches || []).join("；");
    document.getElementById("recon-out").textContent = JSON.stringify(recon, null, 2);
    const mem = await MF.get("/api/mem/probe");
    MF.renderMemIndicator(document.getElementById("mem-box"), mem);
  }
  function bind() {
    MF.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => MF.flash(e, true));
    document.getElementById("reinflate-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = {};
      new FormData(e.target).forEach((v, k) => { body[k] = v; });
      try {
        const res = await MF.post("/api/cooldown/reinflate", body);
        MF.flash("再解已排他写入并重开冷却窗（正式 " + res.state.formal_retry_total + " 笔）", false);
      } catch (ex) {
        // 窗未满整笔打回：明确展示拒因，不留可推进态
        MF.flash("再解被冷却锁打回：" + (ex.message || ex), true);
      }
      e.target.reset();
      await refresh();
    };
    document.getElementById("open-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = {};
      new FormData(e.target).forEach((v, k) => { body[k] = v; });
      try { await MF.post("/api/cooldown/open", body); MF.flash("冷却牌已开窗", false); }
      catch (ex) { MF.flash(ex, true); }
      await refresh();
    };
    document.getElementById("btn-mem-probe").onclick = async () => {
      try {
        const job = (document.querySelector("#reinflate-form [name=job_no]") || {}).value || "INF-01";
        const rep = await MF.post("/api/mem/probe", { job_no: job, rounds: 30 });
        document.getElementById("mem-out").textContent = JSON.stringify(rep, null, 2);
        MF.renderMemIndicator(document.getElementById("mem-box"),
          { rss_mb: rep.rss_peak_mb, red_mb: rep.red_mb, over_red_line: rep.over_red_line });
        if (rep.over_red_line) MF.flash("内存尖峰越过红线，判定未完成", true);
      } catch (ex) { MF.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await MF.boot("冷却窗 INF-COOL");
        await refresh();
        timer = setInterval(() => refresh().catch(() => {}), 1000);
      } catch (e) { MF.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
