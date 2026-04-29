#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 配置模块
========================================
功能：
    - 定义全局常量和默认配置
    - 管理文件分割合并的默认参数
    - 配置日志记录选项
    - 定义支持的哈希算法
    - 提供安全的配置访问和容错机制

作者：FileTools Team
版本：1.1.0
日期：2024
"""

import os
import json
from typing import Any, Optional


class Config:
    """配置管理类，负责管理所有全局配置参数

    安全设计：
    - 所有常量都有默认值备份
    - 提供安全的访问方法，避免 KeyError
    - 支持运行时动态配置
    """

    # ==================== 配置访问安全层 ====================

    # 内部常量存储（用于安全访问和默认值回退）
    _INTERNAL_DEFAULTS = {
        "DEFAULT_CHUNK_SIZE": 100 * 1024 * 1024,  # 100MB
        "MIN_CHUNK_SIZE": 1024,  # 1KB
        "MAX_CHUNK_SIZE": 10 * 1024 * 1024 * 1024,  # 10GB
        "CHUNK_FILE_PATTERN": "{original_name}.part{index:03d}",
        "META_FILE_SUFFIX": ".splitinfo",
        "RESUME_FILE_SUFFIX": ".resume",
        "DEFAULT_HASH_ALGORITHM": "md5",
        "READ_BUFFER_SIZE": 64 * 1024,  # 64KB
        "WRITE_BUFFER_SIZE": 64 * 1024,  # 64KB
        "DEFAULT_LOG_LEVEL": "INFO",
        "LOG_FILE_NAME": "file_tools.log",
        "LOG_FORMAT": "%(asctime)s - %(levelname)s - %(module)s - %(message)s",
        "LOG_DATE_FORMAT": "%Y-%m-%d %H:%M:%S",
        "LOG_MAX_FILE_SIZE": 10 * 1024 * 1024,  # 10MB
        "LOG_BACKUP_COUNT": 5,
        "DEFAULT_MAX_CONCURRENT_TASKS": 3,
        "TASK_CHECK_INTERVAL": 1.0,
        "HISTORY_FILE_NAME": "task_history.json",
        "MAX_HISTORY_COUNT": 100,
        "HISTORY_EXPIRE_DAYS": 30,
        "DATA_DIR_NAME": ".filetools"
    }

    @classmethod
    def _safe_get(cls, name: str, default: Any = None) -> Any:
        """
        安全获取配置值

        如果类属性不存在，返回默认值；
        如果类属性为 None 或无效值，返回内部默认值。

        Args:
            name: 配置项名称
            default: 外部提供的默认值（优先级最低）

        Returns:
            配置值
        """
        # 首先尝试获取类属性
        try:
            value = getattr(cls, name)
            # 检查值是否有效（不是 None）
            if value is not None:
                # 对于字符串，检查是否为空
                if isinstance(value, str) and value == "":
                    pass  # 空字符串无效，使用默认值
                else:
                    return value
        except (AttributeError, TypeError):
            pass  # 属性不存在或访问出错

        # 尝试使用内部默认值
        internal_default = cls._INTERNAL_DEFAULTS.get(name)
        if internal_default is not None:
            return internal_default

        # 最后使用外部提供的默认值
        return default

    @classmethod
    def safe_get_chunk_size(cls) -> int:
        """安全获取默认块大小"""
        return cls._safe_get("DEFAULT_CHUNK_SIZE", 100 * 1024 * 1024)

    @classmethod
    def safe_get_min_chunk_size(cls) -> int:
        """安全获取最小块大小"""
        return cls._safe_get("MIN_CHUNK_SIZE", 1024)

    @classmethod
    def safe_get_max_chunk_size(cls) -> int:
        """安全获取最大块大小"""
        return cls._safe_get("MAX_CHUNK_SIZE", 10 * 1024 * 1024 * 1024)

    @classmethod
    def safe_get_read_buffer(cls) -> int:
        """安全获取读取缓冲区大小"""
        return cls._safe_get("READ_BUFFER_SIZE", 64 * 1024)

    @classmethod
    def safe_get_write_buffer(cls) -> int:
        """安全获取写入缓冲区大小"""
        return cls._safe_get("WRITE_BUFFER_SIZE", 64 * 1024)

    @classmethod
    def safe_get_default_hash(cls) -> str:
        """安全获取默认哈希算法"""
        return cls._safe_get("DEFAULT_HASH_ALGORITHM", "md5")

    @classmethod
    def safe_get_meta_suffix(cls) -> str:
        """安全获取元数据文件后缀"""
        return cls._safe_get("META_FILE_SUFFIX", ".splitinfo")

    @classmethod
    def safe_get_resume_suffix(cls) -> str:
        """安全获取断点文件后缀"""
        return cls._safe_get("RESUME_FILE_SUFFIX", ".resume")

    @classmethod
    def safe_get_chunk_pattern(cls) -> str:
        """安全获取块文件命名模式"""
        return cls._safe_get("CHUNK_FILE_PATTERN", "{original_name}.part{index:03d}")

    # ==================== 默认配置 ====================
    # 默认分割块大小 (单位: 字节)
    # 100MB = 100 * 1024 * 1024 字节
    DEFAULT_CHUNK_SIZE = 100 * 1024 * 1024  # 100MB

    # 最小块大小 (1KB)
    MIN_CHUNK_SIZE = 1024  # 1KB

    # 最大块大小 (10GB)
    MAX_CHUNK_SIZE = 10 * 1024 * 1024 * 1024  # 10GB

    # ==================== 文件命名配置 ====================
    # 分割文件的命名格式
    # 例如：large_file.part001, large_file.part002
    CHUNK_FILE_PATTERN = "{original_name}.part{index:03d}"

    # 分割信息文件的后缀名
    # 用于存储分割时的元数据，包括文件列表、哈希值等
    META_FILE_SUFFIX = ".splitinfo"

    # 断点续传状态文件后缀名
    # 用于存储合并过程中的进度信息
    RESUME_FILE_SUFFIX = ".resume"

    # ==================== 哈希算法配置 ====================
    # 默认使用的哈希算法
    DEFAULT_HASH_ALGORITHM = "md5"

    # 支持的哈希算法列表
    SUPPORTED_HASH_ALGORITHMS = {
        "md5": {
            "name": "MD5",
            "bits": 128,
            "description": "消息摘要算法5，速度快但安全性较低"
        },
        "sha1": {
            "name": "SHA-1",
            "bits": 160,
            "description": "安全哈希算法1，安全性中等"
        },
        "sha256": {
            "name": "SHA-256",
            "bits": 256,
            "description": "安全哈希算法256位，安全性高"
        },
        "sha512": {
            "name": "SHA-512",
            "bits": 512,
            "description": "安全哈希算法512位，安全性极高"
        }
    }

    # ==================== 缓冲区配置 ====================
    # 文件读取缓冲区大小 (用于大文件流式处理)
    # 较小的缓冲区可以减少内存使用，较大的缓冲区可以提高性能
    READ_BUFFER_SIZE = 64 * 1024  # 64KB

    # 文件写入缓冲区大小
    WRITE_BUFFER_SIZE = 64 * 1024  # 64KB

    # ==================== 日志配置 ====================
    # 默认日志级别
    # 可选级别: DEBUG, INFO, WARNING, ERROR, CRITICAL
    DEFAULT_LOG_LEVEL = "INFO"

    # 日志文件的默认名称
    LOG_FILE_NAME = "file_tools.log"

    # 日志格式
    LOG_FORMAT = "%(asctime)s - %(levelname)s - %(module)s - %(message)s"

    # 日志日期格式
    LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

    # 单个日志文件的最大大小 (10MB)
    LOG_MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

    # 保留的日志文件备份数量
    LOG_BACKUP_COUNT = 5

    # ==================== 任务队列配置 ====================
    # 默认最大并发任务数
    DEFAULT_MAX_CONCURRENT_TASKS = 3

    # 任务检查间隔 (秒)
    TASK_CHECK_INTERVAL = 1.0

    # ==================== 历史记录配置 ====================
    # 历史记录文件名称
    HISTORY_FILE_NAME = "task_history.json"

    # 最大保存的历史记录数量
    MAX_HISTORY_COUNT = 100

    # 历史记录过期时间 (天数)
    HISTORY_EXPIRE_DAYS = 30

    # ==================== 数据目录配置 ====================
    # 配置和数据目录名称
    DATA_DIR_NAME = ".filetools"

    # ==================== 方法 ====================

    @classmethod
    def get_chunk_size_pretty(cls, size_bytes: int) -> str:
        """
        将字节大小转换为人类可读的格式

        Args:
            size_bytes: 字节大小

        Returns:
            格式化的字符串，如 "100 MB", "1.5 GB"

        Example:
            >>> Config.get_chunk_size_pretty(1048576)
            '1.00 MB'
        """
        # 定义单位和对应的换算因子
        units = ['B', 'KB', 'MB', 'GB', 'TB']
        unit_index = 0
        size = float(size_bytes)

        # 循环除以1024，直到找到合适的单位
        while size >= 1024 and unit_index < len(units) - 1:
            size /= 1024
            unit_index += 1

        # 返回格式化的字符串，保留2位小数
        return f"{size:.2f} {units[unit_index]}"

    @classmethod
    def parse_size_string(cls, size_string: str) -> int:
        """
        将人类可读的大小字符串转换为字节数

        支持的格式：
            - 纯数字: "1024" -> 1024 B
            - 带单位: "100MB", "1.5 GB", "512KB"

        支持的单位（不区分大小写）:
            - B: 字节
            - KB: 千字节 (1024 B)
            - MB: 兆字节 (1024 KB)
            - GB: 吉字节 (1024 MB)
            - TB: 太字节 (1024 GB)

        Args:
            size_string: 大小字符串，如 "100MB" 或 "1.5 GB"

        Returns:
            对应的字节数

        Raises:
            ValueError: 如果格式不支持或单位无效

        Example:
            >>> Config.parse_size_string("100MB")
            104857600
            >>> Config.parse_size_string("1.5 GB")
            1610612736
        """
        # 移除字符串两端的空白字符
        size_string = size_string.strip().lower()

        # 定义单位和对应的换算因子
        units = {
            'b': 1,
            'kb': 1024,
            'mb': 1024 * 1024,
            'gb': 1024 * 1024 * 1024,
            'tb': 1024 * 1024 * 1024 * 1024
        }

        # 尝试匹配数字和单位
        # 正则表达式模式：匹配数字（可选小数） + 可选空白 + 可选单位
        import re
        match = re.match(r'^(\d+(?:\.\d+)?)\s*([kmgt]?b)?$', size_string)

        if match:
            # 提取数值部分
            value = float(match.group(1))

            # 提取单位部分，默认为字节
            unit = match.group(2) or 'b'

            # 检查单位是否有效
            if unit in units:
                # 计算并返回字节数
                return int(value * units[unit])
            else:
                raise ValueError(f"不支持的单位: {unit}")
        else:
            raise ValueError(
                f"无效的大小格式: {size_string}\n"
                f"支持的格式示例: 1024, 100MB, 1.5 GB, 512KB"
            )

    @classmethod
    def validate_chunk_size(cls, chunk_size: int) -> bool:
        """
        验证块大小是否在有效范围内

        Args:
            chunk_size: 块大小（字节）

        Returns:
            如果在有效范围内返回 True，否则返回 False
        """
        return cls.MIN_CHUNK_SIZE <= chunk_size <= cls.MAX_CHUNK_SIZE

    @classmethod
    def validate_hash_algorithm(cls, algorithm: str) -> bool:
        """
        验证哈希算法是否受支持

        Args:
            algorithm: 哈希算法名称

        Returns:
            如果受支持返回 True，否则返回 False
        """
        return algorithm.lower() in cls.SUPPORTED_HASH_ALGORITHMS

    @classmethod
    def get_supported_algorithms_list(cls) -> list:
        """
        获取支持的哈希算法名称列表

        Returns:
            包含所有支持的算法名称的列表
        """
        return list(cls.SUPPORTED_HASH_ALGORITHMS.keys())

    @classmethod
    def get_data_dir(cls, base_path: str = None) -> str:
        """
        获取数据存储目录的路径

        数据目录用于存储：
            - 任务历史记录
            - 日志文件
            - 临时配置文件

        Args:
            base_path: 基础路径，如果不指定则使用当前工作目录

        Returns:
            数据目录的完整路径
        """
        # 如果没有指定基础路径，使用当前工作目录
        if base_path is None:
            base_path = os.getcwd()

        # 构建数据目录路径
        data_dir = os.path.join(base_path, cls.DATA_DIR_NAME)

        # 确保目录存在
        os.makedirs(data_dir, exist_ok=True)

        return data_dir

    @classmethod
    def get_log_file_path(cls, base_path: str = None) -> str:
        """
        获取日志文件的完整路径（安全版本）

        Args:
            base_path: 基础路径

        Returns:
            日志文件的完整路径
        """
        try:
            data_dir = cls.get_data_dir(base_path)
            log_file_name = cls._safe_get("LOG_FILE_NAME", "file_tools.log")
            return os.path.join(data_dir, log_file_name)
        except Exception:
            # 如果出错，返回默认路径
            base = base_path or os.getcwd()
            return os.path.join(base, "file_tools.log")

    @classmethod
    def get_history_file_path(cls, base_path: str = None) -> str:
        """
        获取历史记录文件的完整路径（安全版本）

        Args:
            base_path: 基础路径

        Returns:
            历史记录文件的完整路径
        """
        try:
            data_dir = cls.get_data_dir(base_path)
            history_file_name = cls._safe_get("HISTORY_FILE_NAME", "task_history.json")
            return os.path.join(data_dir, history_file_name)
        except Exception:
            # 如果出错，返回默认路径
            base = base_path or os.getcwd()
            return os.path.join(base, "task_history.json")

    @classmethod
    def generate_meta_file_path(cls, original_file_path: str) -> str:
        """
        生成分割元数据文件的路径（安全版本）

        Args:
            original_file_path: 原始文件路径

        Returns:
            元数据文件的完整路径
        """
        if not original_file_path:
            return ""

        try:
            suffix = cls._safe_get("META_FILE_SUFFIX", ".splitinfo")
            return original_file_path + suffix
        except Exception:
            # 回退到硬编码的默认后缀
            return original_file_path + ".splitinfo"

    @classmethod
    def generate_resume_file_path(cls, output_file_path: str) -> str:
        """
        生成断点续传状态文件的路径（安全版本）

        Args:
            output_file_path: 输出文件路径

        Returns:
            断点续传状态文件的完整路径
        """
        if not output_file_path:
            return ""

        try:
            suffix = cls._safe_get("RESUME_FILE_SUFFIX", ".resume")
            return output_file_path + suffix
        except Exception:
            # 回退到硬编码的默认后缀
            return output_file_path + ".resume"
