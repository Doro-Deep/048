#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 任务队列管理模块
========================================
功能：
    - 定义任务类型（分割、合并、校验）
    - 实现任务排队机制
    - 支持多任务并发执行
    - 任务状态管理（等待、运行、完成、失败、暂停）
    - 任务进度追踪和回调
    - 任务优先级支持

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import sys
import json
import threading
import queue
import uuid
from typing import Dict, List, Optional, Callable, Any
from datetime import datetime
from dataclasses import dataclass, field, asdict
from enum import Enum as PyEnum

# 导入配置模块
from config import Config


# ==================== 任务状态枚举 ====================

class TaskStatus(PyEnum):
    """任务状态枚举"""
    PENDING = "pending"        # 等待中
    RUNNING = "running"        # 运行中
    PAUSED = "paused"          # 已暂停
    COMPLETED = "completed"    # 已完成
    FAILED = "failed"          # 失败
    CANCELLED = "cancelled"    # 已取消


class TaskType(PyEnum):
    """任务类型枚举"""
    SPLIT = "split"      # 文件分割
    MERGE = "merge"      # 文件合并
    VERIFY = "verify"    # 文件校验


class TaskPriority(PyEnum):
    """任务优先级枚举"""
    LOW = 0       # 低优先级
    NORMAL = 1    # 普通优先级（默认）
    HIGH = 2      # 高优先级
    CRITICAL = 3  # 紧急优先级


# ==================== 任务数据类 ====================

@dataclass
class TaskProgress:
    """任务进度数据类"""
    current: float = 0.0          # 当前进度百分比 (0.0 - 100.0)
    bytes_processed: int = 0      # 已处理字节数
    total_bytes: int = 0          # 总字节数
    items_processed: int = 0      # 已处理项目数（如块数）
    total_items: int = 0          # 总项目数
    message: str = ""              # 进度消息
    last_updated: datetime = field(default_factory=datetime.now)


@dataclass
class TaskResult:
    """任务执行结果数据类"""
    success: bool = False          # 是否成功
    output_path: str = ""          # 输出路径（如适用）
    hash_value: str = ""           # 哈希值（如适用）
    chunks_count: int = 0          # 块数（分割/合并任务）
    meta_file_path: str = ""       # 元数据文件路径
    error_message: str = ""        # 错误信息
    details: Dict[str, Any] = field(default_factory=dict)  # 详细信息
    completed_at: datetime = field(default_factory=datetime.now)


@dataclass
class Task:
    """任务数据类"""
    # 基本信息
    task_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])  # 任务ID（8位UUID）
    task_type: TaskType = TaskType.SPLIT    # 任务类型
    name: str = ""                           # 任务名称
    description: str = ""                    # 任务描述

    # 状态信息
    status: TaskStatus = TaskStatus.PENDING  # 任务状态
    priority: TaskPriority = TaskPriority.NORMAL  # 优先级
    progress: TaskProgress = field(default_factory=TaskProgress)  # 进度

    # 任务参数
    parameters: Dict[str, Any] = field(default_factory=dict)  # 执行参数

    # 时间信息
    created_at: datetime = field(default_factory=datetime.now)  # 创建时间
    started_at: Optional[datetime] = None      # 开始时间
    completed_at: Optional[datetime] = None    # 完成时间

    # 执行结果
    result: Optional[TaskResult] = None        # 执行结果

    # 回调函数
    callbacks: Dict[str, List[Callable]] = field(default_factory=lambda: {
        "on_start": [],      # 开始时回调
        "on_progress": [],   # 进度更新时回调
        "on_pause": [],      # 暂停时回调
        "on_resume": [],     # 恢复时回调
        "on_complete": [],   # 完成时回调
        "on_error": [],      # 错误时回调
        "on_cancel": []      # 取消时回调
    })

    def add_callback(self, event: str, callback: Callable):
        """
        添加回调函数

        Args:
            event: 事件类型（on_start, on_progress, on_pause, on_resume, on_complete, on_error, on_cancel）
            callback: 回调函数
        """
        if event in self.callbacks:
            self.callbacks[event].append(callback)

    def trigger_callback(self, event: str, *args, **kwargs):
        """
        触发回调函数

        Args:
            event: 事件类型
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if event in self.callbacks:
            for callback in self.callbacks[event]:
                try:
                    callback(self, *args, **kwargs)
                except Exception:
                    # 忽略回调函数中的错误
                    pass

    def to_dict(self) -> Dict[str, Any]:
        """
        转换为字典（用于序列化）

        Returns:
            字典表示
        """
        return {
            "task_id": self.task_id,
            "task_type": self.task_type.value,
            "name": self.name,
            "description": self.description,
            "status": self.status.value,
            "priority": self.priority.value,
            "progress": {
                "current": self.progress.current,
                "bytes_processed": self.progress.bytes_processed,
                "total_bytes": self.progress.total_bytes,
                "items_processed": self.progress.items_processed,
                "total_items": self.progress.total_items,
                "message": self.progress.message
            },
            "parameters": self.parameters,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result": {
                "success": self.result.success if self.result else False,
                "output_path": self.result.output_path if self.result else "",
                "hash_value": self.result.hash_value if self.result else "",
                "chunks_count": self.result.chunks_count if self.result else 0,
                "meta_file_path": self.result.meta_file_path if self.result else "",
                "error_message": self.result.error_message if self.result else "",
                "details": self.result.details if self.result else {}
            } if self.result else None
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Task':
        """
        从字典创建任务对象

        Args:
            data: 字典数据

        Returns:
            Task 对象
        """
        task = cls(
            task_id=data.get("task_id", str(uuid.uuid4())[:8]),
            task_type=TaskType(data.get("task_type", "split")),
            name=data.get("name", ""),
            description=data.get("description", ""),
            status=TaskStatus(data.get("status", "pending")),
            priority=TaskPriority(data.get("priority", 1)),
            parameters=data.get("parameters", {})
        )

        # 恢复进度
        progress_data = data.get("progress", {})
        task.progress = TaskProgress(
            current=progress_data.get("current", 0.0),
            bytes_processed=progress_data.get("bytes_processed", 0),
            total_bytes=progress_data.get("total_bytes", 0),
            items_processed=progress_data.get("items_processed", 0),
            total_items=progress_data.get("total_items", 0),
            message=progress_data.get("message", "")
        )

        # 恢复时间
        if data.get("created_at"):
            task.created_at = datetime.fromisoformat(data["created_at"])
        if data.get("started_at"):
            task.started_at = datetime.fromisoformat(data["started_at"])
        if data.get("completed_at"):
            task.completed_at = datetime.fromisoformat(data["completed_at"])

        # 恢复结果
        result_data = data.get("result")
        if result_data:
            task.result = TaskResult(
                success=result_data.get("success", False),
                output_path=result_data.get("output_path", ""),
                hash_value=result_data.get("hash_value", ""),
                chunks_count=result_data.get("chunks_count", 0),
                meta_file_path=result_data.get("meta_file_path", ""),
                error_message=result_data.get("error_message", ""),
                details=result_data.get("details", {})
            )

        return task


# ==================== 任务执行器 ====================

class TaskExecutor:
    """任务执行器类

    负责实际执行各种类型的任务：
    - 分割任务
    - 合并任务
    - 校验任务
    """

    def __init__(self):
        """初始化任务执行器"""
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # 默认不暂停

    def execute(self, task: Task) -> TaskResult:
        """
        执行任务

        Args:
            task: 任务对象

        Returns:
            任务执行结果
        """
        # 重置事件
        self._stop_event.clear()
        self._pause_event.set()

        try:
            # 根据任务类型执行不同的操作
            if task.task_type == TaskType.SPLIT:
                return self._execute_split(task)
            elif task.task_type == TaskType.MERGE:
                return self._execute_merge(task)
            elif task.task_type == TaskType.VERIFY:
                return self._execute_verify(task)
            else:
                raise ValueError(f"未知的任务类型: {task.task_type}")

        except Exception as e:
            return TaskResult(
                success=False,
                error_message=str(e),
                details={"error_type": type(e).__name__}
            )

    def stop(self):
        """停止执行"""
        self._stop_event.set()

    def pause(self):
        """暂停执行"""
        self._pause_event.clear()

    def resume(self):
        """恢复执行"""
        self._pause_event.set()

    def _check_stop(self) -> bool:
        """检查是否需要停止

        Returns:
            如果需要停止返回 True
        """
        return self._stop_event.is_set()

    def _wait_for_resume(self):
        """等待恢复执行"""
        self._pause_event.wait()

    def _execute_split(self, task: Task) -> TaskResult:
        """
        执行分割任务

        Args:
            task: 任务对象

        Returns:
            任务结果
        """
        # 导入分割器（延迟导入以避免循环依赖）
        from file_splitter import FileSplitter

        # 获取参数
        params = task.parameters
        file_path = params.get("file_path")
        chunk_size = params.get("chunk_size", Config.DEFAULT_CHUNK_SIZE)
        output_dir = params.get("output_dir")
        hash_algorithm = params.get("hash_algorithm", Config.DEFAULT_HASH_ALGORITHM)

        # 验证参数
        if not file_path:
            raise ValueError("缺少必要参数: file_path")

        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        # 创建分割器
        splitter = FileSplitter(
            chunk_size=chunk_size,
            hash_algorithm=hash_algorithm
        )

        # 设置进度回调
        def progress_callback(progress: float, bytes_processed: int, total_bytes: int):
            # 检查是否需要暂停
            self._wait_for_resume()

            # 检查是否需要停止
            if self._check_stop():
                raise InterruptedError("任务被用户取消")

            # 更新任务进度
            task.progress.current = progress
            task.progress.bytes_processed = bytes_processed
            task.progress.total_bytes = total_bytes
            task.progress.last_updated = datetime.now()

            # 触发进度回调
            task.trigger_callback("on_progress", progress, bytes_processed, total_bytes)

        splitter.set_progress_callback(progress_callback)

        # 执行分割
        result = splitter.split(file_path, output_dir)

        # 构建任务结果
        return TaskResult(
            success=True,
            output_path=result.get("output_dir", ""),
            hash_value=result.get("source_file_hash", ""),
            chunks_count=result.get("total_chunks", 0),
            meta_file_path=result.get("meta_file_path", ""),
            details=result
        )

    def _execute_merge(self, task: Task) -> TaskResult:
        """
        执行合并任务

        Args:
            task: 任务对象

        Returns:
            任务结果
        """
        # 导入合并器
        from file_merger import FileMerger

        # 获取参数
        params = task.parameters
        meta_file_path = params.get("meta_file_path")
        output_file_path = params.get("output_file_path")
        chunks_dir = params.get("chunks_dir")
        verify_chunks = params.get("verify_chunks", True)
        verify_output = params.get("verify_output", True)
        resume_enabled = params.get("resume_enabled", True)

        # 验证参数
        if not meta_file_path:
            raise ValueError("缺少必要参数: meta_file_path")

        if not os.path.exists(meta_file_path):
            raise FileNotFoundError(f"元数据文件不存在: {meta_file_path}")

        # 创建合并器
        merger = FileMerger(
            verify_chunks=verify_chunks,
            verify_output=verify_output
        )

        # 设置断点续传
        merger.set_resume_enabled(resume_enabled)

        # 设置进度回调
        def progress_callback(progress: float, bytes_processed: int, total_bytes: int):
            # 检查是否需要暂停
            self._wait_for_resume()

            # 检查是否需要停止
            if self._check_stop():
                raise InterruptedError("任务被用户取消")

            # 更新任务进度
            task.progress.current = progress
            task.progress.bytes_processed = bytes_processed
            task.progress.total_bytes = total_bytes
            task.progress.last_updated = datetime.now()

            # 触发进度回调
            task.trigger_callback("on_progress", progress, bytes_processed, total_bytes)

        merger.set_progress_callback(progress_callback)

        # 执行合并
        result = merger.merge(
            meta_file_path=meta_file_path,
            output_file_path=output_file_path,
            chunks_dir=chunks_dir
        )

        # 构建任务结果
        return TaskResult(
            success=True,
            output_path=result.get("output_file_path", ""),
            hash_value=result.get("original_file_hash", ""),
            chunks_count=result.get("total_chunks", 0),
            meta_file_path=meta_file_path,
            details=result
        )

    def _execute_verify(self, task: Task) -> TaskResult:
        """
        执行校验任务

        Args:
            task: 任务对象

        Returns:
            任务结果
        """
        # 导入校验器
        from file_verifier import FileVerifier

        # 获取参数
        params = task.parameters
        verify_type = params.get("verify_type", "file")  # file, meta, compare

        if verify_type == "file":
            # 单个文件校验
            file_path = params.get("file_path")
            expected_hash = params.get("expected_hash")
            algorithm = params.get("algorithm", Config.DEFAULT_HASH_ALGORITHM)

            if not file_path:
                raise ValueError("缺少必要参数: file_path")

            if not os.path.exists(file_path):
                raise FileNotFoundError(f"文件不存在: {file_path}")

            # 创建校验器
            verifier = FileVerifier(algorithm)

            # 设置进度回调
            def progress_callback(progress: float, files_processed: int, total_files: int):
                # 检查是否需要暂停
                self._wait_for_resume()

                # 检查是否需要停止
                if self._check_stop():
                    raise InterruptedError("任务被用户取消")

                # 更新任务进度
                task.progress.current = progress
                task.progress.items_processed = files_processed
                task.progress.total_items = total_files
                task.progress.last_updated = datetime.now()

                # 触发进度回调
                task.trigger_callback("on_progress", progress, files_processed, total_files)

            verifier.set_progress_callback(progress_callback)

            # 执行校验
            if expected_hash:
                # 验证模式
                result = verifier.verify_file(file_path, expected_hash, algorithm)
                return TaskResult(
                    success=result['match'],
                    output_path=file_path,
                    hash_value=result['actual_hash'],
                    error_message="" if result['match'] else "哈希值不匹配",
                    details=result
                )
            else:
                # 计算模式
                result = verifier.calculate_hash(file_path, algorithm)
                return TaskResult(
                    success=True,
                    output_path=file_path,
                    hash_value=result['hash_value'],
                    details=result
                )

        elif verify_type == "meta":
            # 从元数据文件校验
            meta_file_path = params.get("meta_file_path")
            chunks_dir = params.get("chunks_dir")
            verify_output = params.get("verify_output", False)
            output_file_path = params.get("output_file_path")

            if not meta_file_path:
                raise ValueError("缺少必要参数: meta_file_path")

            if not os.path.exists(meta_file_path):
                raise FileNotFoundError(f"元数据文件不存在: {meta_file_path}")

            # 创建校验器
            verifier = FileVerifier()

            # 执行校验
            result = verifier.verify_from_meta_file(
                meta_file_path=meta_file_path,
                chunks_dir=chunks_dir,
                verify_output_file=verify_output,
                output_file_path=output_file_path
            )

            return TaskResult(
                success=result['success'],
                meta_file_path=meta_file_path,
                error_message="" if result['success'] else "验证失败",
                details=result
            )

        elif verify_type == "compare":
            # 比较两个文件
            file_path1 = params.get("file_path1")
            file_path2 = params.get("file_path2")
            algorithm = params.get("algorithm", Config.DEFAULT_HASH_ALGORITHM)

            if not file_path1 or not file_path2:
                raise ValueError("缺少必要参数: file_path1 或 file_path2")

            if not os.path.exists(file_path1):
                raise FileNotFoundError(f"文件不存在: {file_path1}")

            if not os.path.exists(file_path2):
                raise FileNotFoundError(f"文件不存在: {file_path2}")

            # 创建校验器
            verifier = FileVerifier(algorithm)

            # 执行比较
            result = verifier.compare_files(file_path1, file_path2, algorithm)

            return TaskResult(
                success=result['match'],
                output_path=f"{file_path1} <-> {file_path2}",
                error_message="" if result['match'] else "文件不相同",
                details=result
            )

        else:
            raise ValueError(f"未知的校验类型: {verify_type}")


# ==================== 任务队列管理器 ====================

class TaskQueueManager:
    """任务队列管理器类

    负责管理任务队列和任务执行：
    - 任务添加、移除、查询
    - 任务优先级排序
    - 多线程并发执行
    - 任务状态管理
    """

    def __init__(self, max_concurrent: int = None):
        """
        初始化任务队列管理器

        Args:
            max_concurrent: 最大并发任务数，默认为 Config.DEFAULT_MAX_CONCURRENT_TASKS
        """
        # 设置最大并发数
        self.max_concurrent = max_concurrent if max_concurrent is not None else Config.DEFAULT_MAX_CONCURRENT_TASKS

        # 任务存储：按任务ID索引
        self._tasks: Dict[str, Task] = {}

        # 优先级队列：存储 (优先级, 任务ID)
        # 使用负数是因为 Python 的 PriorityQueue 是最小堆
        self._pending_queue: queue.PriorityQueue = queue.PriorityQueue()

        # 运行中的任务：任务ID -> 执行器
        self._running_tasks: Dict[str, TaskExecutor] = {}

        # 锁
        self._lock = threading.Lock()

        # 工作线程
        self._workers: List[threading.Thread] = []
        self._stop_event = threading.Event()

        # 全局回调
        self._global_callbacks: Dict[str, List[Callable]] = {
            "on_task_added": [],
            "on_task_started": [],
            "on_task_completed": [],
            "on_task_failed": [],
            "on_task_paused": [],
            "on_task_resumed": [],
            "on_task_cancelled": [],
            "on_queue_empty": []
        }

    def add_global_callback(self, event: str, callback: Callable):
        """
        添加全局回调函数

        Args:
            event: 事件类型
            callback: 回调函数
        """
        if event in self._global_callbacks:
            self._global_callbacks[event].append(callback)

    def _trigger_global_callback(self, event: str, *args, **kwargs):
        """
        触发全局回调函数

        Args:
            event: 事件类型
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if event in self._global_callbacks:
            for callback in self._global_callbacks[event]:
                try:
                    callback(*args, **kwargs)
                except Exception:
                    pass

    def add_task(self, task: Task) -> str:
        """
        添加任务到队列

        Args:
            task: 任务对象

        Returns:
            任务ID
        """
        with self._lock:
            # 检查任务是否已存在
            if task.task_id in self._tasks:
                raise ValueError(f"任务已存在: {task.task_id}")

            # 存储任务
            self._tasks[task.task_id] = task

            # 添加到优先级队列（使用负数实现最大堆）
            priority = -task.priority.value
            self._pending_queue.put((priority, task.task_id))

            # 更新状态
            task.status = TaskStatus.PENDING

            # 触发回调
            task.trigger_callback("on_start")  # 任务被添加时触发 on_start
            self._trigger_global_callback("on_task_added", task)

        return task.task_id

    def create_split_task(
        self,
        file_path: str,
        chunk_size: int = None,
        output_dir: str = None,
        hash_algorithm: str = None,
        name: str = None,
        description: str = None,
        priority: TaskPriority = TaskPriority.NORMAL
    ) -> Task:
        """
        创建分割任务

        Args:
            file_path: 要分割的文件路径
            chunk_size: 块大小（字节）
            output_dir: 输出目录
            hash_algorithm: 哈希算法
            name: 任务名称
            description: 任务描述
            priority: 优先级

        Returns:
            Task 对象
        """
        task = Task(
            task_type=TaskType.SPLIT,
            name=name or f"分割: {os.path.basename(file_path)}",
            description=description or f"分割文件: {file_path}",
            priority=priority,
            parameters={
                "file_path": file_path,
                "chunk_size": chunk_size or Config.DEFAULT_CHUNK_SIZE,
                "output_dir": output_dir,
                "hash_algorithm": hash_algorithm or Config.DEFAULT_HASH_ALGORITHM
            }
        )

        self.add_task(task)
        return task

    def create_merge_task(
        self,
        meta_file_path: str,
        output_file_path: str = None,
        chunks_dir: str = None,
        verify_chunks: bool = True,
        verify_output: bool = True,
        resume_enabled: bool = True,
        name: str = None,
        description: str = None,
        priority: TaskPriority = TaskPriority.NORMAL
    ) -> Task:
        """
        创建合并任务

        Args:
            meta_file_path: 元数据文件路径
            output_file_path: 输出文件路径
            chunks_dir: 块文件目录
            verify_chunks: 是否验证块完整性
            verify_output: 是否验证输出文件
            resume_enabled: 是否启用断点续传
            name: 任务名称
            description: 任务描述
            priority: 优先级

        Returns:
            Task 对象
        """
        task = Task(
            task_type=TaskType.MERGE,
            name=name or f"合并: {os.path.basename(meta_file_path)}",
            description=description or f"从元数据文件合并: {meta_file_path}",
            priority=priority,
            parameters={
                "meta_file_path": meta_file_path,
                "output_file_path": output_file_path,
                "chunks_dir": chunks_dir,
                "verify_chunks": verify_chunks,
                "verify_output": verify_output,
                "resume_enabled": resume_enabled
            }
        )

        self.add_task(task)
        return task

    def create_verify_task(
        self,
        verify_type: str,
        name: str = None,
        description: str = None,
        priority: TaskPriority = TaskPriority.NORMAL,
        **kwargs
    ) -> Task:
        """
        创建校验任务

        Args:
            verify_type: 校验类型 (file, meta, compare)
            name: 任务名称
            description: 任务描述
            priority: 优先级
            **kwargs: 其他参数

        Returns:
            Task 对象
        """
        parameters = {
            "verify_type": verify_type,
            **kwargs
        }

        task = Task(
            task_type=TaskType.VERIFY,
            name=name or f"校验: {verify_type}",
            description=description or f"执行 {verify_type} 类型校验",
            priority=priority,
            parameters=parameters
        )

        self.add_task(task)
        return task

    def get_task(self, task_id: str) -> Optional[Task]:
        """
        获取任务

        Args:
            task_id: 任务ID

        Returns:
            Task 对象，如果不存在返回 None
        """
        with self._lock:
            return self._tasks.get(task_id)

    def get_all_tasks(self) -> List[Task]:
        """
        获取所有任务

        Returns:
            任务列表
        """
        with self._lock:
            return list(self._tasks.values())

    def get_tasks_by_status(self, status: TaskStatus) -> List[Task]:
        """
        按状态获取任务

        Args:
            status: 任务状态

        Returns:
            符合条件的任务列表
        """
        with self._lock:
            return [task for task in self._tasks.values() if task.status == status]

    def get_pending_count(self) -> int:
        """
        获取等待中的任务数量

        Returns:
            等待中的任务数量
        """
        return len(self.get_tasks_by_status(TaskStatus.PENDING))

    def get_running_count(self) -> int:
        """
        获取运行中的任务数量

        Returns:
            运行中的任务数量
        """
        return len(self.get_tasks_by_status(TaskStatus.RUNNING))

    def pause_task(self, task_id: str) -> bool:
        """
        暂停任务

        Args:
            task_id: 任务ID

        Returns:
            是否成功暂停
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False

            if task.status != TaskStatus.RUNNING:
                return False

            # 获取执行器并暂停
            executor = self._running_tasks.get(task_id)
            if executor:
                executor.pause()

            # 更新状态
            task.status = TaskStatus.PAUSED

            # 触发回调
            task.trigger_callback("on_pause")
            self._trigger_global_callback("on_task_paused", task)

            return True

    def resume_task(self, task_id: str) -> bool:
        """
        恢复任务

        Args:
            task_id: 任务ID

        Returns:
            是否成功恢复
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False

            if task.status != TaskStatus.PAUSED:
                return False

            # 获取执行器并恢复
            executor = self._running_tasks.get(task_id)
            if executor:
                executor.resume()

            # 更新状态
            task.status = TaskStatus.RUNNING

            # 触发回调
            task.trigger_callback("on_resume")
            self._trigger_global_callback("on_task_resumed", task)

            return True

    def cancel_task(self, task_id: str) -> bool:
        """
        取消任务

        Args:
            task_id: 任务ID

        Returns:
            是否成功取消
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False

            if task.status in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED]:
                return False

            # 如果任务正在运行，停止执行器
            executor = self._running_tasks.get(task_id)
            if executor:
                executor.stop()

            # 更新状态
            task.status = TaskStatus.CANCELLED

            # 触发回调
            task.trigger_callback("on_cancel")
            self._trigger_global_callback("on_task_cancelled", task)

            return True

    def remove_task(self, task_id: str) -> bool:
        """
        移除任务

        Args:
            task_id: 任务ID

        Returns:
            是否成功移除
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False

            # 只有完成、失败或取消的任务可以移除
            if task.status not in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED]:
                return False

            # 移除任务
            del self._tasks[task_id]

            return True

    def clear_completed(self) -> int:
        """
        清除所有已完成、失败或取消的任务

        Returns:
            清除的任务数量
        """
        with self._lock:
            to_remove = [
                task_id for task_id, task in self._tasks.items()
                if task.status in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED]
            ]

            for task_id in to_remove:
                del self._tasks[task_id]

            return len(to_remove)

    def start(self):
        """
        启动任务队列管理器

        创建工作线程并开始处理任务。
        """
        if self._workers:
            return  # 已经启动

        self._stop_event.clear()

        # 创建工作线程
        for i in range(self.max_concurrent):
            worker = threading.Thread(
                target=self._worker_loop,
                name=f"TaskWorker-{i+1}",
                daemon=True
            )
            worker.start()
            self._workers.append(worker)

    def stop(self):
        """
        停止任务队列管理器

        停止所有工作线程。
        """
        self._stop_event.set()

        # 停止所有运行中的任务
        with self._lock:
            for executor in self._running_tasks.values():
                executor.stop()

        # 等待工作线程结束
        for worker in self._workers:
            if worker.is_alive():
                worker.join(timeout=5.0)

        self._workers.clear()

    def _worker_loop(self):
        """
        工作线程主循环
        """
        while not self._stop_event.is_set():
            try:
                # 从队列获取任务（带超时）
                try:
                    priority, task_id = self._pending_queue.get(timeout=Config.TASK_CHECK_INTERVAL)
                except queue.Empty:
                    continue

                # 执行任务
                self._execute_task(task_id)

            except Exception:
                # 忽略工作线程中的异常
                continue

    def _execute_task(self, task_id: str):
        """
        执行单个任务

        Args:
            task_id: 任务ID
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or task.status != TaskStatus.PENDING:
                return

            # 创建执行器
            executor = TaskExecutor()
            self._running_tasks[task_id] = executor

            # 更新状态
            task.status = TaskStatus.RUNNING
            task.started_at = datetime.now()

            # 触发回调
            self._trigger_global_callback("on_task_started", task)

        try:
            # 执行任务
            result = executor.execute(task)

            # 更新任务状态
            with self._lock:
                task.result = result
                task.completed_at = datetime.now()

                if result.success:
                    task.status = TaskStatus.COMPLETED
                    task.progress.current = 100.0
                    task.trigger_callback("on_complete", result)
                    self._trigger_global_callback("on_task_completed", task, result)
                else:
                    task.status = TaskStatus.FAILED
                    task.trigger_callback("on_error", result.error_message)
                    self._trigger_global_callback("on_task_failed", task, result)

        except InterruptedError:
            # 任务被取消
            with self._lock:
                task.status = TaskStatus.CANCELLED
                task.trigger_callback("on_cancel")
                self._trigger_global_callback("on_task_cancelled", task)

        except Exception as e:
            # 任务执行失败
            with self._lock:
                task.status = TaskStatus.FAILED
                task.result = TaskResult(
                    success=False,
                    error_message=str(e),
                    details={"error_type": type(e).__name__}
                )
                task.completed_at = datetime.now()
                task.trigger_callback("on_error", str(e))
                self._trigger_global_callback("on_task_failed", task, task.result)

        finally:
            # 清理
            with self._lock:
                if task_id in self._running_tasks:
                    del self._running_tasks[task_id]

                # 检查队列是否为空
                if self._pending_queue.empty() and not self._running_tasks:
                    self._trigger_global_callback("on_queue_empty")

    def is_running(self) -> bool:
        """
        检查管理器是否正在运行

        Returns:
            如果正在运行返回 True
        """
        return len(self._workers) > 0


# ==================== 单例实例 ====================

# 默认的任务队列管理器实例
_default_manager: Optional[TaskQueueManager] = None


def get_default_manager(max_concurrent: int = None) -> TaskQueueManager:
    """
    获取默认的任务队列管理器实例

    Args:
        max_concurrent: 最大并发任务数（仅在首次创建时有效）

    Returns:
        TaskQueueManager 实例
    """
    global _default_manager

    if _default_manager is None:
        _default_manager = TaskQueueManager(max_concurrent=max_concurrent)

    return _default_manager
