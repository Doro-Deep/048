#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 文件合并模块
========================================
功能：
    - 按顺序批量合并分割后的文件块
    - 支持断点续传（中断后可从中断处继续）
    - 读取元数据文件获取合并信息
    - 实时验证每个块的完整性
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


class FileMerger:
    """
    文件合并器类

    该类负责将分割后的文件块重新合并为完整的文件，
    支持断点续传功能，并在合并过程中进行完整性验证。

    主要特性：
    - 顺序合并：严格按照块的顺序合并，确保文件结构正确
    - 断点续传：记录合并进度，中断后可从中断处继续
    - 完整性验证：合并前验证每个块的哈希值
    - 流式处理：使用固定大小的缓冲区，避免内存溢出
    """

    def __init__(self, verify_chunks: bool = True, verify_output: bool = True):
        """
        初始化文件合并器

        Args:
            verify_chunks: 是否在合并前验证每个块的完整性，默认为 True
            verify_output: 是否在合并后验证输出文件的完整性，默认为 True
        """
        # 验证选项
        self.verify_chunks = verify_chunks  # 是否验证块完整性
        self.verify_output = verify_output  # 是否验证输出文件完整性

        # 元数据信息
        self.meta_data = None  # 元数据字典
        self.chunk_info_list = []  # 块信息列表

        # 统计信息
        self.total_chunks = 0  # 总块数
        self.total_bytes = 0  # 总字节数
        self.processed_bytes = 0  # 已处理的字节数
        self.processed_chunks = 0  # 已处理的块数

        # 进度回调函数
        self.progress_callback = None  # 进度回调函数
        self.status_callback = None  # 状态回调函数

        # 断点续传相关
        self.resume_enabled = True  # 是否启用断点续传
        self.resume_file_path = None  # 断点状态文件路径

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
            "start": 开始合并
            "load_meta": 加载元数据完成
            "verify_start": 开始验证块
            "verify_complete": 验证块完成
            "chunk_start": 开始合并一个块
            "chunk_complete": 完成合并一个块
            "resume_detected": 检测到断点续传状态
            "output_verify_start": 开始验证输出文件
            "output_verify_complete": 完成验证输出文件
            "complete": 合并完成
            "error": 发生错误

        Args:
            callback: 回调函数
        """
        self.status_callback = callback

    def set_resume_enabled(self, enabled: bool):
        """
        设置是否启用断点续传功能

        Args:
            enabled: True 启用，False 禁用
        """
        self.resume_enabled = enabled

    def _report_progress(self):
        """
        报告当前进度
        """
        if self.progress_callback and self.total_bytes > 0:
            progress = (self.processed_bytes / self.total_bytes) * 100
            self.progress_callback(progress, self.processed_bytes, self.total_bytes)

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

    def _calculate_hash(self, file_path: str, hash_algorithm: str) -> str:
        """
        计算文件的哈希值

        使用流式方式计算，避免大文件内存溢出。

        Args:
            file_path: 文件路径
            hash_algorithm: 哈希算法名称

        Returns:
            十六进制格式的哈希字符串

        Raises:
            IOError: 如果文件无法读取
        """
        hash_obj = hashlib.new(hash_algorithm)

        with open(file_path, 'rb') as f:
            while True:
                chunk = f.read(Config.READ_BUFFER_SIZE)
                if not chunk:
                    break
                hash_obj.update(chunk)

        return hash_obj.hexdigest()

    def load_meta_file(self, meta_file_path: str) -> Dict[str, Any]:
        """
        加载分割元数据文件

        元数据文件包含：
        - 原始文件信息
        - 分割参数
        - 所有块的详细信息

        Args:
            meta_file_path: 元数据文件路径

        Returns:
            元数据字典

        Raises:
            FileNotFoundError: 如果元数据文件不存在
            ValueError: 如果元数据文件格式无效
            json.JSONDecodeError: 如果JSON解析失败
        """
        # 验证元数据文件是否存在
        if not os.path.exists(meta_file_path):
            raise FileNotFoundError(f"元数据文件不存在: {meta_file_path}")

        if not os.path.isfile(meta_file_path):
            raise ValueError(f"路径不是文件: {meta_file_path}")

        # 读取并解析JSON文件
        with open(meta_file_path, 'r', encoding='utf-8') as f:
            self.meta_data = json.load(f)

        # 验证元数据格式
        self._validate_meta_data()

        # 提取块信息列表
        self.chunk_info_list = self.meta_data.get('chunks', [])
        self.total_chunks = len(self.chunk_info_list)

        # 获取原始文件大小
        original_file_info = self.meta_data.get('original_file', {})
        self.total_bytes = original_file_info.get('size', 0)

        # 报告加载完成状态
        self._report_status("load_meta", {
            "meta_file_path": meta_file_path,
            "meta_data": self.meta_data
        })

        return self.meta_data

    def _validate_meta_data(self):
        """
        验证元数据格式的有效性

        检查必需的字段是否存在：
        - version: 版本号
        - original_file: 原始文件信息
        - chunks: 块信息列表
        - split_parameters: 分割参数

        Raises:
            ValueError: 如果元数据格式无效
        """
        if self.meta_data is None:
            raise ValueError("元数据为空")

        # 检查版本号
        if 'version' not in self.meta_data:
            raise ValueError("元数据缺少版本号")

        # 检查原始文件信息
        if 'original_file' not in self.meta_data:
            raise ValueError("元数据缺少原始文件信息")

        original_file = self.meta_data['original_file']
        required_fields = ['name', 'size', 'hash']
        for field in required_fields:
            if field not in original_file:
                raise ValueError(f"元数据原始文件信息缺少字段: {field}")

        # 检查块信息列表
        if 'chunks' not in self.meta_data:
            raise ValueError("元数据缺少块信息列表")

        chunks = self.meta_data['chunks']
        if not isinstance(chunks, list) or len(chunks) == 0:
            raise ValueError("元数据块信息列表无效")

        # 检查每个块的必需字段
        required_chunk_fields = ['index', 'file_name', 'size', 'hash']
        for i, chunk in enumerate(chunks):
            for field in required_chunk_fields:
                if field not in chunk:
                    raise ValueError(f"第 {i+1} 个块缺少字段: {field}")

    def _verify_chunks(self, chunks_dir: str = None) -> Dict[str, Any]:
        """
        验证所有块的完整性

        检查内容：
        1. 所有块文件是否存在
        2. 每个块的大小是否匹配
        3. 每个块的哈希值是否匹配

        Args:
            chunks_dir: 块文件所在目录，默认为元数据文件所在目录

        Returns:
            包含验证结果的字典

        Raises:
            ValueError: 如果验证失败
        """
        self._report_status("verify_start", {
            "total_chunks": self.total_chunks
        })

        # 确定块文件所在目录
        if chunks_dir is None:
            # 如果没有指定，使用第一个块的目录
            if self.chunk_info_list and 'file_path' in self.chunk_info_list[0]:
                chunks_dir = os.path.dirname(self.chunk_info_list[0]['file_path'])
            else:
                # 如果元数据中没有路径，使用当前目录
                chunks_dir = '.'

        # 验证结果
        verification_results = {
            "total": self.total_chunks,
            "passed": 0,
            "failed": 0,
            "failed_chunks": []
        }

        # 逐个验证块
        for chunk_info in self.chunk_info_list:
            chunk_index = chunk_info['index']
            expected_size = chunk_info['size']
            expected_hash = chunk_info['hash']

            # 构建块文件路径
            # 优先使用元数据中存储的绝对路径
            if 'file_path' in chunk_info and os.path.exists(chunk_info['file_path']):
                chunk_file_path = chunk_info['file_path']
            else:
                # 如果路径不存在，尝试在指定目录中查找
                chunk_file_path = os.path.join(chunks_dir, chunk_info['file_name'])

            # 检查文件是否存在
            if not os.path.exists(chunk_file_path):
                error_msg = f"块文件不存在: {chunk_file_path}"
                verification_results['failed'] += 1
                verification_results['failed_chunks'].append({
                    "index": chunk_index,
                    "error": error_msg
                })
                continue

            # 检查文件大小
            actual_size = os.path.getsize(chunk_file_path)
            if actual_size != expected_size:
                error_msg = (
                    f"块大小不匹配: 期望 {expected_size} 字节, "
                    f"实际 {actual_size} 字节"
                )
                verification_results['failed'] += 1
                verification_results['failed_chunks'].append({
                    "index": chunk_index,
                    "error": error_msg
                })
                continue

            # 计算并验证哈希值
            hash_algorithm = self.meta_data.get('split_parameters', {}).get('hash_algorithm', 'md5')
            actual_hash = self._calculate_hash(chunk_file_path, hash_algorithm)

            if actual_hash != expected_hash:
                error_msg = (
                    f"块哈希值不匹配\n"
                    f"  期望: {expected_hash}\n"
                    f"  实际: {actual_hash}"
                )
                verification_results['failed'] += 1
                verification_results['failed_chunks'].append({
                    "index": chunk_index,
                    "error": error_msg
                })
                continue

            # 验证通过
            verification_results['passed'] += 1

        self._report_status("verify_complete", verification_results)

        # 检查是否有失败的验证
        if verification_results['failed'] > 0:
            failed_list = "\n".join([
                f"  - 块 {f['index']}: {f['error']}"
                for f in verification_results['failed_chunks']
            ])
            raise ValueError(
                f"块验证失败，共 {verification_results['failed']} 个块验证不通过:\n"
                f"{failed_list}"
            )

        return verification_results

    def _load_resume_state(self, output_file_path: str) -> Optional[Dict[str, Any]]:
        """
        加载断点续传状态

        Args:
            output_file_path: 输出文件路径

        Returns:
            断点状态字典，如果不存在则返回 None
        """
        if not self.resume_enabled:
            return None

        # 生成断点状态文件路径
        self.resume_file_path = Config.generate_resume_file_path(output_file_path)

        # 检查状态文件是否存在
        if not os.path.exists(self.resume_file_path):
            return None

        # 读取状态文件
        try:
            with open(self.resume_file_path, 'r', encoding='utf-8') as f:
                resume_state = json.load(f)

            # 验证状态文件是否有效
            # 检查元数据中的哈希值是否匹配
            original_hash = self.meta_data.get('original_file', {}).get('hash', '')
            if resume_state.get('original_file_hash') != original_hash:
                # 状态文件对应的是不同的文件，忽略
                return None

            self._report_status("resume_detected", resume_state)

            return resume_state

        except (json.JSONDecodeError, KeyError):
            # 状态文件损坏，忽略
            return None

    def _save_resume_state(self, output_file_path: str, resume_state: Dict[str, Any]):
        """
        保存断点续传状态

        Args:
            output_file_path: 输出文件路径
            resume_state: 状态字典
        """
        if not self.resume_enabled:
            return

        if self.resume_file_path is None:
            self.resume_file_path = Config.generate_resume_file_path(output_file_path)

        # 添加时间戳
        resume_state['last_updated'] = datetime.now().isoformat()

        # 写入状态文件
        with open(self.resume_file_path, 'w', encoding='utf-8') as f:
            json.dump(resume_state, f, ensure_ascii=False, indent=2)

    def _delete_resume_state(self):
        """
        删除断点续传状态文件
        """
        if self.resume_file_path and os.path.exists(self.resume_file_path):
            try:
                os.remove(self.resume_file_path)
            except OSError:
                pass  # 忽略删除错误

    def merge(
        self,
        meta_file_path: str,
        output_file_path: str = None,
        chunks_dir: str = None
    ) -> Dict[str, Any]:
        """
        合并文件

        主要步骤：
        1. 加载元数据文件
        2. 检查断点续传状态
        3. 验证所有块的完整性（可选）
        4. 按顺序合并所有块
        5. 验证输出文件的完整性（可选）
        6. 清理断点状态文件

        Args:
            meta_file_path: 元数据文件路径
            output_file_path: 输出文件路径，默认为元数据中记录的原始文件名
            chunks_dir: 块文件所在目录，默认为元数据文件所在目录

        Returns:
            包含合并结果信息的字典

        Raises:
            FileNotFoundError: 如果元数据文件或块文件不存在
            ValueError: 如果验证失败
            IOError: 如果文件操作失败
        """
        # 记录开始时间
        start_time = datetime.now()

        # 加载元数据文件
        self.load_meta_file(meta_file_path)

        # 确定输出文件路径
        if output_file_path is None:
            # 使用元数据中记录的原始文件名
            original_file_name = self.meta_data['original_file']['name']
            # 使用元数据文件所在目录
            meta_dir = os.path.dirname(meta_file_path) or '.'
            output_file_path = os.path.join(meta_dir, original_file_name)

        # 确保输出目录存在
        output_dir = os.path.dirname(output_file_path) or '.'
        os.makedirs(output_dir, exist_ok=True)

        # 报告开始状态
        self._report_status("start", {
            "meta_file_path": meta_file_path,
            "output_file_path": output_file_path,
            "total_chunks": self.total_chunks,
            "total_bytes": self.total_bytes
        })

        # 加载断点续传状态
        resume_state = self._load_resume_state(output_file_path)

        # 确定从哪个块开始
        start_chunk_index = 0
        if resume_state:
            # 从中断处继续
            start_chunk_index = resume_state.get('last_completed_chunk', 0)
            self.processed_chunks = start_chunk_index
            self.processed_bytes = resume_state.get('processed_bytes', 0)

            # 验证输出文件的当前大小
            if os.path.exists(output_file_path):
                current_size = os.path.getsize(output_file_path)
                if current_size != self.processed_bytes:
                    # 输出文件不匹配，重新开始
                    start_chunk_index = 0
                    self.processed_chunks = 0
                    self.processed_bytes = 0
                    resume_state = None

        # 验证块完整性（如果启用）
        if self.verify_chunks:
            self._verify_chunks(chunks_dir)

        # 确定块文件所在目录
        if chunks_dir is None:
            chunks_dir = os.path.dirname(meta_file_path) or '.'

        # 准备合并
        self.processed_bytes = 0 if start_chunk_index == 0 else self.processed_bytes
        self.processed_chunks = start_chunk_index

        # 确定文件打开模式
        # 如果是从头开始，使用写入模式；如果是断点续传，使用追加模式
        file_mode = 'wb' if start_chunk_index == 0 else 'ab'

        try:
            # 以二进制模式打开输出文件
            with open(output_file_path, file_mode) as output_file:
                # 循环合并每个块（从 start_chunk_index 开始）
                for i in range(start_chunk_index, self.total_chunks):
                    chunk_info = self.chunk_info_list[i]
                    chunk_index = chunk_info['index']

                    # 报告块开始状态
                    self._report_status("chunk_start", {
                        "chunk_index": chunk_index,
                        "total_chunks": self.total_chunks,
                        "chunk_info": chunk_info
                    })

                    # 构建块文件路径
                    if 'file_path' in chunk_info and os.path.exists(chunk_info['file_path']):
                        chunk_file_path = chunk_info['file_path']
                    else:
                        chunk_file_path = os.path.join(chunks_dir, chunk_info['file_name'])

                    # 读取并写入块文件
                    chunk_size = chunk_info['size']
                    bytes_read = 0

                    # 以二进制只读模式打开块文件
                    with open(chunk_file_path, 'rb') as chunk_file:
                        while bytes_read < chunk_size:
                            # 计算要读取的字节数
                            bytes_to_read = min(
                                Config.READ_BUFFER_SIZE,
                                chunk_size - bytes_read
                            )

                            # 读取数据
                            data = chunk_file.read(bytes_to_read)

                            if not data:
                                break

                            # 写入输出文件
                            output_file.write(data)

                            # 更新计数器
                            bytes_read += len(data)
                            self.processed_bytes += len(data)

                            # 报告进度
                            self._report_progress()

                    # 更新已处理块数
                    self.processed_chunks += 1

                    # 保存断点状态
                    if self.resume_enabled:
                        resume_state = {
                            "original_file_hash": self.meta_data['original_file']['hash'],
                            "last_completed_chunk": self.processed_chunks,
                            "processed_bytes": self.processed_bytes,
                            "total_chunks": self.total_chunks,
                            "start_time": start_time.isoformat()
                        }
                        self._save_resume_state(output_file_path, resume_state)

                    # 报告块完成状态
                    self._report_status("chunk_complete", {
                        "chunk_index": chunk_index,
                        "processed_chunks": self.processed_chunks,
                        "processed_bytes": self.processed_bytes
                    })

            # 验证输出文件完整性（如果启用）
            if self.verify_output:
                self._report_status("output_verify_start", {
                    "output_file_path": output_file_path
                })

                # 计算输出文件的哈希值
                hash_algorithm = self.meta_data.get('split_parameters', {}).get('hash_algorithm', 'md5')
                expected_hash = self.meta_data['original_file']['hash']
                actual_hash = self._calculate_hash(output_file_path, hash_algorithm)

                # 验证哈希值
                if actual_hash != expected_hash:
                    raise ValueError(
                        f"输出文件验证失败！\n"
                        f"  期望哈希值: {expected_hash}\n"
                        f"  实际哈希值: {actual_hash}"
                    )

                self._report_status("output_verify_complete", {
                    "hash_match": True,
                    "expected_hash": expected_hash,
                    "actual_hash": actual_hash
                })

            # 合并完成，删除断点状态文件
            self._delete_resume_state()

            # 计算总耗时
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()

            # 准备结果信息
            result = {
                "success": True,
                "operation": "merge",
                "meta_file_path": os.path.abspath(meta_file_path),
                "output_file_path": os.path.abspath(output_file_path),
                "original_file_name": self.meta_data['original_file']['name'],
                "original_file_size": self.meta_data['original_file']['size'],
                "original_file_hash": self.meta_data['original_file']['hash'],
                "total_chunks": self.total_chunks,
                "total_bytes": self.total_bytes,
                "processed_chunks": self.processed_chunks,
                "processed_bytes": self.processed_bytes,
                "resume_used": resume_state is not None and start_chunk_index > 0,
                "start_chunk_index": start_chunk_index,
                "hash_algorithm": hash_algorithm,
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

    def get_statistics(self) -> Dict[str, Any]:
        """
        获取合并操作的统计信息

        Returns:
            包含统计信息的字典
        """
        return {
            "total_bytes": self.total_bytes,
            "processed_bytes": self.processed_bytes,
            "total_chunks": self.total_chunks,
            "processed_chunks": self.processed_chunks,
            "verify_chunks": self.verify_chunks,
            "verify_output": self.verify_output,
            "resume_enabled": self.resume_enabled
        }


# ==================== 便捷函数 ====================

def merge_file(
    meta_file_path: str,
    output_file_path: str = None,
    chunks_dir: str = None,
    verify_chunks: bool = True,
    verify_output: bool = True,
    resume_enabled: bool = True,
    progress_callback: Callable = None,
    status_callback: Callable = None
) -> Dict[str, Any]:
    """
    便捷函数：合并文件

    这是 FileMerger 类的简化接口，适合大多数场景使用。

    Args:
        meta_file_path: 元数据文件路径
        output_file_path: 输出文件路径，默认为元数据中记录的原始文件名
        chunks_dir: 块文件所在目录
        verify_chunks: 是否验证块完整性
        verify_output: 是否验证输出文件完整性
        resume_enabled: 是否启用断点续传
        progress_callback: 进度回调函数
        status_callback: 状态回调函数

    Returns:
        合并结果字典

    Example:
        >>> result = merge_file(
        ...     meta_file_path="large_file.iso.splitinfo",
        ...     verify_chunks=True,
        ...     verify_output=True
        ... )
        >>> print(f"合并完成，输出文件: {result['output_file_path']}")
    """
    # 创建合并器实例
    merger = FileMerger(
        verify_chunks=verify_chunks,
        verify_output=verify_output
    )

    # 设置断点续传
    merger.set_resume_enabled(resume_enabled)

    # 设置回调函数
    if progress_callback:
        merger.set_progress_callback(progress_callback)
    if status_callback:
        merger.set_status_callback(status_callback)

    # 执行合并
    return merger.merge(
        meta_file_path=meta_file_path,
        output_file_path=output_file_path,
        chunks_dir=chunks_dir
    )
