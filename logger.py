#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 日志记录模块
========================================
功能：
    - 配置日志记录器
    - 支持多种日志级别（DEBUG, INFO, WARNING, ERROR, CRITICAL）
    - 支持文件日志和控制台输出
    - 日志文件按大小轮转
    - 格式化日志输出
    - 支持线程安全的日志记录

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import sys
import logging
import logging.handlers
from typing import Dict, Any, Optional
from datetime import datetime

# 导入配置模块
from config import Config


class LoggerManager:
    """
    日志管理器类

    负责配置和管理应用程序的日志记录系统，
    支持控制台输出和文件输出，并提供日志轮转功能。

    主要特性：
    - 多输出目标：控制台 + 文件
    - 日志轮转：按大小自动分割日志文件
    - 线程安全：使用标准库的线程安全日志机制
    - 格式化输出：包含时间、级别、模块、消息等信息
    """

    # 类级别的实例存储（单例模式）
    _instance: Optional['LoggerManager'] = None
    _lock = None  # 延迟初始化锁

    # 日志级别映射
    _level_map: Dict[str, int] = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL
    }

    def __new__(cls, *args, **kwargs):
        """
        单例模式实现

        确保整个应用程序只有一个日志管理器实例。
        """
        # 双重检查锁定（Double-checked locking）
        if cls._instance is None:
            if cls._lock is None:
                import threading
                cls._lock = threading.Lock()

            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)

        return cls._instance

    def __init__(
        self,
        log_level: str = None,
        log_file: str = None,
        console_output: bool = True,
        file_output: bool = True,
        max_file_size: int = None,
        backup_count: int = None
    ):
        """
        初始化日志管理器

        Args:
            log_level: 日志级别（DEBUG, INFO, WARNING, ERROR, CRITICAL）
            log_file: 日志文件路径
            console_output: 是否输出到控制台
            file_output: 是否输出到文件
            max_file_size: 单个日志文件最大大小（字节）
            backup_count: 保留的备份文件数量
        """
        # 防止重复初始化（单例模式）
        if hasattr(self, '_initialized') and self._initialized:
            return

        # 设置默认值
        self.log_level = log_level or Config.DEFAULT_LOG_LEVEL
        self.log_file = log_file or Config.get_log_file_path()
        self.console_output = console_output
        self.file_output = file_output
        self.max_file_size = max_file_size or Config.LOG_MAX_FILE_SIZE
        self.backup_count = backup_count or Config.LOG_BACKUP_COUNT

        # 日志记录器
        self._logger: Optional[logging.Logger] = None
        self._handlers: list = []

        # 标记为已初始化
        self._initialized = True

        # 配置日志记录器
        self._configure_logger()

    def _configure_logger(self):
        """
        配置日志记录器

        创建控制台处理器和文件处理器，并设置格式化器。
        """
        # 获取根日志记录器
        self._logger = logging.getLogger("FileTools")

        # 设置日志级别
        level = self._level_map.get(self.log_level.upper(), logging.INFO)
        self._logger.setLevel(level)

        # 清除已有的处理器
        self._logger.handlers.clear()
        self._handlers.clear()

        # 防止日志传播到父记录器（避免重复输出）
        self._logger.propagate = False

        # 创建格式化器
        formatter = logging.Formatter(
            fmt=Config.LOG_FORMAT,
            datefmt=Config.LOG_DATE_FORMAT
        )

        # 配置控制台输出
        if self.console_output:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(level)
            console_handler.setFormatter(formatter)
            self._logger.addHandler(console_handler)
            self._handlers.append(console_handler)

        # 配置文件输出
        if self.file_output:
            # 确保日志目录存在
            log_dir = os.path.dirname(self.log_file)
            if log_dir and not os.path.exists(log_dir):
                os.makedirs(log_dir, exist_ok=True)

            # 创建轮转文件处理器
            # 当日志文件达到 max_file_size 时自动轮转
            file_handler = logging.handlers.RotatingFileHandler(
                filename=self.log_file,
                maxBytes=self.max_file_size,
                backupCount=self.backup_count,
                encoding='utf-8',
                delay=False
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            self._logger.addHandler(file_handler)
            self._handlers.append(file_handler)

    def get_logger(self) -> logging.Logger:
        """
        获取日志记录器实例

        Returns:
            logging.Logger 实例
        """
        return self._logger

    def set_level(self, level: str):
        """
        动态设置日志级别

        Args:
            level: 新的日志级别（DEBUG, INFO, WARNING, ERROR, CRITICAL）
        """
        if self._logger is None:
            return

        # 转换为标准库的级别值
        level_value = self._level_map.get(level.upper())
        if level_value is None:
            raise ValueError(f"无效的日志级别: {level}")

        # 设置记录器和所有处理器的级别
        self._logger.setLevel(level_value)
        for handler in self._handlers:
            handler.setLevel(level_value)

        # 更新当前级别
        self.log_level = level.upper()

    def debug(self, msg: str, *args, **kwargs):
        """
        记录 DEBUG 级别的日志

        DEBUG 级别用于详细的调试信息，通常只在开发阶段启用。

        Args:
            msg: 日志消息
            *args: 位置参数（用于消息格式化）
            **kwargs: 关键字参数
        """
        if self._logger:
            self._logger.debug(msg, *args, **kwargs)

    def info(self, msg: str, *args, **kwargs):
        """
        记录 INFO 级别的日志

        INFO 级别用于一般的信息性消息，如操作开始、完成等。

        Args:
            msg: 日志消息
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if self._logger:
            self._logger.info(msg, *args, **kwargs)

    def warning(self, msg: str, *args, **kwargs):
        """
        记录 WARNING 级别的日志

        WARNING 级别用于警告信息，表示可能的问题但不影响程序运行。

        Args:
            msg: 日志消息
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if self._logger:
            self._logger.warning(msg, *args, **kwargs)

    def error(self, msg: str, *args, **kwargs):
        """
        记录 ERROR 级别的日志

        ERROR 级别用于错误信息，表示某个操作失败。

        Args:
            msg: 日志消息
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if self._logger:
            self._logger.error(msg, *args, **kwargs)

    def critical(self, msg: str, *args, **kwargs):
        """
        记录 CRITICAL 级别的日志

        CRITICAL 级别用于严重错误信息，表示程序可能无法继续运行。

        Args:
            msg: 日志消息
            *args: 位置参数
            **kwargs: 关键字参数
        """
        if self._logger:
            self._logger.critical(msg, *args, **kwargs)

    def log_operation(
        self,
        operation: str,
        status: str,
        details: Dict[str, Any] = None,
        level: str = "INFO"
    ):
        """
        记录操作日志的便捷方法

        用于记录文件操作（分割、合并、校验）的开始、完成等状态。

        Args:
            operation: 操作类型（split, merge, verify）
            status: 操作状态（start, complete, failed, paused, resumed）
            details: 详细信息字典
            level: 日志级别
        """
        # 构建日志消息
        message_parts = [f"[{operation.upper()}] {status.upper()}"]

        # 添加详细信息
        if details:
            detail_strs = []
            for key, value in details.items():
                # 格式化值
                if isinstance(value, int) and key in ['size', 'bytes', 'chunk_size']:
                    value_str = Config.get_chunk_size_pretty(value)
                else:
                    value_str = str(value)
                detail_strs.append(f"{key}={value_str}")

            if detail_strs:
                message_parts.append(" | ".join(detail_strs))

        message = " - ".join(message_parts)

        # 根据级别记录日志
        level_method = getattr(self, level.lower(), self.info)
        level_method(message)

    def log_split_start(self, file_path: str, chunk_size: int, total_size: int):
        """
        记录分割操作开始

        Args:
            file_path: 文件路径
            chunk_size: 块大小
            total_size: 文件总大小
        """
        self.log_operation(
            operation="split",
            status="start",
            details={
                "file": os.path.basename(file_path),
                "total_size": total_size,
                "chunk_size": chunk_size
            },
            level="INFO"
        )

    def log_split_complete(
        self,
        file_path: str,
        total_chunks: int,
        total_size: int,
        duration: float,
        meta_file: str
    ):
        """
        记录分割操作完成

        Args:
            file_path: 文件路径
            total_chunks: 总块数
            total_size: 总大小
            duration: 耗时（秒）
            meta_file: 元数据文件路径
        """
        self.log_operation(
            operation="split",
            status="complete",
            details={
                "file": os.path.basename(file_path),
                "chunks": total_chunks,
                "total_size": total_size,
                "duration": f"{duration:.2f}s",
                "meta_file": os.path.basename(meta_file)
            },
            level="INFO"
        )

    def log_merge_start(self, meta_file: str, total_chunks: int):
        """
        记录合并操作开始

        Args:
            meta_file: 元数据文件路径
            total_chunks: 总块数
        """
        self.log_operation(
            operation="merge",
            status="start",
            details={
                "meta_file": os.path.basename(meta_file),
                "chunks": total_chunks
            },
            level="INFO"
        )

    def log_merge_complete(
        self,
        output_file: str,
        total_size: int,
        duration: float,
        hash_value: str = None
    ):
        """
        记录合并操作完成

        Args:
            output_file: 输出文件路径
            total_size: 总大小
            duration: 耗时（秒）
            hash_value: 哈希值（可选）
        """
        details = {
            "file": os.path.basename(output_file),
            "size": total_size,
            "duration": f"{duration:.2f}s"
        }
        if hash_value:
            details["hash"] = hash_value[:16] + "..."  # 只显示前16个字符

        self.log_operation(
            operation="merge",
            status="complete",
            details=details,
            level="INFO"
        )

    def log_verify_start(self, verify_type: str, target: str):
        """
        记录校验操作开始

        Args:
            verify_type: 校验类型（file, meta, compare）
            target: 校验目标
        """
        self.log_operation(
            operation="verify",
            status="start",
            details={
                "type": verify_type,
                "target": os.path.basename(target) if os.path.isfile(target) else target
            },
            level="INFO"
        )

    def log_verify_complete(self, verify_type: str, passed: bool, details: Dict[str, Any] = None):
        """
        记录校验操作完成

        Args:
            verify_type: 校验类型
            passed: 是否通过
            details: 详细信息
        """
        status = "passed" if passed else "failed"
        log_details = {"type": verify_type}

        if details:
            log_details.update(details)

        self.log_operation(
            operation="verify",
            status=status,
            details=log_details,
            level="INFO" if passed else "WARNING"
        )

    def log_error(self, operation: str, error_message: str, file_path: str = None):
        """
        记录错误日志

        Args:
            operation: 操作类型
            error_message: 错误消息
            file_path: 相关文件路径（可选）
        """
        details = {"error": error_message}
        if file_path:
            details["file"] = os.path.basename(file_path)

        self.log_operation(
            operation=operation,
            status="error",
            details=details,
            level="ERROR"
        )

    def log_task_queue(
        self,
        action: str,
        task_id: str,
        task_type: str,
        details: Dict[str, Any] = None
    ):
        """
        记录任务队列操作

        Args:
            action: 操作（add, start, complete, pause, resume, cancel）
            task_id: 任务ID
            task_type: 任务类型
            details: 详细信息
        """
        log_details = {
            "task_id": task_id,
            "type": task_type
        }
        if details:
            log_details.update(details)

        self.log_operation(
            operation="task",
            status=action,
            details=log_details,
            level="INFO"
        )

    def shutdown(self):
        """
        关闭日志管理器

        刷新所有缓冲区并关闭所有处理器。
        """
        if self._logger:
            # 刷新所有处理器
            for handler in self._handlers:
                try:
                    handler.flush()
                    handler.close()
                except Exception:
                    pass

            # 清除处理器
            self._logger.handlers.clear()
            self._handlers.clear()


# ==================== 便捷函数 ====================

def get_logger() -> LoggerManager:
    """
    获取默认的日志管理器实例

    Returns:
        LoggerManager 实例
    """
    return LoggerManager()


def debug(msg: str, *args, **kwargs):
    """便捷函数：记录 DEBUG 日志"""
    get_logger().debug(msg, *args, **kwargs)


def info(msg: str, *args, **kwargs):
    """便捷函数：记录 INFO 日志"""
    get_logger().info(msg, *args, **kwargs)


def warning(msg: str, *args, **kwargs):
    """便捷函数：记录 WARNING 日志"""
    get_logger().warning(msg, *args, **kwargs)


def error(msg: str, *args, **kwargs):
    """便捷函数：记录 ERROR 日志"""
    get_logger().error(msg, *args, **kwargs)


def critical(msg: str, *args, **kwargs):
    """便捷函数：记录 CRITICAL 日志"""
    get_logger().critical(msg, *args, **kwargs)
