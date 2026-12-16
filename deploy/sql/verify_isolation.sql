-- ============================================================
-- 凌时 · 多用户隔离验证 SQL（生产/测试库通用，只读，无副作用）
-- 用途：部署后或迁移后核查数据隔离边界是否完整。
-- 执行：mysql -h 127.0.0.1 -u <user> -p <db名> < verify_isolation.sql
-- 退出码约定：全部 0 行 = 隔离完整；任何一行输出 = 需要人工处理。
-- ============================================================

-- 1. 孤儿数据：任何业务表中 user_id 不在 users 表里的行（应为 0 行）
--    外键正常时不可能出现；有输出说明 FK 被禁用或数据是绕过应用写入的。
SELECT 'orphan_tasks' AS check_item, COUNT(*) AS bad_rows
  FROM tasks t LEFT JOIN users u ON u.id = t.user_id WHERE u.id IS NULL
UNION ALL
SELECT 'orphan_quit_habits', COUNT(*)
  FROM quit_habits h LEFT JOIN users u ON u.id = h.user_id WHERE u.id IS NULL
UNION ALL
SELECT 'orphan_quit_failures', COUNT(*)
  FROM quit_failures f LEFT JOIN users u ON u.id = f.user_id WHERE u.id IS NULL
UNION ALL
SELECT 'orphan_user_settings', COUNT(*)
  FROM user_settings s LEFT JOIN users u ON u.id = s.user_id WHERE u.id IS NULL
UNION ALL
SELECT 'orphan_daily_progress', COUNT(*)
  FROM daily_progress p LEFT JOIN users u ON u.id = p.user_id WHERE u.id IS NULL;

-- 2. 外键完整性：5 张业务表都应挂上 fk_*_user 外键（应有 5 行）
SELECT TABLE_NAME, CONSTRAINT_NAME
  FROM information_schema.REFERENTIAL_CONSTRAINTS
 WHERE CONSTRAINT_SCHEMA = DATABASE()
   AND CONSTRAINT_NAME IN ('fk_tasks_user','fk_quit_user','fk_quit_fail_user','fk_settings_user','fk_daily_user')
 ORDER BY TABLE_NAME;

-- 3. 归属字段非空：user_id 应全部 NOT NULL（0 行 = 通过）
SELECT 'nullable_userid_tasks' AS check_item, COUNT(*) AS bad_rows FROM tasks WHERE user_id IS NULL
UNION ALL
SELECT 'nullable_userid_settings', COUNT(*) FROM user_settings WHERE user_id IS NULL
UNION ALL
SELECT 'nullable_userid_progress', COUNT(*) FROM daily_progress WHERE user_id IS NULL;

-- 4. 弱口令排查：列出全部账号及其哈希方法（scrypt/pbkdf2 均为合格单向哈希）。
--    无法从哈希反推口令强度；弱口令只能从登录日志/撞库判断，人工复核用。
SELECT id, username,
       SUBSTRING_INDEX(SUBSTRING_INDEX(password_hash, '$', 2), '$', -1) AS hash_method,
       LENGTH(password_hash) AS hash_len, created_at
  FROM users ORDER BY id;

-- 5. 密钥入库检查：ai_key 必须全部为 enc:v1: 前缀密文或空串（0 行 = 通过）
SELECT 'plaintext_ai_key' AS check_item, user_id, LENGTH(ai_key) AS key_len
  FROM user_settings
 WHERE ai_key <> '' AND ai_key NOT LIKE 'enc:v1:%';
