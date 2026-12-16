-- =============================================================================
-- 凌时（Ridebook）· 上线前测试账号清理脚本
-- 文件：deploy/cleanup-test-accounts.sql
-- 日期：2026-12-04
--
-- 使用方法（Linux 生产库）：
--   # 1. 先备份 users 表（CASCADE 会级联删归属数据，留底不可省）
--   mysqldump -u <备份账号> -p <数据库名> users > /var/backups/ling/users-$(date +%F).sql
--
--   # 2. 先跑第一段 SELECT（**只读**）——核对命中清单是否完全为测试账号
--   mysql -u <数据库账号> -p <数据库名> < deploy/cleanup-test-accounts.sql
--
--   # 3. 核对无误后，把下面 DELETE 段前的 "-- !DELETE" 注释改成 "!-- DELETE"（或手动取消注释）再重跑
--      也可以分段执行：把两段分别保存成 *_select.sql / *_delete.sql 逐次跑
--
-- 安全说明：
--   - DELETE 走外键 CASCADE：users 表的 FK fk_tasks_owner / fk_ai_*_user / fk_*_owner 全部带 ON DELETE CASCADE，
--     因此删除用户账号时归属的 tasks / ai_sessions / ai_messages / ai_memories / notifications 等数据**全部级联清除**。
--   - 脚本只匹配固定前缀；不匹配不会被删。核对时重点查是否有**真实用户**的用户名落入正则。
--   - 若误删：users 表备份可恢复；但 CASCADE 清掉的归属数据无法从 users 备份回滚——必须靠异机对象存储的全库备份。
-- =============================================================================

-- =============================================================================
-- 第一段：SELECT（只读，人工核对后再跑第二段 DELETE）
-- =============================================================================

SELECT  '====== 待删除账号清单（核对无真实账号后再跑 DELETE 段）======' AS note;

SELECT  id,
        username,
        created_at,
        (SELECT COUNT(*) FROM tasks t            WHERE t.user_id = u.id)          AS tasks_cnt,
        (SELECT COUNT(*) FROM ai_sessions s     WHERE s.user_id = u.id)          AS ai_sessions_cnt,
        (SELECT COUNT(*) FROM notifications n   WHERE n.user_id = u.id)          AS notifications_cnt
FROM    users u
WHERE   username REGEXP '^(t4_|notify_|coach_|regress_|browser_notify|coach_ui_)'
ORDER BY username;

SELECT  '====== 命中数统计（应为整数 ≥ 0）======' AS note,
        COUNT(*) AS will_delete_rows
FROM    users u
WHERE   username REGEXP '^(t4_|notify_|coach_|regress_|browser_notify|coach_ui_)';

-- =============================================================================
-- 第二段：DELETE（取消注释前**务必**已经跑过上面两段、核对无误、users 表已备份）
-- =============================================================================

-- !DELETE   ← 把此行改成 "!-- DELETE" 后脚本才会执行下面的 DELETE
--
-- DELETE FROM users
-- WHERE  username REGEXP '^(t4_|notify_|coach_|regress_|browser_notify|coach_ui_)';
--
-- -- 复核：DELETE 后应再跑一次第一段 SELECT 确认命中数为 0
