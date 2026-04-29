#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大文件分割合并校验工具 - 主程序入口
========================================
功能：
    - 命令行参数解析
    - 子命令调度（split, merge, verify, queue, history）
    - 整合所有模块功能
    - 友好的用户界面
    - 错误处理和帮助信息

使用方法：
    python main.py --help
    python main.py split --help
    python main.py merge --help
    python main.py verify --help

作者：FileTools Team
版本：1.0.0
日期：2024
"""

import os
import sys
import argparse
import json
from typing import Optional, Callable
from datetime import datetime

# 导入所有模块
from config import Config
from file_splitter import FileSplitter, split_file
from file_merger import FileMerger, merge_file
from file_verifier import FileVerifier, calculate_file_hash, verify_file_integrity
from task_queue import (
    TaskQueueManager, Task, TaskType, TaskStatus, TaskPriority,
    get_default_manager as get_queue_manager
)
from logger import LoggerManager, get_logger, info, error, warning
from history_manager import HistoryManager, HistoryTask, get_default_manager as get_history_manager


# ==================== 全局变量 ====================

# 日志管理器
_logger: Optional[LoggerManager] = None

# 任务队列管理器
_queue_manager: Optional[TaskQueueManager] = None

# 历史管理器
_history_manager: Optional[HistoryManager] = None


# ==================== 初始化函数 ====================

def initialize():
    """
    初始化所有管理器
    """
    global _logger, _queue_manager, _history_manager

    # 初始化日志管理器
    _logger = get_logger()

    # 初始化任务队列管理器
    _queue_manager = get_queue_manager()

    # 初始化历史管理器
    _history_manager = get_history_manager()

    info("大文件分割合并校验工具已初始化")


def shutdown():
    """
    关闭所有管理器
    """
    global _logger, _queue_manager, _history_manager

    if _queue_manager and _queue_manager.is_running():
        _queue_manager.stop()
        info("任务队列已停止")

    if _logger:
        info("工具已关闭")
        _logger.shutdown()


# ==================== 进度显示函数 ====================

def create_progress_callback(desc: str = "处理中") -> Callable:
    """
    创建进度回调函数

    Args:
        desc: 描述文字

    Returns:
        回调函数
    """
    last_progress = -1

    def callback(progress: float, processed: int, total: int):
        nonlocal last_progress

        # 只在进度变化超过1%时显示
        current_progress = int(progress)
        if current_progress != last_progress:
            last_progress = current_progress

            # 格式化显示
            processed_pretty = Config.get_chunk_size_pretty(processed)
            total_pretty = Config.get_chunk_size_pretty(total)

            # 使用回车符回到行首，实现进度条效果
            bar_length = 30
            filled = int(bar_length * progress / 100)
            bar = '█' * filled + '░' * (bar_length - filled)

            sys.stdout.write(
                f"\r{desc}: [{bar}] {progress:.1f}% "
                f"({processed_pretty} / {total_pretty})"
            )
            sys.stdout.flush()

            # 如果完成，换行
            if progress >= 100:
                print()

    return callback


# ==================== 分割命令处理 ====================

def handle_split(args: argparse.Namespace) -> int:
    """
    处理分割命令

    Args:
        args: 命令行参数

    Returns:
        退出码（0表示成功）
    """
    info(f"开始执行分割命令: {args.file}")

    # 验证文件是否存在
    if not os.path.exists(args.file):
        error(f"文件不存在: {args.file}")
        return 1

    if not os.path.isfile(args.file):
        error(f"路径不是文件: {args.file}")
        return 1

    # 解析块大小
    try:
        if args.chunk_size:
            chunk_size = Config.parse_size_string(args.chunk_size)
        else:
            chunk_size = Config.DEFAULT_CHUNK_SIZE
    except ValueError as e:
        error(f"无效的块大小: {e}")
        return 1

    # 验证块大小范围
    if not Config.validate_chunk_size(chunk_size):
        error(
            f"块大小超出有效范围\n"
            f"有效范围: {Config.get_chunk_size_pretty(Config.MIN_CHUNK_SIZE)} - "
            f"{Config.get_chunk_size_pretty(Config.MAX_CHUNK_SIZE)}"
        )
        return 1

    # 验证哈希算法
    if args.hash and not Config.validate_hash_algorithm(args.hash):
        error(
            f"不支持的哈希算法: {args.hash}\n"
            f"支持的算法: {Config.get_supported_algorithms_list()}"
        )
        return 1

    # 显示分割参数
    file_size = os.path.getsize(args.file)
    total_chunks = (file_size + chunk_size - 1) // chunk_size

    print("\n" + "=" * 60)
    print("文件分割参数")
    print("=" * 60)
    print(f"源文件: {args.file}")
    print(f"文件大小: {Config.get_chunk_size_pretty(file_size)}")
    print(f"块大小: {Config.get_chunk_size_pretty(chunk_size)}")
    print(f"预计块数: {total_chunks}")
    print(f"哈希算法: {args.hash or Config.DEFAULT_HASH_ALGORITHM}")
    print(f"输出目录: {args.output or '源文件所在目录'}")
    print("=" * 60 + "\n")

    # 询问确认（除非使用 --yes 参数）
    if not args.yes:
        try:
            response = input("确认开始分割? (y/n): ").strip().lower()
            if response not in ['y', 'yes']:
                print("操作已取消")
                return 0
        except KeyboardInterrupt:
            print("\n操作已取消")
            return 0

    # 执行分割
    try:
        start_time = datetime.now()

        # 创建分割器
        splitter = FileSplitter(
            chunk_size=chunk_size,
            hash_algorithm=args.hash
        )

        # 设置进度回调
        if not args.quiet:
            progress_cb = create_progress_callback("分割进度")
            splitter.set_progress_callback(progress_cb)

        # 执行分割
        result = splitter.split(
            file_path=args.file,
            output_dir=args.output
        )

        # 计算耗时
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # 显示结果
        print("\n" + "=" * 60)
        print("分割完成")
        print("=" * 60)
        print(f"源文件: {result['source_file']}")
        print(f"源文件哈希: {result['source_file_hash']}")
        print(f"分割块数: {result['total_chunks']}")
        print(f"输出目录: {result['output_dir']}")
        print(f"元数据文件: {result['meta_file_path']}")
        print(f"耗时: {duration:.2f} 秒")
        print("=" * 60 + "\n")

        # 记录日志
        _logger.log_split_complete(
            file_path=args.file,
            total_chunks=result['total_chunks'],
            total_size=result['source_file_size'],
            duration=duration,
            meta_file=result['meta_file_path']
        )

        # 保存到历史记录
        if _history_manager:
            # 创建临时任务对象用于保存历史
            from task_queue import Task, TaskType, TaskStatus, TaskResult
            temp_task = Task(
                task_type=TaskType.SPLIT,
                name=f"分割: {os.path.basename(args.file)}",
                status=TaskStatus.COMPLETED,
                parameters={
                    "file_path": args.file,
                    "chunk_size": chunk_size,
                    "output_dir": args.output,
                    "hash_algorithm": args.hash or Config.DEFAULT_HASH_ALGORITHM
                }
            )
            temp_task.result = TaskResult(
                success=True,
                output_path=result['output_dir'],
                hash_value=result['source_file_hash'],
                chunks_count=result['total_chunks'],
                meta_file_path=result['meta_file_path'],
                details=result
            )
            temp_task.started_at = start_time
            temp_task.completed_at = end_time

            _history_manager.add_task(temp_task)

        return 0

    except Exception as e:
        error(f"分割失败: {e}")
        _logger.log_error("split", str(e), args.file)
        return 1


# ==================== 合并命令处理 ====================

def handle_merge(args: argparse.Namespace) -> int:
    """
    处理合并命令

    Args:
        args: 命令行参数

    Returns:
        退出码（0表示成功）
    """
    info(f"开始执行合并命令: {args.meta_file}")

    # 验证元数据文件是否存在
    if not os.path.exists(args.meta_file):
        error(f"元数据文件不存在: {args.meta_file}")
        return 1

    if not os.path.isfile(args.meta_file):
        error(f"路径不是文件: {args.meta_file}")
        return 1

    # 显示合并参数
    print("\n" + "=" * 60)
    print("文件合并参数")
    print("=" * 60)
    print(f"元数据文件: {args.meta_file}")
    print(f"输出文件: {args.output or '按元数据自动确定'}")
    print(f"验证块完整性: {'是' if not args.no_verify_chunks else '否'}")
    print(f"验证输出文件: {'是' if not args.no_verify_output else '否'}")
    print(f"断点续传: {'是' if not args.no_resume else '否'}")
    print("=" * 60 + "\n")

    # 询问确认
    if not args.yes:
        try:
            response = input("确认开始合并? (y/n): ").strip().lower()
            if response not in ['y', 'yes']:
                print("操作已取消")
                return 0
        except KeyboardInterrupt:
            print("\n操作已取消")
            return 0

    # 执行合并
    try:
        start_time = datetime.now()

        # 创建合并器
        merger = FileMerger(
            verify_chunks=not args.no_verify_chunks,
            verify_output=not args.no_verify_output
        )

        # 设置断点续传
        merger.set_resume_enabled(not args.no_resume)

        # 设置进度回调
        if not args.quiet:
            progress_cb = create_progress_callback("合并进度")
            merger.set_progress_callback(progress_cb)

        # 执行合并
        result = merger.merge(
            meta_file_path=args.meta_file,
            output_file_path=args.output,
            chunks_dir=args.chunks_dir
        )

        # 计算耗时
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # 显示结果
        print("\n" + "=" * 60)
        print("合并完成")
        print("=" * 60)
        print(f"输出文件: {result['output_file_path']}")
        print(f"文件大小: {Config.get_chunk_size_pretty(result['original_file_size'])}")
        print(f"文件哈希: {result['original_file_hash']}")
        print(f"合并块数: {result['total_chunks']}")
        print(f"使用断点续传: {'是' if result['resume_used'] else '否'}")
        print(f"耗时: {duration:.2f} 秒")
        print("=" * 60 + "\n")

        # 记录日志
        _logger.log_merge_complete(
            output_file=result['output_file_path'],
            total_size=result['original_file_size'],
            duration=duration,
            hash_value=result['original_file_hash']
        )

        return 0

    except Exception as e:
        error(f"合并失败: {e}")
        _logger.log_error("merge", str(e), args.meta_file)
        return 1


# ==================== 校验命令处理 ====================

def handle_verify(args: argparse.Namespace) -> int:
    """
    处理校验命令

    Args:
        args: 命令行参数

    Returns:
        退出码（0表示成功）
    """
    # 根据校验类型分发
    if args.verify_type == 'file':
        return _handle_verify_file(args)
    elif args.verify_type == 'meta':
        return _handle_verify_meta(args)
    elif args.verify_type == 'compare':
        return _handle_verify_compare(args)
    else:
        error(f"未知的校验类型: {args.verify_type}")
        return 1


def _handle_verify_file(args: argparse.Namespace) -> int:
    """
    处理单个文件校验

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    info(f"开始执行文件校验: {args.file}")

    # 验证文件是否存在
    if not os.path.exists(args.file):
        error(f"文件不存在: {args.file}")
        return 1

    if not os.path.isfile(args.file):
        error(f"路径不是文件: {args.file}")
        return 1

    # 验证哈希算法
    if args.hash and not Config.validate_hash_algorithm(args.hash):
        error(
            f"不支持的哈希算法: {args.hash}\n"
            f"支持的算法: {Config.get_supported_algorithms_list()}"
        )
        return 1

    # 显示参数
    file_size = os.path.getsize(args.file)
    print("\n" + "=" * 60)
    print("文件校验参数")
    print("=" * 60)
    print(f"文件: {args.file}")
    print(f"文件大小: {Config.get_chunk_size_pretty(file_size)}")
    print(f"哈希算法: {args.hash or Config.DEFAULT_HASH_ALGORITHM}")
    if args.expected_hash:
        print(f"期望哈希: {args.expected_hash}")
    print("=" * 60 + "\n")

    # 执行校验
    try:
        start_time = datetime.now()

        # 创建校验器
        verifier = FileVerifier(args.hash)

        # 设置进度回调
        if not args.quiet:
            file_progress_cb = create_progress_callback("计算哈希")
            verifier.set_file_progress_callback(file_progress_cb)

        if args.expected_hash:
            # 验证模式
            result = verifier.verify_file(args.file, args.expected_hash, args.hash)

            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()

            # 显示结果
            print("\n" + "=" * 60)
            if result['match']:
                print("✓ 校验通过")
            else:
                print("✗ 校验失败")
            print("=" * 60)
            print(f"文件: {result['file_path']}")
            print(f"文件大小: {Config.get_chunk_size_pretty(result['file_size'])}")
            print(f"期望哈希: {result['expected_hash']}")
            print(f"实际哈希: {result['actual_hash']}")
            print(f"匹配: {'是' if result['match'] else '否'}")
            print(f"耗时: {duration:.2f} 秒")
            print("=" * 60 + "\n")

            # 记录日志
            _logger.log_verify_complete(
                verify_type="file",
                passed=result['match'],
                details={"file": os.path.basename(args.file)}
            )

            return 0 if result['match'] else 1

        else:
            # 计算模式
            result = verifier.calculate_hash(args.file, args.hash)

            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()

            # 显示结果
            print("\n" + "=" * 60)
            print("哈希计算完成")
            print("=" * 60)
            print(f"文件: {result['file_path']}")
            print(f"文件大小: {Config.get_chunk_size_pretty(result['file_size'])}")
            print(f"哈希算法: {result['hash_algorithm']}")
            print(f"哈希值: {result['hash_value']}")
            print(f"耗时: {duration:.2f} 秒")
            print("=" * 60 + "\n")

            return 0

    except Exception as e:
        error(f"校验失败: {e}")
        _logger.log_error("verify", str(e), args.file)
        return 1


def _handle_verify_meta(args: argparse.Namespace) -> int:
    """
    处理从元数据文件校验

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    info(f"开始执行元数据校验: {args.meta_file}")

    # 验证元数据文件是否存在
    if not os.path.exists(args.meta_file):
        error(f"元数据文件不存在: {args.meta_file}")
        return 1

    # 执行校验
    try:
        # 创建校验器
        verifier = FileVerifier()

        # 执行校验
        result = verifier.verify_from_meta_file(
            meta_file_path=args.meta_file,
            chunks_dir=args.chunks_dir,
            verify_output_file=args.verify_output,
            output_file_path=args.output
        )

        # 显示结果
        print("\n" + "=" * 60)
        if result['success']:
            print("✓ 所有校验通过")
        else:
            print("✗ 部分校验失败")
        print("=" * 60)

        # 显示块校验结果
        chunks_ver = result.get('chunks_verification', {})
        print(f"\n块文件校验:")
        print(f"  总数: {chunks_ver.get('total_files', 0)}")
        print(f"  通过: {chunks_ver.get('passed_count', 0)}")
        print(f"  失败: {chunks_ver.get('failed_count', 0)}")
        print(f"  错误: {chunks_ver.get('error_count', 0)}")

        # 显示输出文件校验结果
        if 'output_verification' in result:
            out_ver = result['output_verification']
            print(f"\n输出文件校验:")
            print(f"  文件: {out_ver.get('file_path', 'N/A')}")
            print(f"  匹配: {'是' if out_ver.get('match') else '否'}")

        print("\n" + "=" * 60 + "\n")

        return 0 if result['success'] else 1

    except Exception as e:
        error(f"校验失败: {e}")
        return 1


def _handle_verify_compare(args: argparse.Namespace) -> int:
    """
    处理比较两个文件

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    info(f"开始比较文件: {args.file1} vs {args.file2}")

    # 验证文件是否存在
    for filepath in [args.file1, args.file2]:
        if not os.path.exists(filepath):
            error(f"文件不存在: {filepath}")
            return 1
        if not os.path.isfile(filepath):
            error(f"路径不是文件: {filepath}")
            return 1

    # 执行比较
    try:
        # 创建校验器
        verifier = FileVerifier(args.hash)

        # 执行比较
        result = verifier.compare_files(args.file1, args.file2, args.hash)

        # 显示结果
        print("\n" + "=" * 60)
        if result['match']:
            print("✓ 文件相同")
        else:
            print("✗ 文件不同")
        print("=" * 60)
        print(f"\n文件1:")
        print(f"  路径: {result['file1']['path']}")
        print(f"  大小: {Config.get_chunk_size_pretty(result['file1']['size'])}")
        print(f"  哈希: {result['file1']['hash']}")

        print(f"\n文件2:")
        print(f"  路径: {result['file2']['path']}")
        print(f"  大小: {Config.get_chunk_size_pretty(result['file2']['size'])}")
        print(f"  哈希: {result['file2']['hash']}")

        print(f"\n比较结果:")
        print(f"  大小匹配: {'是' if result['size_match'] else '否'}")
        print(f"  哈希匹配: {'是' if result['match'] else '否'}")
        print("\n" + "=" * 60 + "\n")

        return 0 if result['match'] else 1

    except Exception as e:
        error(f"比较失败: {e}")
        return 1


# ==================== 历史命令处理 ====================

def handle_history(args: argparse.Namespace) -> int:
    """
    处理历史记录命令

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    if args.action == 'list':
        return _handle_history_list(args)
    elif args.action == 'show':
        return _handle_history_show(args)
    elif args.action == 'delete':
        return _handle_history_delete(args)
    elif args.action == 'clear':
        return _handle_history_clear(args)
    elif args.action == 'stats':
        return _handle_history_stats(args)
    else:
        error(f"未知的历史操作: {args.action}")
        return 1


def _handle_history_list(args: argparse.Namespace) -> int:
    """
    列出历史记录

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    # 获取历史记录
    if args.keyword or args.type or args.status:
        tasks = _history_manager.search_tasks(
            keyword=args.keyword,
            task_type=args.type,
            status=args.status
        )
    else:
        tasks = _history_manager.get_recent_tasks(args.limit)

    if not tasks:
        print("暂无历史记录")
        return 0

    # 显示列表
    print("\n" + "=" * 80)
    print(f"{'ID':<14} {'类型':<8} {'状态':<10} {'名称':<30} {'时间':<20}")
    print("-" * 80)

    for task in tasks:
        task_id = task.history_id[:14]  # 缩短显示
        task_type = task.task_type.upper()
        status = task.status.upper()
        name = task.name[:28] + ".." if len(task.name) > 30 else task.name
        time_str = task.created_at.strftime("%m-%d %H:%M:%S")

        print(f"{task_id:<14} {task_type:<8} {status:<10} {name:<30} {time_str:<20}")

    print("=" * 80 + "\n")
    print(f"共 {len(tasks)} 条记录\n")

    return 0


def _handle_history_show(args: argparse.Namespace) -> int:
    """
    显示详细历史记录

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    task = _history_manager.get_task(args.id)
    if not task:
        error(f"找不到历史记录: {args.id}")
        return 1

    # 显示详细信息
    print("\n" + "=" * 80)
    print("历史记录详情")
    print("=" * 80)
    print(f"\n基本信息:")
    print(f"  历史ID: {task.history_id}")
    print(f"  原始任务ID: {task.original_task_id}")
    print(f"  任务类型: {task.task_type.upper()}")
    print(f"  任务名称: {task.name}")
    print(f"  任务描述: {task.description}")
    print(f"  最终状态: {task.status.upper()}")

    print(f"\n时间信息:")
    print(f"  创建时间: {task.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
    if task.started_at:
        print(f"  开始时间: {task.started_at.strftime('%Y-%m-%d %H:%M:%S')}")
    if task.completed_at:
        print(f"  完成时间: {task.completed_at.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  执行耗时: {task.duration_seconds:.2f} 秒")

    print(f"\n执行参数:")
    for key, value in task.parameters.items():
        print(f"  {key}: {value}")

    print(f"\n执行结果:")
    result = task.result
    if result:
        print(f"  成功: {'是' if result.get('success') else '否'}")
        if result.get('output_path'):
            print(f"  输出路径: {result['output_path']}")
        if result.get('hash_value'):
            print(f"  哈希值: {result['hash_value']}")
        if result.get('error_message'):
            print(f"  错误信息: {result['error_message']}")

    print(f"\n重新执行信息:")
    print(f"  重新执行次数: {task.reexecute_count}")
    if task.last_reexecuted_at:
        print(f"  最后重新执行: {task.last_reexecuted_at.strftime('%Y-%m-%d %H:%M:%S')}")

    if task.notes:
        print(f"\n备注: {task.notes}")

    if task.tags:
        print(f"\n标签: {', '.join(task.tags)}")

    print("\n" + "=" * 80 + "\n")

    return 0


def _handle_history_delete(args: argparse.Namespace) -> int:
    """
    删除历史记录

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    if not args.yes:
        try:
            response = input(f"确认删除历史记录 {args.id}? (y/n): ").strip().lower()
            if response not in ['y', 'yes']:
                print("操作已取消")
                return 0
        except KeyboardInterrupt:
            print("\n操作已取消")
            return 0

    if _history_manager.delete_task(args.id):
        print(f"已删除历史记录: {args.id}")
        return 0
    else:
        error(f"找不到历史记录: {args.id}")
        return 1


def _handle_history_clear(args: argparse.Namespace) -> int:
    """
    清除所有历史记录

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    if not args.yes:
        try:
            response = input("确认清除所有历史记录? 此操作不可恢复! (y/n): ").strip().lower()
            if response not in ['y', 'yes']:
                print("操作已取消")
                return 0
        except KeyboardInterrupt:
            print("\n操作已取消")
            return 0

    count = _history_manager.clear_all()
    print(f"已清除 {count} 条历史记录")
    return 0


def _handle_history_stats(args: argparse.Namespace) -> int:
    """
    显示历史记录统计

    Args:
        args: 命令行参数

    Returns:
        退出码
    """
    stats = _history_manager.get_statistics()

    print("\n" + "=" * 60)
    print("历史记录统计")
    print("=" * 60)
    print(f"\n总记录数: {stats['total_count']}")
    print(f"总重新执行次数: {stats['total_reexecutions']}")
    print(f"最大保留数量: {stats['max_history_count']}")
    print(f"历史文件路径: {stats['history_file_path']}")

    print(f"\n按类型分布:")
    by_type = stats.get('by_type', {})
    for task_type, count in by_type.items():
        print(f"  {task_type.upper()}: {count}")

    print(f"\n按状态分布:")
    by_status = stats.get('by_status', {})
    for status, count in by_status.items():
        print(f"  {status.upper()}: {count}")

    print("\n" + "=" * 60 + "\n")

    return 0


# ==================== 参数解析器创建 ====================

def create_parser() -> argparse.ArgumentParser:
    """
    创建命令行参数解析器

    Returns:
        argparse.ArgumentParser 实例
    """
    # 主解析器
    parser = argparse.ArgumentParser(
        prog='FileTools',
        description='大文件无损分割合并校验工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 分割文件（默认100MB每块）
  python main.py split large_file.iso

  # 分割文件（指定500MB每块，使用SHA-256）
  python main.py split large_file.iso --chunk-size 500MB --hash sha256

  # 合并文件
  python main.py merge large_file.iso.splitinfo

  # 计算文件哈希值
  python main.py verify file --file large_file.iso --hash sha256

  # 验证文件完整性
  python main.py verify file --file large_file.iso --expected-hash abc123...

  # 查看历史记录
  python main.py history list
        """
    )

    # 全局选项
    parser.add_argument(
        '-v', '--version',
        action='version',
        version='FileTools 1.0.0'
    )
    parser.add_argument(
        '-q', '--quiet',
        action='store_true',
        help='安静模式，减少输出'
    )
    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],
        default='INFO',
        help='设置日志级别'
    )

    # 创建子解析器
    subparsers = parser.add_subparsers(
        dest='command',
        title='可用命令',
        help='使用 <command> --help 查看命令详情'
    )

    # ==================== 分割命令 ====================
    parser_split = subparsers.add_parser(
        'split',
        help='分割大文件',
        description='将大文件按指定大小分割成多个小块'
    )
    parser_split.add_argument(
        'file',
        help='要分割的文件路径'
    )
    parser_split.add_argument(
        '-s', '--chunk-size',
        help='每个块的大小，支持单位如 100MB, 2GB 等（默认100MB）'
    )
    parser_split.add_argument(
        '-o', '--output',
        help='输出目录（默认为源文件所在目录）'
    )
    parser_split.add_argument(
        '--hash',
        choices=Config.get_supported_algorithms_list(),
        help='用于完整性校验的哈希算法'
    )
    parser_split.add_argument(
        '-y', '--yes',
        action='store_true',
        help='自动确认所有提示'
    )

    # ==================== 合并命令 ====================
    parser_merge = subparsers.add_parser(
        'merge',
        help='合并分割的文件',
        description='将分割后的文件块重新合并为完整文件'
    )
    parser_merge.add_argument(
        'meta_file',
        help='分割生成的元数据文件（.splitinfo）路径'
    )
    parser_merge.add_argument(
        '-o', '--output',
        help='输出文件路径（默认为元数据中记录的原始文件名）'
    )
    parser_merge.add_argument(
        '--chunks-dir',
        help='块文件所在目录（默认为元数据文件所在目录）'
    )
    parser_merge.add_argument(
        '--no-verify-chunks',
        action='store_true',
        help='跳过块文件完整性验证'
    )
    parser_merge.add_argument(
        '--no-verify-output',
        action='store_true',
        help='跳过输出文件完整性验证'
    )
    parser_merge.add_argument(
        '--no-resume',
        action='store_true',
        help='禁用断点续传'
    )
    parser_merge.add_argument(
        '-y', '--yes',
        action='store_true',
        help='自动确认所有提示'
    )

    # ==================== 校验命令 ====================
    parser_verify = subparsers.add_parser(
        'verify',
        help='校验文件完整性',
        description='计算或验证文件的哈希值'
    )

    # 校验子命令
    verify_subparsers = parser_verify.add_subparsers(
        dest='verify_type',
        title='校验类型',
        required=True
    )

    # 单个文件校验
    parser_verify_file = verify_subparsers.add_parser(
        'file',
        help='计算或验证单个文件',
        description='计算单个文件的哈希值，或与期望值比较'
    )
    parser_verify_file.add_argument(
        '-f', '--file',
        required=True,
        help='文件路径'
    )
    parser_verify_file.add_argument(
        '--hash',
        choices=Config.get_supported_algorithms_list(),
        help='哈希算法'
    )
    parser_verify_file.add_argument(
        '-e', '--expected-hash',
        help='期望的哈希值（如果提供则进行验证）'
    )

    # 元数据校验
    parser_verify_meta = verify_subparsers.add_parser(
        'meta',
        help='从元数据文件校验',
        description='使用分割时生成的元数据文件验证所有相关文件'
    )
    parser_verify_meta.add_argument(
        '-m', '--meta-file',
        required=True,
        help='元数据文件路径'
    )
    parser_verify_meta.add_argument(
        '--chunks-dir',
        help='块文件所在目录'
    )
    parser_verify_meta.add_argument(
        '--verify-output',
        action='store_true',
        help='同时验证输出文件'
    )
    parser_verify_meta.add_argument(
        '-o', '--output',
        help='输出文件路径（仅当使用 --verify-output 时需要）'
    )

    # 比较两个文件
    parser_verify_compare = verify_subparsers.add_parser(
        'compare',
        help='比较两个文件',
        description='比较两个文件是否相同'
    )
    parser_verify_compare.add_argument(
        '-1', '--file1',
        required=True,
        help='第一个文件路径'
    )
    parser_verify_compare.add_argument(
        '-2', '--file2',
        required=True,
        help='第二个文件路径'
    )
    parser_verify_compare.add_argument(
        '--hash',
        choices=Config.get_supported_algorithms_list(),
        help='哈希算法'
    )

    # ==================== 历史命令 ====================
    parser_history = subparsers.add_parser(
        'history',
        help='管理历史记录',
        description='查看和管理操作历史记录'
    )

    # 历史子命令
    history_subparsers = parser_history.add_subparsers(
        dest='action',
        title='历史操作',
        required=True
    )

    # 列出历史记录
    parser_history_list = history_subparsers.add_parser(
        'list',
        help='列出历史记录',
        description='显示操作历史记录列表'
    )
    parser_history_list.add_argument(
        '-l', '--limit',
        type=int,
        default=20,
        help='显示的记录数量（默认20）'
    )
    parser_history_list.add_argument(
        '-k', '--keyword',
        help='按关键字搜索'
    )
    parser_history_list.add_argument(
        '-t', '--type',
        choices=['split', 'merge', 'verify'],
        help='按任务类型筛选'
    )
    parser_history_list.add_argument(
        '-s', '--status',
        choices=['completed', 'failed', 'cancelled'],
        help='按状态筛选'
    )

    # 显示详细信息
    parser_history_show = history_subparsers.add_parser(
        'show',
        help='显示详细信息',
        description='显示指定历史记录的详细信息'
    )
    parser_history_show.add_argument(
        'id',
        help='历史记录ID'
    )

    # 删除历史记录
    parser_history_delete = history_subparsers.add_parser(
        'delete',
        help='删除历史记录',
        description='删除指定的历史记录'
    )
    parser_history_delete.add_argument(
        'id',
        help='历史记录ID'
    )
    parser_history_delete.add_argument(
        '-y', '--yes',
        action='store_true',
        help='自动确认删除'
    )

    # 清除所有历史
    parser_history_clear = history_subparsers.add_parser(
        'clear',
        help='清除所有历史',
        description='清除所有历史记录（此操作不可恢复）'
    )
    parser_history_clear.add_argument(
        '-y', '--yes',
        action='store_true',
        help='自动确认清除'
    )

    # 统计信息
    parser_history_stats = history_subparsers.add_parser(
        'stats',
        help='显示统计信息',
        description='显示历史记录的统计信息'
    )

    return parser


# ==================== 主函数 ====================

def main() -> int:
    """
    主函数

    Returns:
        退出码（0表示成功）
    """
    # 创建参数解析器
    parser = create_parser()

    # 解析参数
    args = parser.parse_args()

    # 如果没有提供命令，显示帮助
    if not args.command:
        parser.print_help()
        return 0

    # 初始化
    try:
        initialize()
    except Exception as e:
        print(f"初始化失败: {e}", file=sys.stderr)
        return 1

    try:
        # 根据命令分发
        if args.command == 'split':
            return handle_split(args)
        elif args.command == 'merge':
            return handle_merge(args)
        elif args.command == 'verify':
            return handle_verify(args)
        elif args.command == 'history':
            return handle_history(args)
        else:
            error(f"未知的命令: {args.command}")
            return 1

    except KeyboardInterrupt:
        print("\n操作已取消")
        return 130
    except Exception as e:
        error(f"执行错误: {e}")
        import traceback
        traceback.print_exc()
        return 1
    finally:
        shutdown()


if __name__ == '__main__':
    sys.exit(main())
