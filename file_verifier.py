#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 文件校验模块
========================================
功能：
    - 计算文件的 MD5/SHA 系列哈希值
    - 验证文件完整性（与期望哈希值比较）
    - 批量校验多个文件
    - 验证分割块文件完整性
    - 验证合并后文件与原始文件一致性
    - 提供进度回调和详细验证报告

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import json
import hashlib
from typing import Dict, List, Optional, Callable, Any, Tuple
from datetime import datetime

# 导入配置模块
from config import Config


class FileVerifier:
    """
    文件校验器类

    该类负责计算和验证文件的完整性，支持多种哈希算法，
    可以处理大文件的流式计算，避免内存溢出。

    主要特性：
    - 多算法支持：MD5, SHA-1, SHA-256, SHA-512
    - 流式计算：使用固定缓冲区，支持超大文件
    - 批量验证：支持同时验证多个文件
    - 详细报告：生成完整的验证报告，包括每个文件的状态
    - 进度追踪：支持进度回调函数
    """

    def __init__(self, hash_algorithm: str = None):
        """
        初始化文件校验器

        Args:
            hash_algorithm: 默认使用的哈希算法，默认为 Config.DEFAULT_HASH_ALGORITHM

        Raises:
            ValueError: 如果哈希算法不受支持
        """
        # 设置默认哈希算法
        self.default_algorithm = hash_algorithm if hash_algorithm is not None else Config.DEFAULT_HASH_ALGORITHM

        # 验证算法有效性
        if not Config.validate_hash_algorithm(self.default_algorithm):
            raise ValueError(
                f"不支持的哈希算法: {self.default_algorithm}\n"
                f"支持的算法: {Config.get_supported_algorithms_list()}"
            )

        # 统计信息
        self.total_files = 0  # 总文件数
        self.total_bytes = 0  # 总字节数
        self.processed_files = 0  # 已处理文件数
        self.processed_bytes = 0  # 已处理字节数

        # 进度回调函数
        self.progress_callback = None  # 总体进度回调
        self.file_progress_callback = None  # 单个文件进度回调
        self.status_callback = None  # 状态回调函数

    def set_progress_callback(self, callback: Callable[[float, int, int], None]):
        """
        设置总体进度回调函数

        回调函数签名：
            callback(progress: float, files_processed: int, total_files: int)

        参数说明：
            progress: 进度百分比 (0.0 - 100.0)
            files_processed: 已处理的文件数
            total_files: 总文件数

        Args:
            callback: 回调函数
        """
        self.progress_callback = callback

    def set_file_progress_callback(self, callback: Callable[[str, float, int, int], None]):
        """
        设置单个文件进度回调函数

        回调函数签名：
            callback(file_path: str, progress: float, bytes_processed: int, total_bytes: int)

        参数说明：
            file_path: 当前处理的文件路径
            progress: 当前文件的进度百分比 (0.0 - 100.0)
            bytes_processed: 当前文件已处理的字节数
            total_bytes: 当前文件的总字节数

        Args:
            callback: 回调函数
        """
        self.file_progress_callback = callback

    def set_status_callback(self, callback: Callable[[str, Dict[str, Any]], None]):
        """
        设置状态回调函数

        回调函数签名：
            callback(status: str, info: Dict[str, Any])

        状态类型：
            "start": 开始校验
            "file_start": 开始处理一个文件
            "file_complete": 完成处理一个文件
            "verify_start": 开始验证
            "verify_complete": 完成验证
            "complete": 校验完成
            "error": 发生错误

        Args:
            callback: 回调函数
        """
        self.status_callback = callback

    def _report_progress(self):
        """
        报告总体进度
        """
        if self.progress_callback and self.total_files > 0:
            progress = (self.processed_files / self.total_files) * 100
            self.progress_callback(progress, self.processed_files, self.total_files)

    def _report_file_progress(self, file_path: str, progress: float, bytes_processed: int, total_bytes: int):
        """
        报告单个文件进度

        Args:
            file_path: 文件路径
            progress: 进度百分比
            bytes_processed: 已处理字节数
            total_bytes: 总字节数
        """
        if self.file_progress_callback:
            self.file_progress_callback(file_path, progress, bytes_processed, total_bytes)

    def _report_status(self, status: str, info: Dict[str, Any] = None):
        """
        报告状态

        Args:
            status: 状态类型
            info: 附加信息字典
        """
        if self.status_callback:
            if info is None:
                info = {}
            self.status_callback(status, info)

    def calculate_hash(
        self,
        file_path: str,
        algorithm: str = None,
        include_metadata: bool = False
    ) -> Dict[str, Any]:
        """
        计算单个文件的哈希值

        使用流式方式计算，避免大文件内存溢出。

        Args:
            file_path: 文件路径
            algorithm: 哈希算法，默认为初始化时指定的默认算法
            include_metadata: 是否包含文件元数据（大小、修改时间等）

        Returns:
            包含哈希值和相关信息的字典

        Raises:
            FileNotFoundError: 如果文件不存在
            ValueError: 如果算法不支持
            IOError: 如果文件无法读取
        """
        # 验证文件是否存在
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        if not os.path.isfile(file_path):
            raise ValueError(f"路径不是文件: {file_path}")

        # 确定使用的算法
        if algorithm is None:
            algorithm = self.default_algorithm

        # 验证算法有效性
        if not Config.validate_hash_algorithm(algorithm):
            raise ValueError(
                f"不支持的哈希算法: {algorithm}\n"
                f"支持的算法: {Config.get_supported_algorithms_list()}"
            )

        # 获取文件信息
        file_size = os.path.getsize(file_path)
        file_stat = os.stat(file_path)

        # 报告文件开始状态
        self._report_status("file_start", {
            "file_path": file_path,
            "file_size": file_size,
            "algorithm": algorithm
        })

        # 初始化哈希对象
        hash_obj = hashlib.new(algorithm)
        bytes_processed = 0

        # 流式计算哈希值
        with open(file_path, 'rb') as f:
            while True:
                # 读取一块数据
                chunk = f.read(Config.READ_BUFFER_SIZE)

                # 如果没有数据了，退出循环
                if not chunk:
                    break

                # 更新哈希对象
                hash_obj.update(chunk)

                # 更新已处理字节数
                bytes_processed += len(chunk)

                # 报告文件进度
                if file_size > 0:
                    progress = (bytes_processed / file_size) * 100
                    self._report_file_progress(file_path, progress, bytes_processed, file_size)

        # 获取十六进制格式的哈希值
        hash_value = hash_obj.hexdigest()

        # 构建结果
        result = {
            "file_path": os.path.abspath(file_path),
            "file_name": os.path.basename(file_path),
            "file_size": file_size,
            "hash_algorithm": algorithm,
            "hash_value": hash_value,
            "calculated_at": datetime.now().isoformat()
        }

        # 如果需要包含元数据
        if include_metadata:
            result["metadata"] = {
                "creation_time": datetime.fromtimestamp(file_stat.st_ctime).isoformat(),
                "modification_time": datetime.fromtimestamp(file_stat.st_mtime).isoformat(),
                "access_time": datetime.fromtimestamp(file_stat.st_atime).isoformat()
            }

        # 报告文件完成状态
        self._report_status("file_complete", result)

        return result

    def calculate_hash_multiple(
        self,
        file_paths: List[str],
        algorithm: str = None,
        include_metadata: bool = False
    ) -> Dict[str, Any]:
        """
        批量计算多个文件的哈希值

        Args:
            file_paths: 文件路径列表
            algorithm: 哈希算法
            include_metadata: 是否包含元数据

        Returns:
            包含所有文件哈希值的汇总字典

        Raises:
            ValueError: 如果文件列表为空
        """
        if not file_paths:
            raise ValueError("文件列表不能为空")

        # 记录开始时间
        start_time = datetime.now()

        # 初始化统计
        self.total_files = len(file_paths)
        self.processed_files = 0
        self.total_bytes = 0
        self.processed_bytes = 0

        # 计算总字节数
        for file_path in file_paths:
            if os.path.exists(file_path) and os.path.isfile(file_path):
                self.total_bytes += os.path.getsize(file_path)

        # 报告开始状态
        self._report_status("start", {
            "total_files": self.total_files,
            "total_bytes": self.total_bytes,
            "algorithm": algorithm or self.default_algorithm
        })

        # 结果列表
        results = []
        errors = []

        # 逐个处理文件
        for file_path in file_paths:
            try:
                # 计算单个文件的哈希值
                result = self.calculate_hash(file_path, algorithm, include_metadata)
                results.append(result)

                # 更新统计
                self.processed_files += 1
                self.processed_bytes += result['file_size']

                # 报告总体进度
                self._report_progress()

            except Exception as e:
                # 记录错误
                errors.append({
                    "file_path": file_path,
                    "error": str(e),
                    "error_type": type(e).__name__
                })

                # 更新统计（即使失败也计数）
                self.processed_files += 1

                # 报告错误状态
                self._report_status("error", {
                    "file_path": file_path,
                    "error": str(e)
                })

        # 计算总耗时
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # 构建汇总结果
        summary = {
            "success": len(errors) == 0,
            "operation": "calculate_hash_multiple",
            "total_files": self.total_files,
            "processed_files": self.processed_files,
            "success_count": len(results),
            "error_count": len(errors),
            "total_bytes": self.total_bytes,
            "processed_bytes": self.processed_bytes,
            "hash_algorithm": algorithm or self.default_algorithm,
            "results": results,
            "errors": errors,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": duration
        }

        # 报告完成状态
        self._report_status("complete", summary)

        return summary

    def verify_file(
        self,
        file_path: str,
        expected_hash: str,
        algorithm: str = None
    ) -> Dict[str, Any]:
        """
        验证单个文件的完整性

        计算文件的哈希值并与期望值比较。

        Args:
            file_path: 文件路径
            expected_hash: 期望的哈希值
            algorithm: 哈希算法

        Returns:
            包含验证结果的字典
        """
        # 报告验证开始状态
        self._report_status("verify_start", {
            "file_path": file_path,
            "expected_hash": expected_hash
        })

        # 计算实际哈希值
        hash_result = self.calculate_hash(file_path, algorithm)
        actual_hash = hash_result['hash_value']

        # 比较哈希值
        match = (actual_hash.lower() == expected_hash.lower())

        # 构建验证结果
        result = {
            "success": True,
            "operation": "verify_file",
            "file_path": hash_result['file_path'],
            "file_name": hash_result['file_name'],
            "file_size": hash_result['file_size'],
            "hash_algorithm": hash_result['hash_algorithm'],
            "expected_hash": expected_hash,
            "actual_hash": actual_hash,
            "match": match,
            "verified_at": datetime.now().isoformat()
        }

        # 报告验证完成状态
        self._report_status("verify_complete", result)

        return result

    def verify_files(
        self,
        file_hash_pairs: List[Tuple[str, str]],
        algorithm: str = None
    ) -> Dict[str, Any]:
        """
        批量验证多个文件的完整性

        Args:
            file_hash_pairs: 文件路径和期望哈希值的元组列表
            algorithm: 哈希算法

        Returns:
            包含所有验证结果的汇总字典
        """
        if not file_hash_pairs:
            raise ValueError("文件哈希对列表不能为空")

        # 记录开始时间
        start_time = datetime.now()

        # 初始化统计
        self.total_files = len(file_hash_pairs)
        self.processed_files = 0

        # 报告开始状态
        self._report_status("start", {
            "total_files": self.total_files,
            "operation": "verify_files"
        })

        # 结果列表
        passed = []
        failed = []
        errors = []

        # 逐个验证文件
        for file_path, expected_hash in file_hash_pairs:
            try:
                # 验证单个文件
                result = self.verify_file(file_path, expected_hash, algorithm)

                # 根据结果分类
                if result['match']:
                    passed.append(result)
                else:
                    failed.append(result)

                # 更新统计
                self.processed_files += 1

                # 报告总体进度
                self._report_progress()

            except Exception as e:
                # 记录错误
                errors.append({
                    "file_path": file_path,
                    "expected_hash": expected_hash,
                    "error": str(e),
                    "error_type": type(e).__name__
                })

                # 更新统计
                self.processed_files += 1

                # 报告错误状态
                self._report_status("error", {
                    "file_path": file_path,
                    "error": str(e)
                })

        # 计算总耗时
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # 构建汇总结果
        summary = {
            "success": len(failed) == 0 and len(errors) == 0,
            "operation": "verify_files",
            "total_files": self.total_files,
            "processed_files": self.processed_files,
            "passed_count": len(passed),
            "failed_count": len(failed),
            "error_count": len(errors),
            "hash_algorithm": algorithm or self.default_algorithm,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": duration
        }

        # 报告完成状态
        self._report_status("complete", summary)

        return summary

    def verify_from_meta_file(
        self,
        meta_file_path: str,
        chunks_dir: str = None,
        verify_output_file: bool = False,
        output_file_path: str = None
    ) -> Dict[str, Any]:
        """
        从元数据文件验证所有相关文件的完整性

        可以验证：
        1. 所有分割块文件的完整性
        2. （可选）合并后输出文件的完整性

        Args:
            meta_file_path: 元数据文件路径
            chunks_dir: 块文件所在目录
            verify_output_file: 是否验证输出文件
            output_file_path: 输出文件路径（仅当 verify_output_file=True 时需要）

        Returns:
            包含验证结果的汇总字典
        """
        # 加载元数据文件
        if not os.path.exists(meta_file_path):
            raise FileNotFoundError(f"元数据文件不存在: {meta_file_path}")

        with open(meta_file_path, 'r', encoding='utf-8') as f:
            meta_data = json.load(f)

        # 获取哈希算法
        hash_algorithm = meta_data.get('split_parameters', {}).get('hash_algorithm', 'md5')

        # 获取块信息列表
        chunk_info_list = meta_data.get('chunks', [])

        # 构建文件哈希对列表
        file_hash_pairs = []

        # 确定块文件目录
        if chunks_dir is None:
            chunks_dir = os.path.dirname(meta_file_path) or '.'

        # 处理每个块
        for chunk_info in chunk_info_list:
            # 构建块文件路径
            if 'file_path' in chunk_info and os.path.exists(chunk_info['file_path']):
                chunk_file_path = chunk_info['file_path']
            else:
                chunk_file_path = os.path.join(chunks_dir, chunk_info['file_name'])

            # 添加到验证列表
            file_hash_pairs.append((chunk_file_path, chunk_info['hash']))

        # 报告开始状态
        self._report_status("start", {
            "meta_file_path": meta_file_path,
            "total_chunks": len(chunk_info_list),
            "verify_output_file": verify_output_file
        })

        # 验证块文件
        chunks_result = self.verify_files(file_hash_pairs, hash_algorithm)

        # 准备结果
        result = {
            "success": chunks_result['success'],
            "operation": "verify_from_meta_file",
            "meta_file_path": meta_file_path,
            "hash_algorithm": hash_algorithm,
            "chunks_verification": chunks_result
        }

        # 如果需要验证输出文件
        if verify_output_file:
            # 确定输出文件路径
            if output_file_path is None:
                # 使用元数据中记录的原始文件名
                original_file_name = meta_data['original_file']['name']
                meta_dir = os.path.dirname(meta_file_path) or '.'
                output_file_path = os.path.join(meta_dir, original_file_name)

            # 获取期望的哈希值
            expected_hash = meta_data['original_file']['hash']

            # 验证输出文件
            output_result = self.verify_file(output_file_path, expected_hash, hash_algorithm)

            # 添加到结果
            result['output_verification'] = output_result
            result['success'] = result['success'] and output_result['match']

        return result

    def compare_files(
        self,
        file_path1: str,
        file_path2: str,
        algorithm: str = None
    ) -> Dict[str, Any]:
        """
        比较两个文件是否相同

        通过比较哈希值来判断文件是否相同。

        Args:
            file_path1: 第一个文件路径
            file_path2: 第二个文件路径
            algorithm: 哈希算法

        Returns:
            包含比较结果的字典
        """
        # 计算两个文件的哈希值
        hash1 = self.calculate_hash(file_path1, algorithm)
        hash2 = self.calculate_hash(file_path2, algorithm)

        # 比较哈希值
        match = (hash1['hash_value'].lower() == hash2['hash_value'].lower())

        # 构建结果
        result = {
            "success": True,
            "operation": "compare_files",
            "file1": {
                "path": hash1['file_path'],
                "name": hash1['file_name'],
                "size": hash1['file_size'],
                "hash": hash1['hash_value']
            },
            "file2": {
                "path": hash2['file_path'],
                "name": hash2['file_name'],
                "size": hash2['file_size'],
                "hash": hash2['hash_value']
            },
            "hash_algorithm": hash1['hash_algorithm'],
            "match": match,
            "size_match": (hash1['file_size'] == hash2['file_size']),
            "compared_at": datetime.now().isoformat()
        }

        return result

    def get_statistics(self) -> Dict[str, Any]:
        """
        获取校验操作的统计信息

        Returns:
            包含统计信息的字典
        """
        return {
            "total_files": self.total_files,
            "processed_files": self.processed_files,
            "total_bytes": self.total_bytes,
            "processed_bytes": self.processed_bytes,
            "default_algorithm": self.default_algorithm
        }


# ==================== 便捷函数 ====================

def calculate_file_hash(
    file_path: str,
    algorithm: str = None,
    progress_callback: Callable = None,
    file_progress_callback: Callable = None
) -> str:
    """
    便捷函数：计算单个文件的哈希值

    Args:
        file_path: 文件路径
        algorithm: 哈希算法
        progress_callback: 总体进度回调
        file_progress_callback: 单个文件进度回调

    Returns:
        十六进制格式的哈希字符串

    Example:
        >>> hash_value = calculate_file_hash("large_file.iso", algorithm="sha256")
        >>> print(f"SHA-256: {hash_value}")
    """
    verifier = FileVerifier(algorithm)

    if progress_callback:
        verifier.set_progress_callback(progress_callback)
    if file_progress_callback:
        verifier.set_file_progress_callback(file_progress_callback)

    result = verifier.calculate_hash(file_path, algorithm)
    return result['hash_value']


def verify_file_integrity(
    file_path: str,
    expected_hash: str,
    algorithm: str = None
) -> bool:
    """
    便捷函数：验证文件完整性

    Args:
        file_path: 文件路径
        expected_hash: 期望的哈希值
        algorithm: 哈希算法

    Returns:
        如果哈希值匹配返回 True，否则返回 False

    Example:
        >>> is_valid = verify_file_integrity(
        ...     "large_file.iso",
        ...     "a1b2c3d4e5f6...",
        ...     algorithm="sha256"
        ... )
        >>> print(f"文件完整性验证: {'通过' if is_valid else '失败'}")
    """
    verifier = FileVerifier(algorithm)
    result = verifier.verify_file(file_path, expected_hash, algorithm)
    return result['match']
