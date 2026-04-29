#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 文件分割模块
========================================
功能：
    - 按指定大小等分分割超大文件
    - 流式处理，内存占用稳定
    - 生成分割元数据文件（包含哈希校验信息）
    - 支持自定义分割参数（块大小、输出目录等）
    - 提供进度回调和状态报告

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import json
import hashlib
from typing import Dict, List, Optional, Callable, Any
from datetime import datetime

# 导入配置模块
from config import Config


class FileSplitter:
    """
    文件分割器类

    该类负责将大文件按指定大小分割成多个小块，
    同时生成元数据文件用于后续的合并和校验。

    主要特性：
    - 流式处理：使用固定大小的缓冲区读取文件，避免内存溢出
    - 进度追踪：支持进度回调函数，实时反馈分割进度
    - 校验支持：自动计算每个块的哈希值，确保数据完整性
    - 元数据管理：生成详细的元数据文件，记录所有分割信息
    """

    def __init__(self, chunk_size: int = None, hash_algorithm: str = None):
        """
        初始化文件分割器

        Args:
            chunk_size: 每个分割块的大小（字节），默认为 Config.DEFAULT_CHUNK_SIZE
            hash_algorithm: 用于计算哈希的算法，默认为 Config.DEFAULT_HASH_ALGORITHM

        Raises:
            ValueError: 如果 chunk_size 不在有效范围内或 hash_algorithm 不受支持
        """
        # 设置块大小，如果未指定则使用默认值
        self.chunk_size = chunk_size if chunk_size is not None else Config.DEFAULT_CHUNK_SIZE

        # 设置哈希算法，如果未指定则使用默认值
        self.hash_algorithm = hash_algorithm if hash_algorithm is not None else Config.DEFAULT_HASH_ALGORITHM

        # 验证参数有效性
        self._validate_parameters()

        # 初始化统计信息
        self.total_chunks = 0  # 总块数
        self.total_bytes = 0  # 总字节数
        self.processed_bytes = 0  # 已处理的字节数
        self.processed_chunks = 0  # 已处理的块数

        # 进度回调函数
        self.progress_callback = None  # 进度回调函数
        self.status_callback = None  # 状态回调函数

    def _validate_parameters(self):
        """
        验证初始化参数的有效性

        检查：
        1. 块大小是否在允许的范围内
        2. 哈希算法是否受支持

        Raises:
            ValueError: 如果参数无效
        """
        # 验证块大小
        if not Config.validate_chunk_size(self.chunk_size):
            raise ValueError(
                f"块大小 {Config.get_chunk_size_pretty(self.chunk_size)} 超出有效范围\n"
                f"有效范围: {Config.get_chunk_size_pretty(Config.MIN_CHUNK_SIZE)} - "
                f"{Config.get_chunk_size_pretty(Config.MAX_CHUNK_SIZE)}"
            )

        # 验证哈希算法
        if not Config.validate_hash_algorithm(self.hash_algorithm):
            raise ValueError(
                f"不支持的哈希算法: {self.hash_algorithm}\n"
                f"支持的算法: {Config.get_supported_algorithms_list()}"
            )

    def set_progress_callback(self, callback: Callable[[float, int, int], None]):
        """
        设置进度回调函数

        回调函数签名：
            callback(progress: float, bytes_processed: int, total_bytes: int)

        参数说明：
            progress: 进度百分比 (0.0 - 100.0)
            bytes_processed: 已处理的字节数
            total_bytes: 总字节数

        Args:
            callback: 回调函数
        """
        self.progress_callback = callback

    def set_status_callback(self, callback: Callable[[str, Dict[str, Any]], None]):
        """
        设置状态回调函数

        回调函数签名：
            callback(status: str, info: Dict[str, Any])

        状态类型：
            "start": 开始分割
            "chunk_start": 开始处理一个新块
            "chunk_complete": 完成一个块的处理
            "complete": 分割完成
            "error": 发生错误

        Args:
            callback: 回调函数
        """
        self.status_callback = callback

    def _report_progress(self):
        """
        报告当前进度

        如果设置了进度回调函数，则调用该函数报告进度。
        """
        if self.progress_callback and self.total_bytes > 0:
            # 计算进度百分比
            progress = (self.processed_bytes / self.total_bytes) * 100
            # 调用回调函数
            self.progress_callback(progress, self.processed_bytes, self.total_bytes)

    def _report_status(self, status: str, info: Dict[str, Any] = None):
        """
        报告状态

        如果设置了状态回调函数，则调用该函数报告状态。

        Args:
            status: 状态类型
            info: 附加信息字典
        """
        if self.status_callback:
            # 如果没有提供信息，使用空字典
            if info is None:
                info = {}
            # 调用回调函数
            self.status_callback(status, info)

    def _calculate_file_hash(self, file_path: str) -> str:
        """
        计算文件的哈希值

        使用流式方式计算，避免大文件内存溢出。

        Args:
            file_path: 文件路径

        Returns:
            十六进制格式的哈希字符串

        Raises:
            IOError: 如果文件无法读取
        """
        # 创建哈希对象
        hash_obj = hashlib.new(self.hash_algorithm)

        # 以二进制模式打开文件
        with open(file_path, 'rb') as f:
            # 循环读取文件内容
            while True:
                # 读取一块数据
                chunk = f.read(Config.READ_BUFFER_SIZE)

                # 如果没有数据了，退出循环
                if not chunk:
                    break

                # 更新哈希对象
                hash_obj.update(chunk)

        # 返回十六进制格式的哈希值
        return hash_obj.hexdigest()

    def split(self, file_path: str, output_dir: str = None) -> Dict[str, Any]:
        """
        分割指定的文件

        主要步骤：
        1. 验证输入文件
        2. 准备输出目录
        3. 流式读取并分割文件
        4. 计算每个块的哈希值
        5. 生成元数据文件

        Args:
            file_path: 要分割的文件路径
            output_dir: 输出目录，默认为文件所在目录

        Returns:
            包含分割结果信息的字典

        Raises:
            FileNotFoundError: 如果输入文件不存在
            ValueError: 如果文件大小为0
            IOError: 如果文件读取或写入失败
        """
        # 记录开始时间，用于计算耗时
        start_time = datetime.now()

        # 验证输入文件
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        if not os.path.isfile(file_path):
            raise ValueError(f"路径不是文件: {file_path}")

        # 获取文件信息
        file_info = self._get_file_info(file_path)
        self.total_bytes = file_info['size']
        original_file_name = file_info['name']

        # 验证文件大小
        if self.total_bytes == 0:
            raise ValueError(f"文件大小为0: {file_path}")

        # 准备输出目录
        if output_dir is None:
            # 如果没有指定输出目录，使用文件所在目录
            output_dir = os.path.dirname(file_path) or '.'

        # 确保输出目录存在
        os.makedirs(output_dir, exist_ok=True)

        # 报告开始状态
        self._report_status("start", {
            "file_path": file_path,
            "file_size": self.total_bytes,
            "chunk_size": self.chunk_size,
            "hash_algorithm": self.hash_algorithm
        })

        # 初始化块信息列表
        chunk_info_list = []

        # 初始化已处理字节数
        self.processed_bytes = 0
        self.processed_chunks = 0

        try:
            # 以二进制只读模式打开源文件
            with open(file_path, 'rb') as source_file:
                # 计算总块数
                # 使用向上取整的方式计算：(a + b - 1) // b
                self.total_chunks = (self.total_bytes + self.chunk_size - 1) // self.chunk_size

                # 循环分割文件
                for chunk_index in range(self.total_chunks):
                    # 报告块开始状态
                    self._report_status("chunk_start", {
                        "chunk_index": chunk_index + 1,
                        "total_chunks": self.total_chunks
                    })

                    # 生成块文件名
                    # 使用配置中的命名模式
                    chunk_file_name = Config.CHUNK_FILE_PATTERN.format(
                        original_name=original_file_name,
                        index=chunk_index + 1
                    )
                    chunk_file_path = os.path.join(output_dir, chunk_file_name)

                    # 创建哈希对象，用于计算这个块的哈希值
                    chunk_hash = hashlib.new(self.hash_algorithm)

                    # 计算当前块的实际大小
                    # 最后一个块可能小于指定的块大小
                    remaining_bytes = self.total_bytes - self.processed_bytes
                    current_chunk_size = min(self.chunk_size, remaining_bytes)

                    # 写入块文件
                    bytes_written = 0

                    # 以二进制写入模式打开块文件
                    with open(chunk_file_path, 'wb') as chunk_file:
                        # 循环读取并写入数据，直到写满一个块
                        while bytes_written < current_chunk_size:
                            # 计算这次要读取的字节数
                            # 不能超过缓冲区大小，也不能超过剩余需要写入的字节数
                            bytes_to_read = min(
                                Config.READ_BUFFER_SIZE,
                                current_chunk_size - bytes_written
                            )

                            # 从源文件读取数据
                            data = source_file.read(bytes_to_read)

                            # 检查是否读取到数据（理论上不应该发生）
                            if not data:
                                break

                            # 写入块文件
                            chunk_file.write(data)

                            # 更新哈希值
                            chunk_hash.update(data)

                            # 更新计数器
                            bytes_written += len(data)
                            self.processed_bytes += len(data)

                            # 报告进度
                            self._report_progress()

                    # 记录这个块的信息
                    chunk_info = {
                        "index": chunk_index + 1,  # 块索引（从1开始）
                        "file_name": chunk_file_name,  # 块文件名
                        "file_path": os.path.abspath(chunk_file_path),  # 绝对路径
                        "size": bytes_written,  # 块大小
                        "hash": chunk_hash.hexdigest(),  # 块的哈希值
                        "offset": self.processed_bytes - bytes_written  # 在源文件中的偏移量
                    }

                    # 将块信息添加到列表
                    chunk_info_list.append(chunk_info)

                    # 更新已处理块数
                    self.processed_chunks += 1

                    # 报告块完成状态
                    self._report_status("chunk_complete", {
                        "chunk_index": chunk_index + 1,
                        "chunk_info": chunk_info
                    })

            # 计算源文件的完整哈希值（用于后续完整性校验）
            source_file_hash = self._calculate_file_hash(file_path)

            # 生成元数据文件
            meta_file_path = self._generate_meta_file(
                original_file_path=file_path,
                original_file_name=original_file_name,
                original_file_size=self.total_bytes,
                original_file_hash=source_file_hash,
                chunk_info_list=chunk_info_list,
                output_dir=output_dir
            )

            # 计算总耗时
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()

            # 准备结果信息
            result = {
                "success": True,
                "operation": "split",
                "source_file": os.path.abspath(file_path),
                "source_file_size": self.total_bytes,
                "source_file_hash": source_file_hash,
                "chunk_size": self.chunk_size,
                "total_chunks": self.total_chunks,
                "output_dir": os.path.abspath(output_dir),
                "meta_file_path": meta_file_path,
                "chunks": chunk_info_list,
                "hash_algorithm": self.hash_algorithm,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "duration_seconds": duration
            }

            # 报告完成状态
            self._report_status("complete", result)

            return result

        except Exception as e:
            # 报告错误状态
            self._report_status("error", {
                "error": str(e),
                "processed_chunks": self.processed_chunks,
                "processed_bytes": self.processed_bytes
            })
            # 重新抛出异常
            raise

    def _get_file_info(self, file_path: str) -> Dict[str, Any]:
        """
        获取文件的基本信息

        Args:
            file_path: 文件路径

        Returns:
            包含文件信息的字典：
            - name: 文件名（不含路径）
            - path: 绝对路径
            - size: 文件大小（字节）
            - extension: 文件扩展名
            - directory: 文件所在目录
        """
        # 获取绝对路径
        abs_path = os.path.abspath(file_path)

        # 获取文件名和目录
        directory, file_name = os.path.split(abs_path)

        # 获取文件名和扩展名
        name, extension = os.path.splitext(file_name)

        # 获取文件大小
        file_size = os.path.getsize(file_path)

        return {
            "name": file_name,
            "base_name": name,
            "extension": extension,
            "path": abs_path,
            "directory": directory,
            "size": file_size
        }

    def _generate_meta_file(
        self,
        original_file_path: str,
        original_file_name: str,
        original_file_size: int,
        original_file_hash: str,
        chunk_info_list: List[Dict[str, Any]],
        output_dir: str
    ) -> str:
        """
        生成分割元数据文件

        元数据文件包含所有必要的信息，用于：
        1. 合并文件时验证所有块是否完整
        2. 验证合并后的文件是否与原始文件一致
        3. 记录分割时的参数和时间信息

        Args:
            original_file_path: 原始文件路径
            original_file_name: 原始文件名
            original_file_size: 原始文件大小
            original_file_hash: 原始文件哈希值
            chunk_info_list: 块信息列表
            output_dir: 输出目录

        Returns:
            元数据文件的路径
        """
        # 构建元数据字典
        meta_data = {
            # 文件版本信息，用于向后兼容
            "version": "1.0",

            # 操作类型
            "operation": "split",

            # 原始文件信息
            "original_file": {
                "path": os.path.abspath(original_file_path),
                "name": original_file_name,
                "size": original_file_size,
                "hash": original_file_hash
            },

            # 分割参数
            "split_parameters": {
                "chunk_size": self.chunk_size,
                "hash_algorithm": self.hash_algorithm,
                "total_chunks": len(chunk_info_list)
            },

            # 所有块的详细信息
            "chunks": chunk_info_list,

            # 时间戳信息
            "timestamps": {
                "created": datetime.now().isoformat()
            }
        }

        # 生成元数据文件路径
        # 使用配置中的后缀名
        meta_file_name = f"{original_file_name}{Config.META_FILE_SUFFIX}"
        meta_file_path = os.path.join(output_dir, meta_file_name)

        # 写入JSON文件
        # ensure_ascii=False 支持中文文件名
        # indent=2 格式化输出，便于阅读
        with open(meta_file_path, 'w', encoding='utf-8') as f:
            json.dump(meta_data, f, ensure_ascii=False, indent=2)

        return meta_file_path

    def get_statistics(self) -> Dict[str, Any]:
        """
        获取分割操作的统计信息

        Returns:
            包含统计信息的字典
        """
        return {
            "total_bytes": self.total_bytes,
            "processed_bytes": self.processed_bytes,
            "total_chunks": self.total_chunks,
            "processed_chunks": self.processed_chunks,
            "chunk_size": self.chunk_size,
            "hash_algorithm": self.hash_algorithm
        }


# ==================== 便捷函数 ====================

def split_file(
    file_path: str,
    chunk_size: int = None,
    output_dir: str = None,
    hash_algorithm: str = None,
    progress_callback: Callable = None,
    status_callback: Callable = None
) -> Dict[str, Any]:
    """
    便捷函数：分割文件

    这是 FileSplitter 类的简化接口，适合大多数场景使用。

    Args:
        file_path: 要分割的文件路径
        chunk_size: 块大小（字节），默认为 100MB
        output_dir: 输出目录，默认为文件所在目录
        hash_algorithm: 哈希算法，默认为 md5
        progress_callback: 进度回调函数
        status_callback: 状态回调函数

    Returns:
        分割结果字典

    Example:
        >>> result = split_file(
        ...     file_path="large_file.iso",
        ...     chunk_size=100*1024*1024,  # 100MB
        ...     hash_algorithm="sha256"
        ... )
        >>> print(f"分割完成，共 {result['total_chunks']} 个块")
    """
    # 创建分割器实例
    splitter = FileSplitter(
        chunk_size=chunk_size,
        hash_algorithm=hash_algorithm
    )

    # 设置回调函数
    if progress_callback:
        splitter.set_progress_callback(progress_callback)
    if status_callback:
        splitter.set_status_callback(status_callback)

    # 执行分割
    return splitter.split(file_path, output_dir)
