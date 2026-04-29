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
import sys
import json
import hashlib
from typing import Dict, List, Optional, Callable, Any, Tuple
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

    # ==================== 权限检查辅助方法 ====================

    def _check_directory_write_permission(self, directory: str) -> Tuple[bool, str]:
        """
        检查目录是否有写入权限

        Args:
            directory: 目录路径

        Returns:
            (是否有权限, 错误信息或空字符串)
        """
        # 检查目录是否存在
        if not os.path.exists(directory):
            # 目录不存在，尝试创建一个测试文件
            try:
                # 尝试创建临时文件来测试权限
                test_file = os.path.join(directory, ".write_test_" + str(os.getpid()))
                with open(test_file, 'w') as f:
                    f.write("test")
                os.remove(test_file)
                return True, ""
            except OSError as e:
                return False, self._format_permission_error(directory, e)

        # 目录存在，检查是否有写入权限
        try:
            # 尝试创建临时文件
            test_file = os.path.join(directory, ".write_test_" + str(os.getpid()))
            with open(test_file, 'w') as f:
                f.write("test")
            os.remove(test_file)
            return True, ""
        except PermissionError:
            return False, self._format_permission_error(
                directory,
                PermissionError(f"没有写入权限: {directory}")
            )
        except OSError as e:
            return False, self._format_permission_error(directory, e)

    def _check_file_write_permission(self, file_path: str, for_append: bool = False) -> Tuple[bool, str]:
        """
        检查文件是否可以写入

        Args:
            file_path: 文件路径
            for_append: 是否为追加模式（True 表示追加，False 表示覆盖或新建）

        Returns:
            (是否有权限, 错误信息或空字符串)
        """
        directory = os.path.dirname(file_path) or '.'

        # 首先检查目录权限
        dir_ok, dir_error = self._check_directory_write_permission(directory)
        if not dir_ok:
            return False, dir_error

        # 如果文件已存在，检查是否可以写入
        if os.path.exists(file_path):
            try:
                # 检查文件是否可写
                if not os.access(file_path, os.W_OK):
                    return False, (
                        f"文件无法写入: {file_path}\n"
                        f"  - 原因: 文件没有写入权限\n"
                        f"  - 建议: 检查文件权限，或使用管理员权限运行"
                    )

                # 检查文件是否被其他程序占用（Windows特有问题）
                try:
                    # 尝试以读写模式打开文件
                    with open(file_path, 'r+b') as f:
                        pass
                except PermissionError:
                    return False, (
                        f"文件被占用: {file_path}\n"
                        f"  - 原因: 文件可能被其他程序打开\n"
                        f"  - 建议: 关闭占用该文件的程序后重试"
                    )
                except OSError as e:
                    return False, (
                        f"无法访问文件: {file_path}\n"
                        f"  - 错误: {str(e)}\n"
                        f"  - 建议: 检查文件状态后重试"
                    )

            except OSError as e:
                return False, self._format_file_error(file_path, e)

        # 对于不存在的文件，需要检查目录的创建权限
        # （已经通过 _check_directory_write_permission 检查了）

        return True, ""

    def _format_permission_error(self, path: str, exception: OSError) -> str:
        """
        格式化权限错误信息，提供明确的诊断和建议

        Args:
            path: 路径（目录或文件）
            exception: 原始异常

        Returns:
            格式化的错误信息字符串
        """
        error_msg = []
        error_msg.append(f"权限错误: {path}")
        error_msg.append(f"  - 系统错误: {str(exception)}")

        # 根据错误类型提供具体建议
        if isinstance(exception, PermissionError):
            error_msg.append("")
            error_msg.append("可能的原因:")
            error_msg.append("  1. 当前用户没有该目录的写入权限")
            error_msg.append("  2. 目录被设置为只读")
            error_msg.append("  3. 防病毒软件阻止了写入操作")
            error_msg.append("")
            error_msg.append("建议解决方案:")

            if sys.platform == 'win32':
                error_msg.append("  Windows:")
                error_msg.append("    - 以管理员身份运行程序")
                error_msg.append("    - 右键点击目录 -> 属性 -> 安全 -> 编辑权限")
                error_msg.append("    - 尝试选择其他输出目录（如桌面或文档）")
            else:
                error_msg.append("  Linux/macOS:")
                error_msg.append("    - 使用 sudo 运行程序")
                error_msg.append("    - 执行: chmod 755 <目录路径>")
                error_msg.append("    - 执行: chown <用户名>:<用户组> <目录路径>")

        elif isinstance(exception, FileNotFoundError):
            error_msg.append("")
            error_msg.append("可能的原因:")
            error_msg.append("  1. 目录路径不存在")
            error_msg.append("  2. 路径中包含不存在的父目录")
            error_msg.append("")
            error_msg.append("建议解决方案:")
            error_msg.append("  - 检查路径拼写是否正确")
            error_msg.append("  - 手动创建目录后重试")
            error_msg.append("  - 选择其他已存在的目录")

        else:
            error_msg.append("")
            error_msg.append("建议解决方案:")
            error_msg.append("  - 尝试选择其他输出目录")
            error_msg.append("  - 检查磁盘空间是否充足")
            error_msg.append("  - 检查目录是否被其他程序锁定")

        return "\n".join(error_msg)

    def _format_file_error(self, file_path: str, exception: OSError) -> str:
        """
        格式化文件相关的错误信息

        Args:
            file_path: 文件路径
            exception: 原始异常

        Returns:
            格式化的错误信息字符串
        """
        error_msg = []
        error_msg.append(f"文件访问错误: {file_path}")
        error_msg.append(f"  - 系统错误: {str(exception)}")

        if isinstance(exception, PermissionError):
            error_msg.append("")
            error_msg.append("可能的原因:")
            error_msg.append("  1. 文件被设置为只读")
            error_msg.append("  2. 文件被其他程序打开（如浏览器、压缩软件等）")
            error_msg.append("  3. 当前用户没有修改权限")
            error_msg.append("")
            error_msg.append("建议解决方案:")
            error_msg.append("  - 关闭所有可能占用该文件的程序")
            error_msg.append("  - 检查文件属性，取消只读属性")
            error_msg.append("  - 以管理员身份运行程序")
            error_msg.append("  - 如果是断点续传，可以删除 .resume 文件后从头开始")

        elif isinstance(exception, FileNotFoundError):
            error_msg.append("")
            error_msg.append("可能的原因:")
            error_msg.append("  1. 文件路径拼写错误")
            error_msg.append("  2. 文件已被删除或移动")
            error_msg.append("  3. 断点续传状态文件指向不存在的文件")
            error_msg.append("")
            error_msg.append("建议解决方案:")
            error_msg.append("  - 检查文件路径是否正确")
            error_msg.append("  - 如果是断点续传，可以删除 .resume 文件后从头开始")

        return "\n".join(error_msg)

    def _check_disk_space(self, directory: str, required_space: int) -> Tuple[bool, str]:
        """
        检查磁盘空间是否充足

        Args:
            directory: 目录路径（用于确定哪个磁盘）
            required_space: 需要的空间（字节）

        Returns:
            (空间是否充足, 错误信息或空字符串)
        """
        try:
            # 获取磁盘使用情况
            if sys.platform == 'win32':
                # Windows 使用 ctypes 或 shutil
                import shutil
                total, used, free = shutil.disk_usage(directory)
            else:
                # Linux/macOS 使用 os.statvfs
                statvfs = os.statvfs(directory)
                free = statvfs.f_frsize * statvfs.f_bavail

            # 检查可用空间
            if free < required_space:
                free_pretty = Config.get_chunk_size_pretty(free)
                required_pretty = Config.get_chunk_size_pretty(required_space)
                additional_needed = required_space - free
                additional_pretty = Config.get_chunk_size_pretty(additional_needed)

                error_msg = (
                    f"磁盘空间不足\n"
                    f"  - 目录: {directory}\n"
                    f"  - 可用空间: {free_pretty}\n"
                    f"  - 需要空间: {required_pretty}\n"
                    f"  - 缺少空间: {additional_pretty}\n"
                    f"\n"
                    f"建议解决方案:\n"
                    f"  - 清理磁盘空间\n"
                    f"  - 选择其他磁盘分区\n"
                    f"  - 使用外接存储设备"
                )
                return False, error_msg

            return True, ""

        except Exception as e:
            # 无法获取磁盘空间时，不阻止操作（只是警告）
            # 返回 True 让程序继续，但可能在实际写入时失败
            return True, ""

    # ==================== 公共方法 ====================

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
        加载断点续传状态（增强安全版本）

        验证逻辑：
        1. 优先使用哈希值匹配（最可靠）
        2. 如果哈希值不可用，使用备用验证（文件名、大小、块数）
        3. 只有明确匹配时才返回状态，否则返回 None（安全起见）

        Args:
            output_file_path: 输出文件路径

        Returns:
            断点状态字典，如果不存在或验证失败则返回 None
        """
        if not self.resume_enabled:
            return None

        # 生成断点状态文件路径（安全版本）
        try:
            self.resume_file_path = Config.generate_resume_file_path(output_file_path)
        except Exception:
            # 如果生成路径出错，禁用断点续传
            self.resume_file_path = None
            return None

        # 检查状态文件是否存在
        if not self.resume_file_path or not os.path.exists(self.resume_file_path):
            return None

        # 读取状态文件
        try:
            with open(self.resume_file_path, 'r', encoding='utf-8') as f:
                resume_state = json.load(f)

            # 验证状态文件格式
            if not isinstance(resume_state, dict):
                return None

            # ========== 验证阶段 1：哈希值验证（最可靠） ==========
            # 从元数据获取原始文件哈希
            original_file_info = self.meta_data.get('original_file', {})
            meta_hash = original_file_info.get('hash', '').strip()

            # 从状态文件获取哈希
            resume_hash = resume_state.get('original_file_hash', '').strip()

            # 情况 A：双方都有有效哈希值
            if meta_hash and resume_hash:
                # 严格比较（不区分大小写）
                if meta_hash.lower() == resume_hash.lower():
                    # 哈希匹配，可以安全使用断点续传
                    self._report_status("resume_detected", resume_state)
                    return resume_state
                else:
                    # 哈希不匹配，状态文件属于不同的文件
                    # 安全起见，忽略此状态文件
                    return None

            # ========== 验证阶段 2：备用验证（哈希不可用时） ==========
            # 情况 B：至少一方没有哈希值，使用备用验证

            # 获取其他关键信息进行验证
            validation_passed = False
            validation_details = {}

            # 验证 2.1：原始文件名
            meta_filename = original_file_info.get('name', '').strip()
            resume_filename = resume_state.get('original_file_name', '').strip()

            # 从状态文件中也可能以其他键存储文件名
            if not resume_filename:
                # 尝试从参数中获取（旧版本格式）
                resume_filename = resume_state.get('parameters', {}).get('original_file_name', '').strip()

            if meta_filename and resume_filename:
                if meta_filename == resume_filename:
                    validation_details['filename_match'] = True
                else:
                    # 文件名不匹配，很可能是不同文件
                    validation_details['filename_match'] = False
                    validation_details['reason'] = f"文件名不匹配: 期望 '{meta_filename}', 实际 '{resume_filename}'"
                    return None
            elif meta_filename or resume_filename:
                # 只有一方有文件名，无法确定匹配
                validation_details['filename_unknown'] = True

            # 验证 2.2：总块数
            meta_total_chunks = self.meta_data.get('split_parameters', {}).get('total_chunks', 0)
            resume_total_chunks = resume_state.get('total_chunks', 0)

            if meta_total_chunks > 0 and resume_total_chunks > 0:
                if meta_total_chunks == resume_total_chunks:
                    validation_details['chunk_count_match'] = True
                else:
                    validation_details['chunk_count_match'] = False
                    validation_details['reason'] = f"块数不匹配: 期望 {meta_total_chunks}, 实际 {resume_total_chunks}"
                    return None

            # 验证 2.3：原始文件大小
            meta_file_size = original_file_info.get('size', 0)

            # 从状态文件尝试获取大小信息
            resume_file_size = resume_state.get('original_file_size', 0)
            if resume_file_size == 0:
                # 尝试从其他字段获取
                resume_file_size = resume_state.get('total_bytes', 0)

            if meta_file_size > 0 and resume_file_size > 0:
                if meta_file_size == resume_file_size:
                    validation_details['file_size_match'] = True
                else:
                    validation_details['file_size_match'] = False
                    validation_details['reason'] = f"文件大小不匹配: 期望 {meta_file_size}, 实际 {resume_file_size}"
                    return None

            # ========== 验证决策 ==========
            # 检查是否通过了足够的验证

            # 收集通过的验证项
            passed_validations = []
            if validation_details.get('filename_match'):
                passed_validations.append('filename')
            if validation_details.get('chunk_count_match'):
                passed_validations.append('chunk_count')
            if validation_details.get('file_size_match'):
                passed_validations.append('file_size')

            # 决策逻辑：
            # - 如果有 2 项或更多匹配，可以比较确定是同一个文件
            # - 如果只有 1 项匹配，需要更谨慎
            # - 如果没有任何匹配项，拒绝使用断点续传（安全起见）

            if len(passed_validations) >= 2:
                # 多项匹配，可以安全使用断点续传
                # 但建议记录警告，因为没有哈希验证
                self._report_status("resume_detected", {
                    **resume_state,
                    "_validation_warning": "使用备用验证（无哈希）",
                    "_validations_passed": passed_validations
                })
                return resume_state

            elif len(passed_validations) == 1:
                # 只有一项匹配，存在风险
                # 检查是否有其他安全因素

                # 额外检查：已处理的块数是否合理
                last_completed = resume_state.get('last_completed_chunk', 0)
                if meta_total_chunks > 0:
                    if 0 <= last_completed <= meta_total_chunks:
                        # 块数在合理范围内
                        # 这种情况下仍然有风险，但可以谨慎使用
                        # 实际上，为了安全性，我们应该拒绝这种模糊情况
                        # 因为只有一项匹配可能只是巧合
                        pass

                # 安全起见，只有一项匹配时拒绝断点续传
                # 避免把 A 文件的断点错误地用于 B 文件
                return None

            else:
                # 没有任何匹配项，拒绝使用断点续传
                return None

        except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
            # 状态文件损坏或格式错误，忽略
            # 记录错误但不抛出异常
            try:
                import logging
                logging.warning(f"断点状态文件解析失败: {str(e)}")
            except Exception:
                pass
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
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as e:
            # 目录创建失败，抛出明确的错误信息
            raise ValueError(
                f"无法创建输出目录: {output_dir}\n"
                f"  - 错误: {str(e)}\n"
                f"  - 建议: 检查路径是否正确，或选择其他输出目录"
            )

        # ========== 预检查阶段：权限和磁盘空间 ==========
        # 这些检查在实际操作前执行，提供明确的错误提示

        # 检查 1：输出目录写入权限
        dir_ok, dir_error = self._check_directory_write_permission(output_dir)
        if not dir_ok:
            raise PermissionError(dir_error)

        # 检查 2：磁盘空间是否充足
        # 计算需要的空间（如果是断点续传，只需要剩余部分的空间）
        # 获取需要的总空间
        required_space = self.total_bytes

        # 检查磁盘空间
        space_ok, space_error = self._check_disk_space(output_dir, required_space)
        if not space_ok:
            raise OSError(space_error)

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
                try:
                    current_size = os.path.getsize(output_file_path)
                    if current_size != self.processed_bytes:
                        # 输出文件不匹配，重新开始
                        start_chunk_index = 0
                        self.processed_chunks = 0
                        self.processed_bytes = 0
                        resume_state = None
                except OSError as e:
                    # 无法获取文件大小，可能是权限问题
                    raise ValueError(
                        f"无法访问输出文件: {output_file_path}\n"
                        f"  - 错误: {str(e)}\n"
                        f"  - 建议: 检查文件是否被其他程序占用，或删除后重新开始"
                    )

        # 检查 3：在实际打开文件前，检查文件写入权限
        # 这比在 open 时才发现问题更好，可以提供明确的错误提示
        is_append_mode = start_chunk_index > 0
        file_ok, file_error = self._check_file_write_permission(
            output_file_path,
            for_append=is_append_mode
        )
        if not file_ok:
            raise PermissionError(file_error)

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

        # ========== 最终的安全检查 ==========
        # 在实际打开文件前的最后一刻，再次检查权限
        # 这是为了防止检查后、打开前的竞态条件（虽然可能性很低）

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
