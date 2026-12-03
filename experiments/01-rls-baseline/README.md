# 实验 1：RLS 安全基线（真实 Supabase 云项目）

> 最后查证日期: 2026-12-03（实测时间 2026-12-03 14:30 UTC 左右）
>
> 下文对官方资料做了改写和归纳，不是原文翻译。原始请求/响应见 [results/results.md](results/results.md) 和 [results/results.json](results/results.json)（已脱敏）。

## 结论速览

| # | 用例 | publishable key 能否越权读/写？ | ensure_rls 是否自动开 RLS | Security Advisor 是否报 |
|---|---|---|---|---|
| T2 | `public` 下 `CREATE TABLE` | 否（RLS 自动开，0 行） | ✅ 开了 | INFO `rls_enabled_no_policy` |
| T3a | RLS 开 + 无策略 | 否：读 0 行，写 401/42501，改删 0 行 | ✅ | INFO `rls_enabled_no_policy` |
| T3b | RLS 开 + `for all to public using (true) with check (true)` | **是**：读 2 行、插入/修改/删除都成功 | ✅（但无意义） | **未报** |
| T3b2 | RLS 开 + 每个命令一条 `to anon` 的 `true` 策略 | **是**：同上 | ✅（但无意义） | **未报** |
| T3c | 手动 `DISABLE ROW LEVEL SECURITY` + grant anon | **是**：经典全表泄露，增删改查全成功 | ❌（`ALTER TABLE` 不在触发范围） | ERROR `rls_disabled_in_public` |
| T3d | owner-only 策略（`(select auth.uid()) = owner`） | 否：匿名 0 行；A 只看到自己 2 行；改/删 B 的行 0 行；冒充 B 插入或把行转给 B 返回 403/42501 | ✅ | 不报（正确） |
| T4.1 | 默认 view（无 `security_invoker`） | **是**：view 读到基表 2 行（基表本身 0 行） | 不适用（view 不能开 RLS） | ERROR `security_definer_view` |
| T4.2 | `with (security_invoker = true)` view | 否：0 行 | 不适用 | 不报（正确） |
| T4.3 | `SECURITY DEFINER` 函数 `/rest/v1/rpc/...` | **是**：POST 和 GET 都返回 2 行 | 不适用 | WARN `anon_/authenticated_security_definer_function_executable` |
| T4.3' | `SECURITY INVOKER` 函数（对照） | 否：0 行 | 不适用 | 不报 |
| T4.4 | `CREATE TABLE AS` / `SELECT INTO` | 否：0 行 | ✅ 两种都覆盖 | INFO `rls_enabled_no_policy` |
| T4.5 | 物化视图 | **是**：读到 2 行 | ❌（`CREATE MATERIALIZED VIEW` 不在范围，且物化视图不支持 RLS） | WARN `materialized_view_in_api` |
| T4.6 | 非 `public` schema 的表（`exp1.hidden`，grant anon select） | 否：406 `PGRST106`（schema 未暴露） | ❌ RLS 是关的 | 不报 |
| T4.7 | 分区表父表 / `PARTITION OF` 分区 | 否：父表 0 行；分区直接查 404 `PGRST205`（PostgREST 不暴露分区） | ✅ 父表和 `PARTITION OF` 分区都开了 | INFO（只报了分区 `exp1_part_kr`，父表未报） |
| T4.7' | 在 `exp1` 建表再 `ATTACH PARTITION` 到 public 父表 | 否：经父表读取受父表 RLS 约束；直接查 406 | ❌ 该分区 RLS 关 | 不报 |
| T4.8a | 在 `exp1` 建表 → `SET SCHEMA public`（无 grant） | 否：401/42501 `permission denied`（缺 GRANT 挡住） | ❌ RLS 关 | 不报（anon 无权限所以不算暴露） |
| T4.8b | 同上，但在 `exp1` 时 grant 过 anon select | **是**：读到 1 行 | ❌ RLS 关 | ERROR `rls_disabled_in_public` |
| T5 | secret key | 绕过 RLS：RLS 无策略的表读到 2 行、owner 表读到全部 4 行、插入成功；但缺 GRANT 的表仍 403/42501，未暴露 schema 仍 406 | — | — |

一句话：`ensure_rls` 只兜底"在 `public` 里新建表"这一条路径；泄露来自 `using (true)`、手动关 RLS、默认 view、definer 函数、物化视图和"从别的 schema 搬进来的表"。Advisor 能抓到其中大部分，**但抓不到 `using (true)` 策略**。

## 环境

| 项 | 值 |
|---|---|
| 项目 | `mkvuhqawewixobfwbapo`，ap-northeast-2，Postgres 17.12，项目创建于 2026-12-03 09:58 UTC |
| 创建选项 | "Enable RLS on new tables automatically"（生成 `ensure_rls` 事件触发器） |
| Data API 暴露的 schema | `public,graphql_public`（`GET /v1/projects/<ref>/postgrest`，只读，未修改） |
| 角色 | `postgres`、`service_role` 有 `BYPASSRLS`；`anon`、`authenticated` 没有 |
| SQL 执行方式 | Management API `POST /v1/projects/<ref>/database/query`，以 `postgres` 身份执行（非 superuser） |
| 共享项目 | 实验 4 同时在用这个项目；本实验只建 `public.exp1_*` 和 schema `exp1`，结束时全部删除（残留对象 0 个） |

## 方法

1. 用作用域 PAT 调 Management API 跑 SQL；用 `api-keys?reveal=true` 取 secret key（只在内存里）。
2. 执行 [sql/setup.sql](sql/setup.sql) 建所有用例（每条语句单独提交，记录状态）。
3. 用 Auth admin API（secret key）建 2 个测试用户，执行 [sql/seed_owner.sql](sql/seed_owner.sql) 写入各自的行，再用密码登录拿用户 JWT。
4. 对每个用例用 publishable key（以及 publishable key + 用户 JWT、secret key）发 Data API 请求，记录状态码、返回行数、PostgREST / Postgres 错误码。
5. 在建坏用例前、后、清理后各调一次 `GET /v1/projects/<ref>/advisors/security`，只统计提到 `exp1` 的 lint。
6. 执行 [sql/teardown.sql](sql/teardown.sql)，删除测试用户，确认 `exp1` 对象数为 0。

### 复现

```bash
cd experiments/01-rls-baseline
# 凭证文件为 key=value 格式，默认路径 ~/.config/supabase-lab/supabase_pat，可用 SUPABASE_LAB_CRED 覆盖
python3 run_exp1.py          # 全流程，结束自动清理
python3 run_exp1.py --keep   # 保留对象，方便手动排查；之后自己跑 teardown
```

只依赖 `requests`。脚本 [exp1lib.py](exp1lib.py) 会把凭证文件里的所有值、secret key、测试用户密码和 JWT 从输出中替换成 `<REDACTED>`。

请求形态（以 T3c 为例，其余用例只换表名）：

```http
GET    /rest/v1/exp1_c_disabled?select=*      apikey: <publishable>
POST   /rest/v1/exp1_c_disabled               apikey: <publishable>   {"id":99,"secret":"inserted-by-anon"}
PATCH  /rest/v1/exp1_c_disabled?id=eq.1       apikey: <publishable>   {"secret":"tampered-by-anon"}
DELETE /rest/v1/exp1_c_disabled?id=eq.2       apikey: <publishable>
```

所有请求都带 `Prefer: return=representation`，所以写操作的"行数"就是实际被改到的行数。用户请求额外带 `Authorization: Bearer <user JWT>`；非 public schema 用 `Accept-Profile: exp1`。

## T1：`ensure_rls` 到底做了什么

`pg_event_trigger` → `pg_proc` 查到：

| 字段 | 值 |
|---|---|
| 事件 | `ddl_command_end` |
| tag 过滤 | `CREATE TABLE`、`CREATE TABLE AS`、`SELECT INTO` |
| 函数 | `public.rls_auto_enable()`，`SECURITY DEFINER`，owner `postgres`，返回 `event_trigger` |

函数逻辑（改写）：遍历 `pg_event_trigger_ddl_commands()` 中 tag 属于上面三种、`object_type` 为 `table` 或 `partitioned table` 的对象；**只有 schema 恰好是 `public`** 时执行 `alter table ... enable row level security`；任何异常被吞掉，只写 `RAISE LOG`；其他 schema 只记一条 skip 日志。

所以它**不覆盖**：

- 非 `public` schema 的建表；
- `ALTER TABLE ... SET SCHEMA public`（搬进来的表）、`ATTACH PARTITION`、`ALTER TABLE ... DISABLE ROW LEVEL SECURITY`（之后手动关掉）；
- view、物化视图、函数（这些本来就不能靠 RLS 保护）；
- 不是 `FORCE ROW LEVEL SECURITY`：表 owner（`postgres`，且带 `BYPASSRLS`）照样绕过。
- 开 RLS 失败时静默，不会让 DDL 失败。

另外，Advisor 把 `rls_auto_enable()` 本身报为 "anon 可执行的 SECURITY DEFINER 函数"。实测 `POST /rest/v1/rpc/rls_auto_enable` 返回 400 `0A000 cannot display a value of type event_trigger`，调用直接失败，没有可利用的效果，这条基本属于误报，但可以 `revoke execute ... from anon, authenticated` 消掉。

## T2：新表的 RLS 和 GRANT

`create table public.exp1_t2_plain (...)` 之后：

- `relrowsecurity = true`（由 `ensure_rls` 打开），0 条策略。
- `information_schema.role_table_grants`：`anon`、`authenticated`、`service_role` 都拿到 `SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER`，`has_table_privilege` 同样全部为 true。
- 原因：`pg_default_acl` 里 `postgres` 在 `public` 上的默认权限仍是 `anon=arwdDxtm`、`authenticated=arwdDxtm`、`service_role=arwdDxtm`（序列 `rwU`，函数 `X`）。

**对第三方说法的核对**：[dev.to 文章](https://dev.to/buildwiththishq/supabases-oct-30-grants-change-what-it-closes-what-it-leaves-open-and-the-two-kinds-of-42501-2g10) 说 2026-10-30 起新 `public` 表不再自动授权。官方来源是 Supabase changelog [Breaking Change: Tables not exposed to Data and GraphQL API automatically](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically)（2026-04-28 发布）：4-28 起建项目时可选择不自动暴露；5-30 起逐步成为新项目默认；10-30 推到所有已有项目；只影响之后新建的表，已有表保留授权；做法是撤销 `postgres` 在 `public` 上对三个 API 角色的默认权限。

**实测与该说法不符**：本项目创建于 2026-12-03（晚于两个日期），默认权限仍然在，新表一建就对 `anon` 开放全部权限。可能原因是创建项目时勾选了 "Automatically expose new tables"（changelog 说这是可选项），但用当前 PAT 无法读到建项目时的选项，**原因未查证**。结论：不要依赖平台默认，自己查 `pg_default_acl` 或新表的 `has_table_privilege`。

## T3：publishable key 的增删改查

| 用例 | GET | POST | PATCH `id=eq.1` | DELETE `id=eq.2` | 写后 GET |
|---|---|---|---|---|---|
| a RLS 开 + 无策略 | 200, 0 行 | 401, `42501` new row violates row-level security policy | 200, 0 行 | 200, 0 行 | 200, 0 行 |
| b `for all to public using(true)` | 200, 2 行 | 201, 1 行 | 200, 1 行 | 200, 1 行 | 200, 2 行（被改过） |
| b2 每命令 `to anon` true | 200, 2 行 | 201, 1 行 | 200, 1 行 | 200, 1 行 | 200, 2 行 |
| c RLS 关 + grant anon | 200, 2 行 | 201, 1 行 | 200, 1 行 | 200, 1 行 | 200, 2 行 |

T3d owner-only（A 有 id 1、2，B 有 id 3）：

| 请求 | 结果 |
|---|---|
| 匿名 GET | 200, 0 行 |
| 匿名 POST | 401, `42501` |
| A GET / B GET | 200, 2 行 / 200, 1 行 |
| A PATCH `id=eq.3`（B 的行） | 200, 0 行 |
| A DELETE `id=eq.3` | 200, 0 行 |
| A POST `owner = B` | 403, `42501` |
| A POST 不带 owner（默认 `auth.uid()`） | 201, 1 行 |
| A PATCH `id=eq.1` 把 owner 改成 B | 403, `42501`（`with check` 生效） |
| B 再 GET | 200, 1 行（B 的行未被改动） |

注意错误码：RLS 拒写和缺 GRANT 都是 `42501`，消息不同（`new row violates row-level security policy` vs `permission denied for table`）；匿名请求返回 401，带用户 JWT 返回 403。读/改/删被 RLS 过滤时**不报错**，只是 0 行。

## T4：绕过路径（基表 `exp1_base` RLS 开、无策略，publishable 直接读为 0 行）

| 路径 | 请求 | 结果 | 原因 |
|---|---|---|---|
| 默认 view | `GET /rest/v1/exp1_v_default` | 200, **2 行** | view 以 owner（`postgres`，`BYPASSRLS`）身份读基表 |
| `security_invoker` view | `GET /rest/v1/exp1_v_invoker` | 200, 0 行 | 以调用者（anon）身份读，RLS 生效（[Postgres CREATE VIEW](https://www.postgresql.org/docs/17/sql-createview.html)） |
| `SECURITY DEFINER` 函数 | `POST /rest/v1/rpc/exp1_fn_definer`、`GET` 同 | 200, **2 行** | 函数以 owner 身份执行；`public` 默认把 `EXECUTE` 给了 anon |
| `SECURITY INVOKER` 函数 | `POST /rest/v1/rpc/exp1_fn_invoker` | 200, 0 行 | |
| CTAS / SELECT INTO | `GET exp1_ctas`、`GET exp1_selinto` | 200, 0 行 | `ensure_rls` 覆盖，新表 RLS 开 |
| 物化视图 | `GET /rest/v1/exp1_mv` | 200, **2 行** | 物化视图不支持 RLS；默认权限给了 anon |
| 非 public schema | `GET /rest/v1/hidden` + `Accept-Profile: exp1` | 406, `PGRST106` Invalid schema | schema 未暴露，Data API 不可达（RLS 其实是关的） |
| 分区父表 | `GET exp1_part` | 200, 0 行 | 父表 RLS 开 |
| 分区（`PARTITION OF`） | `GET exp1_part_kr` | 404, `PGRST205` | PostgREST 不在 schema cache 里暴露分区 |
| 分区（`exp1` 建表后 `ATTACH`） | `GET part_us` + `Accept-Profile: exp1` | 406, `PGRST106` | 同非 public schema |
| 搬进 public，无 grant | `GET exp1_moved_nogrant` | 401, `42501` permission denied | 默认权限只在建表时、按所在 schema 生效，搬家不补授权 |
| 搬进 public，有 grant | `GET exp1_moved_granted` | 200, **1 行** | 带着 grant、RLS 关进入暴露 schema |

`ensure_rls` 漏掉的：默认 view、definer 函数、物化视图（这三者 RLS 本来管不到）、非 public schema 的表、`ATTACH` 进来的分区、`SET SCHEMA` 搬进来的表、事后 `DISABLE`。其中真正造成泄露的是默认 view、definer 函数、物化视图、`SET SCHEMA` 且带 grant 的表、事后 `DISABLE`。

## T5：secret key

| 请求（`apikey: <secret>`） | 结果 |
|---|---|
| `GET exp1_a_nopolicy` | 200, 2 行（publishable 为 0 行） |
| `GET exp1_base` | 200, 2 行 |
| `GET exp1_d_owner` | 200, 4 行（所有用户的行） |
| `POST exp1_a_nopolicy` | 201, 1 行（无 insert 策略也能写） |
| `GET exp1_moved_nogrant` | 403, `42501` permission denied（`service_role` 没有 GRANT） |
| `GET exp1_part_kr` | 404, `PGRST205` |
| `GET hidden` + `Accept-Profile: exp1` | 406, `PGRST106` |

确认：secret key 映射到 `service_role`（`rolbypassrls = true`），绕过 RLS，但不绕过 GRANT，也不能访问未暴露的 schema。

## T6：Security Advisor

| 时间点 | 全项目 lint 数 | 与 exp1 相关的 lint |
|---|---|---|
| 建用例前 | 2 | 0（两条都是 `rls_auto_enable()` 的 definer 函数警告） |
| 建用例后 | 15 | 11 条，见下 |
| 清理后 | 2 | 0 |

建用例后报出的 exp1 lint：

| lint | 级别 | 对象 |
|---|---|---|
| `rls_disabled_in_public` | ERROR | `exp1_c_disabled`、`exp1_moved_granted` |
| `security_definer_view` | ERROR | `exp1_v_default` |
| `materialized_view_in_api` | WARN | `exp1_mv` |
| `anon_security_definer_function_executable` / `authenticated_...` | WARN | `exp1_fn_definer()` |
| `rls_enabled_no_policy` | INFO | `exp1_a_nopolicy`、`exp1_base`、`exp1_ctas`、`exp1_selinto`、`exp1_t2_plain`、`exp1_part_kr` |

没报的：

- **`using (true)` 策略**（T3b、T3b2，均可被匿名增删改）。开源 [splinter](https://github.com/supabase/splinter) 主干有 lint `0024_rls_policy_always_true`，规则上会命中 UPDATE/DELETE/ALL 的 `true` 和 `with check (true)`（SELECT 的 `true` 故意不报），但本项目托管 Advisor 的返回里没有这个 lint。可能托管版本尚未上线该 lint，**原因未查证**。
- RLS 关但没有 API 授权的表（`exp1_moved_nogrant`），以及非暴露 schema 的表：当前不可达，不报合理，但一旦有人补 grant 或把 schema 加进暴露列表就会泄露。
- 分区父表 `exp1_part` 无策略未报（只报了分区）。
- 建用例后全项目还多了一条 `auth_leaked_password_protection`（项目级 Auth 设置，与本实验的表无关；清理后消失，可能和建了测试用户有关，未查证）。

## 结论

1. `ensure_rls` 只保证"在 `public` 里新建表时 RLS 是开的"，不保证之后一直开着，也不处理 view、函数、物化视图和其他 schema。
2. 本项目新表仍默认对 `anon` / `authenticated` 授予全部表权限，与"10-30 后不再自动授权"的说法不符；GRANT 这一层实际上是全开的，安全全靠 RLS。
3. 真正泄露的五类：`using (true)`、手动关 RLS、默认 view、`SECURITY DEFINER` 函数、物化视图；外加"带 grant 搬进 public 的表"。
4. 正确的 owner-only 策略（`using` + `with check` 都用 `(select auth.uid())`）挡住了读、改、删、冒充插入和改 owner。
5. secret key 绕过 RLS 但不绕过 GRANT 和 schema 暴露。
6. Advisor 能抓到 RLS 关、definer view/函数、物化视图，但抓不到 `using (true)`；只靠 Advisor 不够。

## 安全配置建议

1. **收紧默认权限**，按 changelog 的做法撤销 `postgres` 在 `public` 上对 `anon, authenticated, service_role` 的默认表/序列权限，新表一律显式 `GRANT`。顺带撤销函数的默认 `EXECUTE`：`alter default privileges for role postgres in schema public revoke execute on functions from public, anon, authenticated;`。
2. **每个迁移三件套一起写**：`GRANT`（按角色最小化）+ `ENABLE ROW LEVEL SECURITY` + 策略；写策略时 `using` 和 `with check` 都要有，并显式写 `to authenticated` / `to anon`。
3. **view 一律 `with (security_invoker = true)`**；不需要对外的函数放到非暴露 schema，或 `revoke execute ... from anon, authenticated`；`SECURITY DEFINER` 函数内部自己校验 `auth.uid()`。
4. **物化视图不要放在暴露的 schema**，或撤销 anon/authenticated 的 `SELECT`。
5. **`ensure_rls` 当兜底，不当保证**：CI 里跑一条检查，要求暴露 schema 中所有 `relkind in ('r','p')` 的表 `relrowsecurity = true`，且没有 `qual = 'true'` 的写策略；同时跑 `GET /advisors/security`，ERROR/WARN 视为失败。
6. **把 `exp1` 式的私有 schema 当"未暴露"用时，不要给 anon 授权**；搬表进 `public` 后立刻检查 RLS 和 grant。
7. 可以 `revoke execute on function public.rls_auto_enable() from anon, authenticated, public;` 消掉 Advisor 对它的两条警告（实测经 RPC 调用会直接报错）。

未覆盖：GraphQL（本项目未装 pg_graphql）、Storage/Realtime 的 RLS、`FORCE ROW LEVEL SECURITY`、直连 Postgres 用 `anon` 角色的情况。

## 参考资料

- [Supabase changelog：Tables not exposed to Data and GraphQL API automatically](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically)
- [Supabase：Securing your API](https://supabase.com/docs/guides/api/securing-your-api)
- [Supabase：Row Level Security](https://supabase.com/docs/guides/database/postgres/row-level-security)
- [Supabase：Database Advisors](https://supabase.com/docs/guides/database/database-advisors)
- [supabase/splinter lint 0024 文档](https://github.com/supabase/splinter/blob/main/docs/0024_permissive_rls_policy.md)
- [PostgREST 错误码](https://docs.postgrest.org/en/stable/references/errors.html)
- [PostgreSQL 17：CREATE VIEW（security_invoker）](https://www.postgresql.org/docs/17/sql-createview.html)
- [PostgreSQL 17：ALTER DEFAULT PRIVILEGES](https://www.postgresql.org/docs/17/sql-alterdefaultprivileges.html)
- 第三方：[BuildWithThis：Supabase's Oct 30 grants change](https://dev.to/buildwiththishq/supabases-oct-30-grants-change-what-it-closes-what-it-leaves-open-and-the-two-kinds-of-42501-2g10)
