# 附录A 实施：API key AES-256-GCM 加密入库（2026-12-04）

> 「附录A方案确认」指令已收到并执行完毕。本文为改动清单、脚本用法与验收记录。

## 一、改动清单

### server.py

| 内容 | 位置 | 说明 |
|---|---|---|
| 算法开关 | L2030-L2038 | `API_KEY_ALGO = "aes-256-gcm"`；注释块更新为「已确认实施」，TODO(附录A) 移除 |
| 加解密模块 | L2041-L2082 | 原样启用：96-bit nonce、base64(nonce‖ct‖tag)、AAD 绑定 `user_id:purpose`、主密钥 KEY_ENCRYPTION_KEY 校验（32 字节 base64） |
| resolve_api_key | L2134 起 | **删除 .env 过渡回退分支**（DEEPSEEK_API_KEY/AI_API_KEY），key 只从 api_keys 表解（用户 → 系统）；source 仅在命中时标注；base/model 仍读非密 env 配置 |
| 旧链路兼容 ai_config | L1402 起 | 兼容路由的密钥来源收敛：api_keys 系统默认 key（source=api_keys:system）→ 豆包 → env（原豆包分支保留不动） |
| AI 配置 UI 读侧 ai_config_payload | L1481 起 | 自有 key 优先读 api_keys；**命中遗留 user_settings.ai_key 时一次性迁移**（save_api_key 入库 + 清空旧值）；响应只含 keyHint 掩码，无明文 |
| AI 配置 UI 写侧 api_ai_config_put | L1528 起 | key → `save_api_key(uid, "deepseek", key)`（不再写 user_settings.ai_key）；clear 语义 = DELETE 该用户 api_keys 行 + 清空遗留字段；长度校验与 save_api_key 对齐（≤200） |

### 新增运维脚本（项目根，Linux 标准）

| 脚本 | 用法 | 说明 |
|---|---|---|
| `import_api_key.py` | `python3 import_api_key.py [--env <路径>]` | 幂等初始导入：读 .env 的 DEEPSEEK_API_KEY（兼容旧变量名 AI_API_KEY）→ `save_api_key(None, "deepseek", key)` 加密入库（user_id NULL = 系统默认 key）→ 从 .env 删除明文行 → 输出单行 JSON `{"ok","imported","skipped","removed"}`；库中已有相同 key 时 skipped |
| `rotate_master_key.py` | `NEW_KEY_ENCRYPTION_KEY=<新> python3 rotate_master_key.py [--dry-run] [--new-key-file <文件>]` | 主密钥轮换：全表逐行用旧主密钥解密 → 新主密钥重加密回写（algo_version 留痕）→ 第三阶段回读校验（verify_ok）；解密失败/为空的行跳过并计入 decrypt_errors，不动原密文；明文只在内存，不打印不落盘 |

### .env 目标态（本机已达成）

```
PORT / DB_*（口令）/ SESSION_SECRET / SESSION_COOKIE_SECURE / NOTIFY_RETENTION_DAYS  # 非密与既有秘密配置
KEY_ENCRYPTION_KEY=…            # 32 字节 base64 主密钥（本地已实跑轮换一次）
DEEPSEEK_BASE_URL / DEEPSEEK_MODEL   # 模型非密配置
# 无任何 API key 明文行（AI_API_KEY 已由导入脚本删除）
```

## 二、验收记录（7a-7e 全部通过）

| 项 | 结果 |
|---|---|
| a. roundtrip | 9/9 PASS：load 命中系统 key；algo_version=aes-256-gcm；nonce 列=密文前 12 字节、96-bit；密文无明文片段；解密还原一致；AAD 换用途解密被拒 |
| b. 双算法兼容 + 轮换 | 存量 fernet-v1（enc:v1:）临时行 load 解密一致（验后即删）；轮换 --dry-run `{"total":1,"by_algo":{"aes-256-gcm":1},"decrypt_errors":[]}` 与实跑 `{"reencrypted":1,"verify_ok":true}` 均 PASS；实跑后 .env 已换新主密钥，服务重启 + coach 冒烟再次通过 |
| c. .env 明文清除 + 冒烟 | 正则 `^\s*(DEEPSEEK_API_KEY\|AI_API_KEY)=` 无命中（仅存注释占位行）；coach SSE 冒烟 meta/delta/done 无 error；`cron_jobs.py plan --user t4_a_ufnufh` 实跑 `notified:true, model:deepseek-chat`；`remind --dry-run` 正常输出 2 条 |
| d. 残留扫描 | `sk-[a-f0-9]{16,}` 与 DB 口令/SESSION_SECRET 值在 ling/ 全目录及运行日志均无命中；/api/ai/config 响应仅 keyHint 掩码 |
| e. 遗留迁移 + UI | 注入 legacy ai_key → GET 触发迁移：api_keys 新增 aes-256-gcm 行、user_settings.ai_key 清空、keyHint=`sk-l****9f2c`、source=api_keys:user；PUT 保存新 key 后 keyHint=`sk-p****4e8a`；PUT clear 后 api_keys 行删除、hasKey=false、source 回落 api_keys:system |

## 三、遗留与部署注意

1. **上线顺序**：部署后先在 .env 配 KEY_ENCRYPTION_KEY → 临时填 DEEPSEEK_API_KEY → 跑 `import_api_key.py` → 确认 .env 明文行已删 → 重启 → 冒烟（见 deploy_checklist.md G/C/J 节）。
2. **轮换演练**：生产首次上线后建议做一次轮换 dry-run + 实跑（checklist J-7b）。
3. **旧变量名**：resolve_api_key 的 env 回退已删除；若生产 .env 曾用 AI_API_KEY，导入脚本同样识别并删除。
4. 明文 key 只在导入瞬间经过脚本内存；后续全链路（保存/读取/轮换）均为密文存储 + 内存解密。
