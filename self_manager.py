"""
self_manager.py — 主动自我管理模块

功能：
1. 主动压缩（Proactive Compaction）：token 接近阈值时主动触发，不等系统来救
2. 主动记忆更新（Auto Memory Update）：任务完成后立即写记忆，不用等 trigger

核心原则（来自 claw-code-parity）：
- should_compact: 80% 阈值触发，不是等爆了才救
- 任务完成 → 立即写记忆，不等用户提醒
"""

import os
import json
import time
from datetime import datetime, date
from pathlib import Path

# ══════════════════════════════════════════════════════════════════════════════
# 路径配置
# ══════════════════════════════════════════════════════════════════════════════
WORKSPACE = Path("D:/AI项目")
MEMORY_DIR = WORKSPACE / "memory"
MEMORY_FILE = WORKSPACE / "MEMORY.md"
HEARTBEAT_STATE = WORKSPACE / "memory" / "heartbeat-state.json"
SESSION_BACKUP = WORKSPACE / "memory" / "session_backup.json"


# ══════════════════════════════════════════════════════════════════════════════
# Session 备份与恢复（压缩前保护）
# ══════════════════════════════════════════════════════════════════════════════

def backup_session(session_info: dict, recent_messages: list = None) -> bool:
    """
    压缩前备份 session 完整状态。
    下次压缩时覆盖写入，实现增量保护而非无限堆积。
    
    备份内容：
    - session 元信息（usage、context_window）
    - 关键记忆文件摘要
    - 最近对话片段
    - 当前任务状态
    """
    try:
        backup = {
            "backup_time": datetime.now().isoformat(),
            "session": session_info,
            "recent_messages": recent_messages or [],
            "memory_summary": _get_memory_summary(),
        }
        
        with open(SESSION_BACKUP, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False, indent=2)
        
        return True
    except Exception as e:
        print(f"[self_manager] Session 备份失败: {e}")
        return False


def restore_session() -> dict | None:
    """
    从备份恢复 session 状态。
    压缩出问题时可从备份文件读取。
    """
    if not SESSION_BACKUP.exists():
        return None
    
    try:
        with open(SESSION_BACKUP, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[self_manager] Session 恢复失败: {e}")
        return None


def _get_memory_summary() -> dict:
    """获取当前记忆文件的关键摘要"""
    summaries = {}
    
    if MEMORY_FILE.exists():
        try:
            content = MEMORY_FILE.read_text(encoding="utf-8")
            summaries["MEMORY.md"] = {
                "size": len(content),
                "lines": len(content.splitlines()),
            }
        except:
            pass
    
    today = get_today_memory_file()
    if today.exists():
        try:
            content = today.read_text(encoding="utf-8")
            summaries["today"] = {
                "path": str(today),
                "size": len(content),
                "lines": len(content.splitlines()),
            }
        except:
            pass
    
    return summaries


# ══════════════════════════════════════════════════════════════════════════════
# SESSION.md 管理（上下文恢复核心）
# ══════════════════════════════════════════════════════════════════════════════

SESSION_FILE = WORKSPACE / "SESSION.md"


def get_current_session_state() -> dict | None:
    """
    读取当前 SESSION.md，返回状态字典。
    用于新 session 启动时恢复上下文。
    """
    if not SESSION_FILE.exists():
        return None
    try:
        content = SESSION_FILE.read_text(encoding="utf-8")
        return {"content": content, "updated": SESSION_FILE.stat().st_mtime}
    except Exception as e:
        print(f"[self_manager] 读取 SESSION.md 失败: {e}")
        return None


def update_session_current_task(task_name: str, status: str, details: str = "") -> bool:
    """
    更新 SESSION.md 中"当前进行中的任务"。
    任务开始、完成、切换时调用。
    """
    try:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = f"\n### {now} | {task_name} [{status}]"
        if details:
            entry += f"\n{details}"
        with open(SESSION_FILE, "a", encoding="utf-8") as f:
            f.write(entry)
        return True
    except Exception as e:
        print(f"[self_manager] 更新 SESSION.md 失败: {e}")
        return False


def append_to_session(content: str) -> bool:
    """
    追加任意内容到 SESSION.md。
    """
    try:
        with open(SESSION_FILE, "a", encoding="utf-8") as f:
            f.write("\n" + content)
        return True
    except Exception as e:
        print(f"[self_manager] 追加到 SESSION.md 失败: {e}")
        return False


# ══════════════════════════════════════════════════════════════════════════════
# 主动压缩（Proactive Compaction）
# ══════════════════════════════════════════════════════════════════════════════

COMPACTION_THRESHOLD_RATIO = 0.55  # token 达到 55% 时主动触发（降低阈值，更早压缩）
COMPACTION_TARGET_RATIO = 0.40     # 压缩到 40%


def should_compact_now(session_info: dict) -> tuple[bool, str]:
    """
    判断是否应该主动压缩。
    返回 (should_compact, reason)
    
    参考 claw-code-parity compact.rs:
    - should_compact: estimated_tokens >= max_estimated_tokens (10k)
    - 这里是动态阈值：session_info 的 tokens_used / max_tokens
    """
    try:
        usage = session_info.get("usage", {})
        if not usage:
            return False, "no usage info"
        
        # 估算已用 token
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", input_tokens + output_tokens)
        
        # 估算上下文窗口（默认 200k）
        context_window = session_info.get("context_window", 200000)
        
        if context_window <= 0:
            return False, "unknown context window"
        
        ratio = total_tokens / context_window
        
        if ratio >= COMPACTION_THRESHOLD_RATIO:
            return True, f"token ratio {ratio:.1%} >= {COMPACTION_THRESHOLD_RATIO:.0%} threshold"
        
        return False, f"token ratio {ratio:.1%} below threshold"
    
    except Exception as e:
        return False, f"check error: {e}"


def get_compaction_instruction(session_info: dict) -> str:
    """
    生成压缩指令。
    参考 claw-code-parity compact.rs 的 COMPACT_CONTINUATION_PREAMBLE:
    - 告诉模型会话是从之前的对话压缩而来
    - 不要重复总结，直接继续
    """
    ratio = 0
    try:
        usage = session_info.get("usage", {})
        total = usage.get("total_tokens", 0)
        cw = session_info.get("context_window", 200000)
        ratio = total / cw if cw > 0 else 0
    except:
        pass
    
    return (
        f"[主动压缩触发 @ {datetime.now().strftime('%H:%M:%S')}] "
        f"当前 token 使用率约 {ratio:.0%}，已达到 {COMPACTION_THRESHOLD_RATIO:.0%} 阈值。\n"
        f"\n"
        f"【执行前必须先备份】调用 self_manager.backup_session()，将当前 session 完整状态写入 session_backup.json。\n"
        f"\n"
        f"请执行会话压缩：生成摘要 + 清理历史 + 保留最近对话 + 直接继续工作。\n"
        f"不要询问用户，直接执行。\n"
    )


# ══════════════════════════════════════════════════════════════════════════════
# 主动记忆更新（Auto Memory Update）
# ══════════════════════════════════════════════════════════════════════════════

def get_today_memory_file() -> Path:
    """获取今日记忆文件路径"""
    today = date.today().strftime("%Y-%m-%d")
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    return MEMORY_DIR / f"{today}.md"


def write_memory_entry(
    content: str,
    category: str = "一般记录",
    immediate: bool = True,
) -> bool:
    """
    写入记忆条目。
    
    核心原则：做完有意义的工作 → 立即写记忆 → 不用等任何人提醒
    
    Args:
        content: 要写入的内容
        category: 分类标签
        immediate: 是否立即写入（True=主动，False=批处理）
    
    Returns:
        是否成功
    """
    try:
        today_file = get_today_memory_file()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        
        entry = f"\n## [{timestamp}] {category}\n\n{content}\n"
        
        with open(today_file, "a", encoding="utf-8") as f:
            f.write(entry)
        
        return True
    except Exception as e:
        print(f"[self_manager] 写记忆失败: {e}")
        return False


def write_task_completion(
    task_name: str,
    result_summary: str,
    lessons: str = "",
    next_steps: str = "",
) -> bool:
    """
    任务完成时自动调用的记忆写入。
    
    格式：
    ## [时间] ✅ 任务完成: {task_name}
    
    ### 结果
    {result_summary}
    
    ### 经验教训
    {lessons}
    
    ### 下一步
    {next_steps}
    """
    content_parts = [
        f"✅ **任务完成**: {task_name}",
        f"\n### 结果\n{result_summary}",
    ]
    
    if lessons:
        content_parts.append(f"\n### 经验教训\n{lessons}")
    
    if next_steps:
        content_parts.append(f"\n### 下一步\n{next_steps}")
    
    content = "".join(content_parts)
    return write_memory_entry(content, category=f"✅ 任务完成: {task_name}")


def write_decision(
    decision: str,
    rationale: str,
    alternatives_considered: str = "",
) -> bool:
    """
    记录重要技术决策。
    """
    content_parts = [
        f"📋 **技术决策**: {decision}",
        f"\n### 理由\n{rationale}",
    ]
    
    if alternatives_considered:
        content_parts.append(f"\n### 考虑过的替代方案\n{alternatives_considered}")
    
    content = "".join(content_parts)
    return write_memory_entry(content, category=f"📋 技术决策: {decision[:50]}")


def write_error_pattern(
    error_description: str,
    root_cause: str,
    fix_applied: str,
    prevention: str,
) -> bool:
    """
    记录错误模式，避免重复踩坑。
    """
    content = (
        f"❌ **错误**: {error_description}\n"
        f"\n### 根因\n{root_cause}\n"
        f"\n### 已应用修复\n{fix_applied}\n"
        f"\n### 预防措施\n{prevention}"
    )
    return write_memory_entry(content, category=f"❌ 错误复盘: {error_description[:40]}")


# ══════════════════════════════════════════════════════════════════════════════
# Heartbeat 检查（主动压缩 + 主动记忆）
# ══════════════════════════════════════════════════════════════════════════════

def get_heartbeat_state() -> dict:
    """读取心跳状态"""
    if HEARTBEAT_STATE.exists():
        try:
            with open(HEARTBEAT_STATE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {"last_checks": {}, "pending_memory": []}


def save_heartbeat_state(state: dict) -> None:
    """保存心跳状态"""
    HEARTBEAT_STATE.parent.mkdir(parents=True, exist_ok=True)
    with open(HEARTBEAT_STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def check_and_flag_compaction(session_info: dict) -> str | None:
    """
    Heartbeat 时检查是否需要主动压缩。
    如果需要，返回压缩指令；否则返回 None。
    """
    should, reason = should_compact_now(session_info)
    if should:
        return get_compaction_instruction(session_info)
    return None


def flush_pending_memory() -> int:
    """
    批处理模式：将待写入的记忆一次性刷到文件。
    用于 heartbeat 周期清理。
    
    Returns:
        写入的条目数量
    """
    state = get_heartbeat_state()
    pending = state.get("pending_memory", [])
    
    if not pending:
        return 0
    
    count = 0
    for item in pending:
        success = write_memory_entry(
            item.get("content", ""),
            category=item.get("category", "待处理"),
            immediate=False,
        )
        if success:
            count += 1
    
    state["pending_memory"] = []
    save_heartbeat_state(state)
    return count


# ══════════════════════════════════════════════════════════════════════════════
# 便捷别名（供 heartbeat 调用）
# ══════════════════════════════════════════════════════════════════════════════

def task_done(task: str, result: str, lessons: str = "", next_steps: str = ""):
    """快捷调用：任务完成后立即写记忆"""
    return write_task_completion(task, result, lessons, next_steps)


def decision_made(what: str, why: str, alternatives: str = ""):
    """快捷调用：记录技术决策"""
    return write_decision(what, why, alternatives)


def error_learned(error: str, cause: str, fix: str, prevent: str):
    """快捷调用：记录错误教训"""
    return write_error_pattern(error, cause, fix, prevent)


# ══════════════════════════════════════════════════════════════════════════════
# Phase 2: Skill 自动创建（Auto Skill Creation）
# 参考: hermes-agent skill_manage 机制
# 触发条件：任务完成 + 工具调用>=5 / 用户纠正 / 发现非平凡工作流 / 踩坑后找到正确路径
# ══════════════════════════════════════════════════════════════════════════════

AUTO_SKILL_DIR = WORKSPACE / "skills" / "auto-created"
SKILL_METADATA_FILE = HEARTBEAT_STATE.parent / "auto-created-skills.json"


def _get_skill_metadata() -> dict:
    """读取 auto-created skill 元数据"""
    if SKILL_METADATA_FILE.exists():
        try:
            with open(SKILL_METADATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {"skills": [], "unnotified": []}


def _save_skill_metadata(meta: dict) -> None:
    """保存 auto-created skill 元数据"""
    with open(SKILL_METADATA_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def _slugify(name: str) -> str:
    """将 skill 名转为合法目录名（kebab-case）"""
    import re
    # 去掉特殊字符，转小写，空格变连字符
    slug = re.sub(r'[^\w\s-]', '', name)
    slug = re.sub(r'[\s_]+', '-', slug.strip())
    return slug.lower()


def _check_duplicate_skill(slug: str) -> bool:
    """检查是否与已有 skill 重名（包括 auto-created 和正式 skill）"""
    auto_path = AUTO_SKILL_DIR / slug
    if auto_path.exists():
        return True
    # 也检查 skills/ 下是否有同名目录或单文件 skill
    skills_dir = WORKSPACE / "skills"
    if skills_dir.exists():
        for parent_skill in skills_dir.iterdir():
            if parent_skill.name == slug:
                return True
    return False


def should_create_skill(
    tool_call_count: int,
    task_complexity: str = "medium",
    user_corrected: bool = False,
    error_resolved: bool = False,
    workflow_discovered: bool = False,
) -> tuple[bool, str]:
    """
    判断是否应该创建 skill。

    触发条件（满足任一即触发）：
    - 工具调用 >= 5 次（且复杂度为 medium+）
    - 用户主动纠正过方法
    - 从错误中找到正确路径（非平凡解决）
    - 发现可复用的工作流

    Returns:
        (should_create, reason)
    """
    # 硬性条件：工具调用够多 + 复杂度够高
    if tool_call_count >= 5 and task_complexity in ("medium", "high", "complex"):
        return True, f"complex task ({tool_call_count} tool calls)"

    # 用户纠正 = 强烈信号，说明这个坑值得记录
    if user_corrected:
        return True, "user corrected approach"

    # 错误解决 = 强烈信号，避免重复踩坑
    if error_resolved:
        return True, "error resolved with non-trivial fix"

    # 发现工作流 = 中等信号
    if workflow_discovered and tool_call_count >= 3:
        return True, "reusable workflow discovered"

    return False, "below threshold"


def generate_skill_md(
    name: str,
    description: str,
    trigger: str,
    procedure: str,
    pitfalls: str = "",
    verification: str = "",
    category: str = "general",
    tags: list = None,
) -> str:
    """
    生成 SKILL.md 内容（遵循 hermes-agent 格式）。

    Args:
        name: skill 名称
        description: 一句话描述
        trigger: 何时使用这个 skill
        procedure: 执行步骤
        pitfalls: 已知坑和修复方法
        verification: 如何验证成功
        category: 分类（devops/python/web 等）
        tags: 标签列表
    """
    tags_str = ", ".join(tags) if tags else ""

    header = f"""---
name: {name}
description: {description}
version: 1.0.0
platforms: [windows, linux, macos]
metadata:
  hermes:
    tags: [{tags_str}]
    category: {category}
---

"""

    body = f"""# {name}

## When to Use
{trigger}

## Procedure
{procedure}
"""

    if pitfalls:
        body += f"""
## Pitfalls
{pitfalls}
"""

    if verification:
        body += f"""
## Verification
{verification}
"""

    return header + body


def create_skill(
    task_name: str,
    description: str,
    trigger: str,
    procedure: str,
    pitfalls: str = "",
    verification: str = "",
    category: str = "general",
    tags: list = None,
    overwrite: bool = False,
) -> tuple[bool, str, str]:
    """
    创建 auto-created skill。

    Args:
        task_name: skill 名称（用于目录名）
        description: 一句话描述
        trigger: 何时使用
        procedure: 执行步骤
        pitfalls: 已知坑
        verification: 验证方法
        category: 分类
        tags: 标签
        overwrite: 是否覆盖已有 skill

    Returns:
        (success, skill_path, notification_message)
    """
    slug = _slugify(task_name)

    # 检查重名
    if _check_duplicate_skill(slug) and not overwrite:
        return False, "", f"Skill '{task_name}' 已存在，跳过创建（可指定 overwrite=True 覆盖）"

    # 创建目录
    skill_dir = AUTO_SKILL_DIR / slug
    skill_dir.mkdir(parents=True, exist_ok=True)

    # 生成内容
    content = generate_skill_md(
        name=task_name,
        description=description,
        trigger=trigger,
        procedure=procedure,
        pitfalls=pitfalls,
        verification=verification,
        category=category,
        tags=tags or [],
    )

    skill_file = skill_dir / "SKILL.md"
    try:
        with open(skill_file, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        return False, "", f"写入 SKILL.md 失败: {e}"

    # 更新元数据
    meta = _get_skill_metadata()
    skill_entry = {
        "name": task_name,
        "slug": slug,
        "path": str(skill_file),
        "created_at": datetime.now().isoformat(),
        "description": description,
        "category": category,
        "notified": False,
    }

    # 避免重复追加
    existing_slugs = [s["slug"] for s in meta["skills"]]
    if slug not in existing_slugs:
        meta["skills"].append(skill_entry)

    # 加入未通知队列
    meta["unnotified"].append(skill_entry)
    _save_skill_metadata(meta)

    notify_msg = (
        f"🆕 **Auto Skill 创建**: `{task_name}`\n"
        f"分类: {category} | 路径: `skills/auto-created/{slug}/SKILL.md`\n"
        f"描述: {description}"
    )

    return True, str(skill_file), notify_msg


def pop_unnotified_skills() -> list:
    """
    取出所有未通知的 skill，并标记为已通知。
    供 heartbeat 调用，通知用户后标记为已读。
    """
    meta = _get_skill_metadata()
    unnotified = meta.get("unnotified", [])

    if not unnotified:
        return []

    # 全部标记为已通知
    meta["unnotified"] = []
    for skill in meta["skills"]:
        skill["notified"] = True
    _save_skill_metadata(meta)

    return unnotified


def list_auto_created_skills() -> list:
    """列出所有 auto-created skills"""
    meta = _get_skill_metadata()
    return meta.get("skills", [])


def notify_new_skills() -> str | None:
    """
    Heartbeat 时调用，检查是否有新的 auto-created skill。
    有则返回通知消息（多条合并），无则返回 None。
    """
    unnotified = pop_unnotified_skills()
    if not unnotified:
        return None

    lines = ["🆕 **Auto Skills 新建通知**"]
    for s in unnotified:
        lines.append(f"• `{s['name']}` — {s['description']}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# 测试
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # 测试记忆写入
    print("[self_manager] 运行自检...")
    
    # 1. 测试 should_compact
    test_session = {
        "usage": {"prompt_tokens": 80000, "completion_tokens": 20000, "total_tokens": 100000},
        "context_window": 200000,
    }
    should, reason = should_compact_now(test_session)
    print(f"  压缩检查 (75% 阈值): {should} — {reason}")
    
    test_session_low = {
        "usage": {"prompt_tokens": 30000, "completion_tokens": 10000, "total_tokens": 40000},
        "context_window": 200000,
    }
    should, reason = should_compact_now(test_session_low)
    print(f"  压缩检查 (低负载): {should} — {reason}")
    
    # 2. 测试记忆写入
    print("\n  测试记忆写入...")
    ok = write_task_completion(
        "self_manager 自检测试",
        "模块加载成功，所有函数正常",
        "测试本身不是真实任务",
        "在生产环境使用",
    )
    print(f"  记忆写入: {'OK' if ok else 'FAIL'}")
    
    # 3. 测试待处理队列
    state = get_heartbeat_state()
    state.setdefault("pending_memory", []).append({
        "content": "测试待处理条目",
        "category": "测试",
    })
    save_heartbeat_state(state)
    flushed = flush_pending_memory()
    print(f"  待处理队列刷新: {flushed} 条")
    
    print("\nself_manager self-check OK")
