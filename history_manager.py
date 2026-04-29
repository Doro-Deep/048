#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 历史任务管理模块
========================================
功能：
    - 保存历史任务到JSON文件
    - 从文件加载历史任务
    - 历史任务生命周期管理（过期清理、数量限制）
    - 支持重新执行历史任务
    - 支持查询和筛选历史任务
    - 任务状态持久化

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import json
import threading
from typing import Dict, List, Optional, Callable, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from enum import Enum

# 导入配置和任务模块
from config import Config
from task_queue import Task, TaskType, TaskStatus, TaskPriority


# ==================== 历史任务数据类 ====================

@dataclass
class HistoryTask:
    """历史任务数据类

    用于存储已完成任务的历史记录，支持持久化到文件。
    """
    # 基本信息
    history_id: str  # 历史记录ID
    original_task_id: str  # 原始任务ID
    task_type: str  # 任务类型（split, merge, verify）
    name: str  # 任务名称
    description: str  # 任务描述

    # 执行信息
    status: str  # 最终状态
    parameters: Dict[str, Any]  # 执行参数
    result: Dict[str, Any]  # 执行结果

    # 时间信息
    created_at: datetime  # 创建时间
    started_at: Optional[datetime]  # 开始时间
    completed_at: Optional[datetime]  # 完成时间
    duration_seconds: float = 0.0  # 执行耗时（秒）

    # 重新执行计数
    reexecute_count: int = 0  # 重新执行次数
    last_reexecuted_at: Optional[datetime] = None  # 最后重新执行时间

    # 额外标记
    tags: List[str] = field(default_factory=list)  # 标签
    notes: str = ""  # 备注

    def to_dict(self) -> Dict[str, Any]:
        """
        转换为字典（用于JSON序列化）

        Returns:
            字典表示
        """
        return {
            "history_id": self.history_id,
            "original_task_id": self.original_task_id,
            "task_type": self.task_type,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "parameters": self.parameters,
            "result": self.result,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "reexecute_count": self.reexecute_count,
            "last_reexecuted_at": self.last_reexecuted_at.isoformat() if self.last_reexecuted_at else None,
            "tags": self.tags,
            "notes": self.notes
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'HistoryTask':
        """
        从字典创建历史任务对象

        Args:
            data: 字典数据

        Returns:
            HistoryTask 对象
        """
        # 解析时间字段
        created_at = cls._parse_datetime(data.get("created_at"))
        started_at = cls._parse_datetime(data.get("started_at"))
        completed_at = cls._parse_datetime(data.get("completed_at"))
        last_reexecuted_at = cls._parse_datetime(data.get("last_reexecuted_at"))

        return cls(
            history_id=data.get("history_id", ""),
            original_task_id=data.get("original_task_id", ""),
            task_type=data.get("task_type", "split"),
            name=data.get("name", ""),
            description=data.get("description", ""),
            status=data.get("status", "unknown"),
            parameters=data.get("parameters", {}),
            result=data.get("result", {}),
            created_at=created_at or datetime.now(),
            started_at=started_at,
            completed_at=completed_at,
            duration_seconds=data.get("duration_seconds", 0.0),
            reexecute_count=data.get("reexecute_count", 0),
            last_reexecuted_at=last_reexecuted_at,
            tags=data.get("tags", []),
            notes=data.get("notes", "")
        )

    @staticmethod
    def _parse_datetime(value: str) -> Optional[datetime]:
        """
        解析ISO格式的时间字符串

        Args:
            value: ISO格式的时间字符串

        Returns:
            datetime 对象，如果解析失败返回 None
        """
        if not value:
            return None
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None

    @classmethod
    def from_task(cls, task: Task) -> 'HistoryTask':
        """
        从 Task 对象创建 HistoryTask 对象

        Args:
            task: Task 对象

        Returns:
            HistoryTask 对象
        """
        # 生成历史记录ID（使用时间戳 + 短UUID）
        import uuid
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        short_uuid = str(uuid.uuid4())[:6]
        history_id = f"{timestamp}-{short_uuid}"

        # 计算耗时
        duration = 0.0
        if task.started_at and task.completed_at:
            duration = (task.completed_at - task.started_at).total_seconds()

        return cls(
            history_id=history_id,
            original_task_id=task.task_id,
            task_type=task.task_type.value,
            name=task.name,
            description=task.description,
            status=task.status.value,
            parameters=task.parameters.copy(),
            result=task.result.to_dict() if task.result else {},
            created_at=task.created_at,
            started_at=task.started_at,
            completed_at=task.completed_at,
            duration_seconds=duration
        )

    def to_new_task(self, task_id: str = None) -> Task:
        """
        从历史任务创建新的 Task 对象（用于重新执行）

        Args:
            task_id: 新任务ID（可选）

        Returns:
            Task 对象
        """
        # 转换任务类型
        task_type = TaskType(self.task_type)

        # 转换状态（新任务始终为等待状态）
        status = TaskStatus.PENDING

        # 转换优先级（默认为普通）
        priority = TaskPriority.NORMAL

        # 创建任务对象
        task = Task(
            task_id=task_id or "",
            task_type=task_type,
            name=f"{self.name} (重新执行 #{self.reexecute_count + 1})",
            description=self.description,
            status=status,
            priority=priority,
            parameters=self.parameters.copy()
        )

        return task


# ==================== 历史任务管理器 ====================

class HistoryManager:
    """历史任务管理器类

    负责管理历史任务的持久化和查询：
    - 保存任务到历史记录
    - 从文件加载历史记录
    - 查询和筛选历史记录
    - 清理过期历史记录
    - 重新执行历史任务
    """

    def __init__(self, history_file_path: str = None, max_history_count: int = None):
        """
        初始化历史任务管理器

        Args:
            history_file_path: 历史记录文件路径
            max_history_count: 最大保存的历史记录数量
        """
        # 设置文件路径
        self.history_file_path = history_file_path or Config.get_history_file_path()

        # 设置最大历史记录数
        self.max_history_count = max_history_count or Config.MAX_HISTORY_COUNT

        # 历史记录存储
        self._history: Dict[str, HistoryTask] = {}

        # 锁（用于线程安全）
        self._lock = threading.RLock()

        # 加载已保存的历史记录
        self._load_history()

    def _load_history(self):
        """
        从文件加载历史记录
        """
        with self._lock:
            # 检查文件是否存在
            if not os.path.exists(self.history_file_path):
                return

            try:
                # 读取JSON文件
                with open(self.history_file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)

                # 解析历史记录列表
                history_list = data.get("history", [])
                self._history.clear()

                for item in history_list:
                    try:
                        history_task = HistoryTask.from_dict(item)
                        self._history[history_task.history_id] = history_task
                    except Exception:
                        # 忽略解析失败的记录
                        continue

                # 应用保留策略
                self._apply_retention_policy()

            except (json.JSONDecodeError, KeyError, IOError):
                # 文件损坏或读取失败，清空历史记录
                self._history.clear()

    def _save_history(self):
        """
        保存历史记录到文件
        """
        with self._lock:
            # 确保目录存在
            history_dir = os.path.dirname(self.history_file_path)
            if history_dir and not os.path.exists(history_dir):
                os.makedirs(history_dir, exist_ok=True)

            # 构建要保存的数据
            # 按创建时间倒序排列
            sorted_history = sorted(
                self._history.values(),
                key=lambda x: x.created_at,
                reverse=True
            )

            data = {
                "version": "1.0",
                "created_at": datetime.now().isoformat(),
                "total_count": len(sorted_history),
                "history": [task.to_dict() for task in sorted_history]
            }

            # 写入JSON文件
            try:
                with open(self.history_file_path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except IOError:
                # 写入失败，不抛出异常
                pass

    def _apply_retention_policy(self):
        """
        应用保留策略

        清理超出数量限制或过期的历史记录。
        """
        with self._lock:
            # 按创建时间排序
            sorted_history = sorted(
                self._history.values(),
                key=lambda x: x.created_at,
                reverse=True
            )

            # 计算过期时间
            expire_days = Config.HISTORY_EXPIRE_DAYS
            expire_date = datetime.now() - timedelta(days=expire_days)

            # 保留的记录
            kept_history = {}
            count = 0

            for task in sorted_history:
                # 检查数量限制
                if count >= self.max_history_count:
                    break

                # 检查过期时间
                if task.created_at < expire_date:
                    continue

                # 保留此记录
                kept_history[task.history_id] = task
                count += 1

            # 更新历史记录
            self._history = kept_history

    def add_task(self, task: Task) -> str:
        """
        将任务添加到历史记录

        Args:
            task: Task 对象

        Returns:
            历史记录ID
        """
        with self._lock:
            # 创建历史任务对象
            history_task = HistoryTask.from_task(task)

            # 添加到历史记录
            self._history[history_task.history_id] = history_task

            # 应用保留策略
            self._apply_retention_policy()

            # 保存到文件
            self._save_history()

            return history_task.history_id

    def get_task(self, history_id: str) -> Optional[HistoryTask]:
        """
        获取指定的历史任务

        Args:
            history_id: 历史记录ID

        Returns:
            HistoryTask 对象，如果不存在返回 None
        """
        with self._lock:
            return self._history.get(history_id)

    def get_all_tasks(self) -> List[HistoryTask]:
        """
        获取所有历史任务

        Returns:
            历史任务列表（按创建时间倒序排列）
        """
        with self._lock:
            return sorted(
                self._history.values(),
                key=lambda x: x.created_at,
                reverse=True
            )

    def get_tasks_by_type(self, task_type: str) -> List[HistoryTask]:
        """
        按任务类型筛选历史任务

        Args:
            task_type: 任务类型（split, merge, verify）

        Returns:
            符合条件的历史任务列表
        """
        with self._lock:
            tasks = [
                task for task in self._history.values()
                if task.task_type == task_type
            ]
            return sorted(tasks, key=lambda x: x.created_at, reverse=True)

    def get_tasks_by_status(self, status: str) -> List[HistoryTask]:
        """
        按状态筛选历史任务

        Args:
            status: 状态（completed, failed, cancelled）

        Returns:
            符合条件的历史任务列表
        """
        with self._lock:
            tasks = [
                task for task in self._history.values()
                if task.status == status
            ]
            return sorted(tasks, key=lambda x: x.created_at, reverse=True)

    def get_recent_tasks(self, count: int = 10) -> List[HistoryTask]:
        """
        获取最近的历史任务

        Args:
            count: 返回的任务数量

        Returns:
            最近的历史任务列表
        """
        all_tasks = self.get_all_tasks()
        return all_tasks[:count]

    def search_tasks(
        self,
        keyword: str = None,
        task_type: str = None,
        status: str = None,
        start_date: datetime = None,
        end_date: datetime = None
    ) -> List[HistoryTask]:
        """
        搜索历史任务

        Args:
            keyword: 关键字（在名称和描述中搜索）
            task_type: 任务类型筛选
            status: 状态筛选
            start_date: 开始日期（创建时间 >= start_date）
            end_date: 结束日期（创建时间 <= end_date）

        Returns:
            符合条件的历史任务列表
        """
        with self._lock:
            results = []

            for task in self._history.values():
                # 关键字匹配
                if keyword:
                    keyword_lower = keyword.lower()
                    name_match = keyword_lower in task.name.lower()
                    desc_match = keyword_lower in task.description.lower()
                    if not (name_match or desc_match):
                        continue

                # 任务类型匹配
                if task_type and task.task_type != task_type:
                    continue

                # 状态匹配
                if status and task.status != status:
                    continue

                # 日期范围匹配
                if start_date and task.created_at < start_date:
                    continue
                if end_date and task.created_at > end_date:
                    continue

                # 所有条件都匹配
                results.append(task)

            # 按创建时间倒序排列
            return sorted(results, key=lambda x: x.created_at, reverse=True)

    def update_task_notes(self, history_id: str, notes: str) -> bool:
        """
        更新历史任务的备注

        Args:
            history_id: 历史记录ID
            notes: 新的备注内容

        Returns:
            是否成功更新
        """
        with self._lock:
            task = self._history.get(history_id)
            if not task:
                return False

            task.notes = notes
            self._save_history()
            return True

    def add_task_tags(self, history_id: str, tags: List[str]) -> bool:
        """
        为历史任务添加标签

        Args:
            history_id: 历史记录ID
            tags: 要添加的标签列表

        Returns:
            是否成功添加
        """
        with self._lock:
            task = self._history.get(history_id)
            if not task:
                return False

            # 添加标签（去重）
            for tag in tags:
                if tag not in task.tags:
                    task.tags.append(tag)

            self._save_history()
            return True

    def remove_task_tags(self, history_id: str, tags: List[str]) -> bool:
        """
        移除历史任务的标签

        Args:
            history_id: 历史记录ID
            tags: 要移除的标签列表

        Returns:
            是否成功移除
        """
        with self._lock:
            task = self._history.get(history_id)
            if not task:
                return False

            # 移除标签
            for tag in tags:
                if tag in task.tags:
                    task.tags.remove(tag)

            self._save_history()
            return True

    def delete_task(self, history_id: str) -> bool:
        """
        删除指定的历史任务

        Args:
            history_id: 历史记录ID

        Returns:
            是否成功删除
        """
        with self._lock:
            if history_id not in self._history:
                return False

            del self._history[history_id]
            self._save_history()
            return True

    def clear_all(self) -> int:
        """
        清除所有历史记录

        Returns:
            清除的记录数量
        """
        with self._lock:
            count = len(self._history)
            self._history.clear()
            self._save_history()
            return count

    def prepare_for_reexecute(self, history_id: str) -> Optional[Task]:
        """
        准备重新执行历史任务

        从历史记录创建新的 Task 对象，但不会添加到队列中。

        Args:
            history_id: 历史记录ID

        Returns:
            新的 Task 对象，如果历史记录不存在返回 None
        """
        with self._lock:
            history_task = self._history.get(history_id)
            if not history_task:
                return None

            # 创建新任务
            new_task = history_task.to_new_task()

            return new_task

    def mark_reexecuted(self, history_id: str, new_task: Task = None) -> bool:
        """
        标记历史任务已被重新执行

        Args:
            history_id: 历史记录ID
            new_task: 新执行的任务对象（可选）

        Returns:
            是否成功标记
        """
        with self._lock:
            history_task = self._history.get(history_id)
            if not history_task:
                return False

            # 更新重新执行计数
            history_task.reexecute_count += 1
            history_task.last_reexecuted_at = datetime.now()

            # 如果提供了新任务，保存新任务的结果
            if new_task and new_task.result:
                # 在 result 中添加重新执行的记录
                if "reexecutions" not in history_task.result:
                    history_task.result["reexecutions"] = []

                history_task.result["reexecutions"].append({
                    "executed_at": datetime.now().isoformat(),
                    "task_id": new_task.task_id,
                    "success": new_task.result.success,
                    "error_message": new_task.result.error_message
                })

            self._save_history()
            return True

    def get_statistics(self) -> Dict[str, Any]:
        """
        获取历史记录统计信息

        Returns:
            包含统计信息的字典
        """
        with self._lock:
            total = len(self._history)

            # 按类型统计
            by_type = {}
            for task in self._history.values():
                task_type = task.task_type
                if task_type not in by_type:
                    by_type[task_type] = 0
                by_type[task_type] += 1

            # 按状态统计
            by_status = {}
            for task in self._history.values():
                status = task.status
                if status not in by_status:
                    by_status[status] = 0
                by_status[status] += 1

            # 计算重新执行总数
            total_reexecutions = sum(
                task.reexecute_count for task in self._history.values()
            )

            return {
                "total_count": total,
                "by_type": by_type,
                "by_status": by_status,
                "total_reexecutions": total_reexecutions,
                "max_history_count": self.max_history_count,
                "history_file_path": self.history_file_path
            }


# ==================== 单例实例 ====================

# 默认的历史管理器实例
_default_manager: Optional[HistoryManager] = None


def get_default_manager() -> HistoryManager:
    """
    获取默认的历史任务管理器实例

    Returns:
        HistoryManager 实例
    """
    global _default_manager

    if _default_manager is None:
        _default_manager = HistoryManager()

    return _default_manager
