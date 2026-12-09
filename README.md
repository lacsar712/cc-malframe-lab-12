# cc-malframe-lab

畸形字节流对抗编解码台（系统与存储垂类）基线脚手架。

- 栈：Flask 3.0.3 + Waitress + 多页 HTML + SQLite
- 登录：admin / admin123
- 端口：15000
- 主链：样本入库 → 魔数帧解析 → 压缩解压 → 归档展开 → 校验核验 → 对抗报告 → 放行签发

## 冷却窗 INF-COOL（再解压排他写口）

- 规则：冷却窗未归零前，同 `job_no` 的再解写口整笔打回，只落影子账（`inflate_retry.accepted=0`），绝不写 `inflate_job` 正式行；归零后再解排他放行（进程 `RLock` + SQLite `BEGIN IMMEDIATE` 双保险），成功即自动重开同长冷却窗。
- 三面同亮、单一事实源：解压列表（`inflate.html`）、冷却窗详情（`cooldown.html`）、归档展开侧栏（`archives.html`）共用 `/api/cooldown/board`；每个键 `window_open` 与 `can_reinflate` 严格互斥，窗未满只呈再解拒因，归零只呈可再解现行态，两徽禁并写。
- 内存红线：`mem_gate` 连续采样窗内再解拦截的 RSS（`/api/mem/probe`），红线由 `MALFRAME_MEM_RED_MB` 配置（默认 256MB），尖峰越线即判未完成。
- 账实对账：`/api/cooldown/reconcile` 对解压主计数、冷却窗边、正式/影子账三方核对，影子再解不得当正式。
- 关键接口：`POST /api/cooldown/open`（开窗）、`POST /api/cooldown/reinflate`（排他再解，窗未满返 409）、`GET /api/cooldown/board|state|reconcile`。


```powershell
cd claude-workspace/cc-malframe-lab
docker compose up -d --build
```

自检：

```powershell
python ../scripts/_baseline_thickness.py cc-malframe-lab
python ../scripts/_smoke_lab_access.py --dir .
```
